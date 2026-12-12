#!/usr/bin/env python3
"""Generate P1 performance-optimized NXRT runtime translation units."""

from __future__ import annotations

import argparse
from pathlib import Path


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"[patch_p1_performance] Expected 1 match for {label}, found {count}")
    return text.replace(old, new, 1)


def write_changed(dst: Path, text: str) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    content = text.encode("utf-8")
    if not dst.exists() or dst.read_bytes() != content:
        dst.write_bytes(content)


def patch_nvn_replay(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    # 1. Clamp UniformBlock resolve_read / out_draw_read to the <=64 KiB slice actually bound
    # so zero-size or >64 MiB uniform bindings do not escape mirror capture via BindEscape::TooBig.
    ubo_old = """                        const GState::Bind& bind = S.ubo[d.nvn_stage][idx];
                        if (d.nvn_stage == kCompute || !out_lazy()) {                   // draws: checked before the op (out_before_op)
                            const VkDeviceSize ua = device().properties().limits.minUniformBufferOffsetAlignment;
                            out_draw_read(bind.addr, bind.size ? bind.size : 65536, ua && (bind.addr % ua) == 0, kOutDrawBuffer);   // resolve_read serves the copy
                        }
                        BufRef br = resolve_read(bind.addr, bind.size, kReadUniform);
                        const VkDeviceSize align = device().properties().limits.minUniformBufferOffsetAlignment;
                        const float ufs = ufs_scale_for(d, idx);
                        const bool tsr = d.nvn_stage == kVertex && idx == 0 && bind.size >= 272 && extras::temporal_wanted() && S.depth_tex;
                        // The console's constants are one flat buffer: a shader reads past the size the game declared for a block
                        // without noticing. XC2's shadow caster takes the fourth row of its 4x4 light matrix from a block declared as
                        // 48 bytes (three rows), and a binding of exactly 48 makes robustBufferAccess return zeros for that row:
                        // gl_Position.w becomes 0, the caster collapses, the cascade maps stay empty and the sun leaks through the
                        // roof (HANDOVER 28.9). Bind the block plus one matrix row of slack, taken from the same pool bytes.
                        constexpr VkDeviceSize kBlockSlack = 64;
                        const VkDeviceSize want = std::min<VkDeviceSize>((bind.size ? bind.size : 65536) + kBlockSlack, 65536);"""

    ubo_new = """                        const GState::Bind& bind = S.ubo[d.nvn_stage][idx];
                        constexpr VkDeviceSize kBlockSlack = 64;
                        const VkDeviceSize want = std::min<VkDeviceSize>((bind.size ? bind.size : 65536) + kBlockSlack, 65536);
                        if (d.nvn_stage == kCompute || !out_lazy()) {                   // draws: checked before the op (out_before_op)
                            const VkDeviceSize ua = device().properties().limits.minUniformBufferOffsetAlignment;
                            out_draw_read(bind.addr, want, ua && (bind.addr % ua) == 0, kOutDrawBuffer);   // resolve_read serves the copy
                        }
                        BufRef br = resolve_read(bind.addr, want, kReadUniform);
                        const VkDeviceSize align = device().properties().limits.minUniformBufferOffsetAlignment;
                        const float ufs = ufs_scale_for(d, idx);
                        const bool tsr = d.nvn_stage == kVertex && idx == 0 && bind.size >= 272 && extras::temporal_wanted() && S.depth_tex;
                        // The console's constants are one flat buffer: a shader reads past the size the game declared for a block
                        // without noticing. XC2's shadow caster takes the fourth row of its 4x4 light matrix from a block declared as
                        // 48 bytes (three rows), and a binding of exactly 48 makes robustBufferAccess return zeros for that row:
                        // gl_Position.w becomes 0, the caster collapses, the cascade maps stay empty and the sun leaks through the
                        // roof (HANDOVER 28.9). Bind the block plus one matrix row of slack, taken from the same pool bytes."""
    text = replace_once(text, ubo_old, ubo_new, "replay_ubo_clamp")

    # 2. Fast cache for Op::BindBlend in bind_is_same so back-to-back matching blend states skip decode(&st).
    blend_old = """        case Op::BindBlend: {
            NVNblendState st;
            std::memcpy(&st, r.payload<P_RawState>().bytes, sizeof st);
            const int t = decode(&st).target;
            if (t < 0 || t >= 8) return false;
            return raw_same(g_raw_blend[t], r.payload<P_RawState>().bytes);
        }"""
    blend_new = """        case Op::BindBlend: {
            static uint8_t s_last_blend[sizeof(NVNblendState)]{};
            static int s_last_target = -1;
            const uint8_t* bytes = r.payload<P_RawState>().bytes;
            if (s_last_target >= 0 && std::memcmp(s_last_blend, bytes, sizeof(NVNblendState)) == 0)
                return raw_same(g_raw_blend[s_last_target], bytes);
            NVNblendState st;
            std::memcpy(&st, bytes, sizeof st);
            const int t = decode(&st).target;
            if (t < 0 || t >= 8) return false;
            std::memcpy(s_last_blend, bytes, sizeof st);
            s_last_target = t;
            return raw_same(g_raw_blend[t], bytes);
        }"""
    text = replace_once(text, blend_old, blend_new, "replay_bind_blend_cache")

    # 3. Cache present frame number per submission in draw_ring_note to avoid per-draw atomic loads.
    ring_old = """std::atomic<uint64_t> g_ring_total{0};
uint64_t g_ring_last_no_chunk = 0;"""
    ring_new = """std::atomic<uint64_t> g_ring_total{0};
uint64_t g_ring_local_total = 0;
uint64_t g_ring_last_no_chunk = 0;
long long g_ring_sub_frame = 0;"""
    text = replace_once(text, ring_old, ring_new, "replay_ring_decl")

    ring_alloc_old = """inline RingDraw& draw_ring_alloc() {
    const uint64_t idx = g_ring_total.load(std::memory_order_relaxed);
    RingDraw& d = g_ring[idx & (kDrawRingCap - 1)];"""
    ring_alloc_new = """inline RingDraw& draw_ring_alloc() {
    const uint64_t idx = g_ring_local_total;
    RingDraw& d = g_ring[idx & (kDrawRingCap - 1)];"""
    text = replace_once(text, ring_alloc_old, ring_alloc_new, "replay_ring_alloc")

    ring_commit_old = """inline void draw_ring_commit() {
    g_ring_total.store(g_ring_total.load(std::memory_order_relaxed) + 1, std::memory_order_release);
}
void draw_ring_note(uint32_t count, uint32_t instances, bool indexed) {
    if (!draw_ring_cap()) return;
    RingDraw& d = draw_ring_alloc();
    d.kind = RingDraw::kDraw;
    d.frame = static_cast<long long>(counters().presents.load(std::memory_order_relaxed));"""
    ring_commit_new = """inline void draw_ring_commit() {
    g_ring_total.store(++g_ring_local_total, std::memory_order_release);
}
void draw_ring_note(uint32_t count, uint32_t instances, bool indexed) {
    if (!draw_ring_cap()) return;
    RingDraw& d = draw_ring_alloc();
    d.kind = RingDraw::kDraw;
    d.frame = g_ring_sub_frame;"""
    text = replace_once(text, ring_commit_old, ring_commit_new, "replay_ring_commit")

    sub_old = """void replay_begin_submit(Frame& f) {
    gpl_note_presents(counters().presents.load(std::memory_order_relaxed));   // [nvn] gpl_async defers draws only while frames are flowing"""
    sub_new = """void replay_begin_submit(Frame& f) {
    const uint64_t cur_present = counters().presents.load(std::memory_order_relaxed);
    g_ring_sub_frame = static_cast<long long>(cur_present);
    gpl_note_presents(cur_present);   // [nvn] gpl_async defers draws only while frames are flowing"""
    text = replace_once(text, sub_old, sub_new, "replay_begin_submit_cache")

    # Only a complete direct binding above the pinned mirror page cap cannot
    # switch to a snapshot later. Keep all descriptor invalidation unchanged.
    text = replace_once(
        text,
        "namespace nxrt::nvn::be::gpu {",
        "namespace nxrt::nvn::be::gpu {\nuint64_t mirror_bind_byte_limit();",
        "declare_mirror_bind_limit",
    )
    text = replace_once(
        text,
        "BoundVbSlot g_bound_vb[16] = {};",
        "BoundVbSlot g_bound_vb[16] = {};\n"
        "uint16_t g_vb_always_pool_mask = 0;",
        "replay_pool_mask",
    )
    text = replace_once(
        text,
        "    g_vb_safe_mask = 0;\n    g_bound_ib_cb = VK_NULL_HANDLE;",
        "    g_vb_safe_mask = 0;\n    g_vb_always_pool_mask = 0;\n    g_bound_ib_cb = VK_NULL_HANDLE;",
        "replay_clear_pool_mask",
    )
    text = replace_once(
        text,
        "            g_vb_safe_mask = 0;\n            g_vb_dirty_mask = 0xFFFF;",
        "            g_vb_safe_mask = 0;\n            g_vb_always_pool_mask = 0;\n            g_vb_dirty_mask = 0xFFFF;",
        "replay_clear_pool_mask_on_cb_change",
    )
    text = replace_once(
        text,
        "                g_vb_safe_mask |= 1u << binding;\n                if (!cur.valid",
        "                g_vb_safe_mask |= 1u << binding;\n"
        "                g_vb_always_pool_mask &= static_cast<uint16_t>(~(1u << binding));\n"
        "                if (!cur.valid",
        "replay_dummy_binding",
    )
    text = replace_once(
        text,
        "                else g_vb_safe_mask &= ~(1u << binding);\n",
        "                else g_vb_safe_mask &= ~(1u << binding);\n"
        "                const auto bit = static_cast<uint16_t>(1u << binding);\n"
        "                if (!br.snapped && br.ok && br.buffer && br.buffer != dummy_buffer() &&\n"
        "                    vb.size > mirror_bind_byte_limit() && br.avail >= vb.size)\n"
        "                    g_vb_always_pool_mask |= bit;\n"
        "                else g_vb_always_pool_mask &= static_cast<uint16_t>(~bit);\n",
        "replay_classify_pool_bind",
    )
    text = replace_once(
        text,
        "            g_bound_vb[0] = {dummy, off, size, stride, 0, 0, true};",
        "            g_bound_vb[0] = {dummy, off, size, stride, 0, 0, true};\n"
        "            g_vb_always_pool_mask &= static_cast<uint16_t>(~1u);",
        "replay_dummy_fallback",
    )
    text = replace_once(
        text,
        "        g_vb_dirty_mask = 0xFFFF;\n        g_mirror_stale = true;",
        "        g_vb_dirty_mask |= static_cast<uint16_t>(~g_vb_always_pool_mask);\n"
        "        g_mirror_stale = true;",
        "vertex_invalidation_immediate",
    )
    text = replace_once(
        text,
        "    g_vb_dirty_mask = g_mirror_stale ? 0xFFFF : 0;",
        "    g_vb_dirty_mask = g_mirror_stale ? static_cast<uint16_t>(~g_vb_always_pool_mask) : 0;",
        "vertex_invalidation_next_draw",
    )

    # Issue 16. Keep evidence of the actual set writes, including template writes and cache hits.
    text = replace_once(text, '#include <algorithm>', '#include <algorithm>\n#include "xc3_fault_trace.h"', 'fault header')
    anchor = 'PushedSet0 g_pushed0;'
    text = replace_once(text, anchor, anchor + '''
struct EvidenceSet { unsigned count; xc3_fault::Slot slots[32]; };
std::unordered_map<VkDescriptorSet,EvidenceSet> evidence_sets;
void save_set(VkDescriptorSet ds,const EvidenceSet& data) {
    if (!data.count || !xc3_fault::enabled.load()) return;
    if (evidence_sets.size()>=4096) evidence_sets.clear();
    auto& saved=evidence_sets[ds];
    saved.count=data.count;
    std::lock_guard guard(xc3_fault::state->lock);
    for(unsigned i=0;i<data.count;++i) {
        saved.slots[i]=data.slots[i];
        saved.slots[i].gen=xc3_fault::state->generation(saved.slots[i].handle);
    }
}''','fault sets')
    text = text.replace('g_set_cache.clear();','g_set_cache.clear(); evidence_sets.clear();')
    anchor='    const std::vector<uint32_t>& sidx = pl.set_binding_idx[set];'
    text = replace_once(text,anchor,anchor+'''
    EvidenceSet observed;
    observed.count=0;
    const bool watch_set = set==0 && xc3_fault::enabled.load();''','fault set init')
    anchor='            if (use_push0) {\n                const uint32_t pi = out_push0->count++;'
    text=replace_once(text,anchor,'''            if (watch_set && observed.count<32)
                observed.slots[observed.count++]={reinterpret_cast<uint64_t>(bi.buffer),bi.offset,bi.range,0,0,
                    static_cast<unsigned>(d.binding),static_cast<unsigned>(d.type)};
'''+anchor,'fault buffer')
    if text.count('g_set_cache.put(key, ds);')!=2: raise RuntimeError('set write sites changed')
    text=text.replace('g_set_cache.put(key, ds);','g_set_cache.put(key, ds); if (watch_set) save_set(ds,observed);')
    # The tail of the CPU ring can be many passes ahead of the GPU. Refine only
    # the two recurring NV checkpoints. Keep tags independent of frame number.
    anchor = '    draw_ring_note(count, instances, indexed);'
    text = replace_once(text, anchor, anchor + '''
    if (xc3_fault::enabled.load(std::memory_order_relaxed) && S.ncolor == 3 &&
        static_cast<unsigned>(P.depth_fmt) == 130 && device().features().device_diagnostic_checkpoints) {
        const unsigned fmt = static_cast<unsigned>(P.color_fmt[0]);
        static thread_local VkPipeline previous = VK_NULL_HANDLE;
        if ((fmt == 97 || fmt == 122) && (!g_pass_draws || previous != g_bound_pipeline)) {
            previous = g_bound_pipeline;
            const auto* vs = S.stage[kVertex];
            const auto* fs = S.stage[kFragment];
            char tag[112];
            std::snprintf(tag, sizeof tag, "pass %ux%u c3:%u d:130 VS %.16s FS %.16s",
                P.extent.width, P.extent.height, fmt,
                vs ? vs->hash.c_str() : "-", fs ? fs->hash.c_str() : "-");
            device().cmd_checkpoint(F->cb, tag);
        }
    }''', 'issue16_pass_shader_markers')
    anchor='void do_draw_arrays(const P_DrawArrays& p) {'
    text=replace_once(text,anchor,'''
void issue16_draw(unsigned count,unsigned instances,unsigned base,int vertex,bool indexed) {
    if (!xc3_fault::enabled.load(std::memory_order_relaxed) || !S.stage[kVertex]) return;
    const auto& vs=S.stage[kVertex]->hash;
    if(vs!="3e4d0781aeb5767a" && vs!="345f96bc0c1520b1" && vs!="e591a5b0b41ef4e2" && vs!="979fca7183e5cecf") return;
    auto& log=xc3_fault::draws();
    std::lock_guard guard(log.lock);
    auto& d=log.ring[log.total++%log.ring.size()];
    d.used=0; d.serial=F->serial; d.done=xc3_fault::completed.load(); d.pipe=reinterpret_cast<uint64_t>(g_bound_pipeline);
    std::snprintf(d.vs,sizeof d.vs,"%s",vs.c_str());
    std::snprintf(d.fs,sizeof d.fs,"%s",S.stage[kFragment]?S.stage[kFragment]->hash.c_str():"-");
    d.count=count; d.instances=instances; d.base=base; d.vertex=vertex; d.xfb=g_pipe_xfb;
    const auto& c3=S.ubo[kVertex][3]; d.addr=c3.addr; d.size=c3.size;
    d.mask=g_key_inst_mask; d.safe=g_vb_safe_mask;
    d.stream=~0u; d.format=d.offset=d.stride=d.divisor=0;
    if (S.attr_count && unsigned(S.attr[0].stream)<16) {
        d.stream=S.attr[0].stream; d.format=unsigned(S.attr[0].format); d.offset=S.attr[0].relative_offset;
        d.stride=unsigned(S.stream[d.stream].stride); d.divisor=unsigned(S.stream[d.stream].divisor);
    }
    d.pushed=g_pl && g_pl->push_set0 && g_pushed0.cb==F->cb;
    auto ds=g_bound_ds_cb==F->cb && !d.pushed?g_bound_ds[0]:VK_NULL_HANDLE;
    d.ds=reinterpret_cast<uint64_t>(ds);
    auto it=evidence_sets.find(ds); d.known=d.pushed || it!=evidence_sets.end();
    if(d.pushed) {
        for(unsigned i=0;i<g_pushed0.count && i<32;++i) {
            auto& b=g_pushed0.w[i];
            d.slots[d.used++]={reinterpret_cast<uint64_t>(b.buffer),b.offset,b.range,0,0,b.binding,b.type};
        }
    } else if(d.known) {
        for(unsigned i=0;i<it->second.count;++i) d.slots[d.used++]=it->second.slots[i];
    }
    unsigned seen=0;
    for(unsigned i=0;i<g_key_attr_count && g_bound_vb_cb==F->cb;++i) {
        unsigned b=g_key_binding[i]; if(b>=16 || (seen&(1u<<b))) continue;
        seen|=1u<<b;
        auto& v=g_bound_vb[b];
        if(v.valid) d.slots[d.used++]={reinterpret_cast<uint64_t>(v.buf),v.off,v.size,0,0,b,100};
    }
    if(indexed && g_bound_ib_cb==F->cb)
        d.slots[d.used++]={reinterpret_cast<uint64_t>(g_bound_ib_buf),g_bound_ib_off,
            uint64_t(count)*(g_bound_ib_type==VK_INDEX_TYPE_UINT32?4:g_bound_ib_type==VK_INDEX_TYPE_UINT16?2:1),0,0,0,101};
    std::lock_guard mapping(xc3_fault::state->lock);
    for(unsigned j=0;j<d.used;++j) d.slots[j].atDraw=xc3_fault::state->generation(d.slots[j].handle);
}
'''+anchor,'fault draw')
    for call, params in [('vkCmdDraw(F->cb, p.count, inst, p.first, p.base_instance)', 'p.count,inst,p.base_instance,p.first,false'),
                         ('vkCmdDrawIndexed(F->cb, n, inst, 0, 0, p.base_instance)', 'n,inst,p.base_instance,0,true'),
                         ('vkCmdDrawIndexed(F->cb, n, inst, 0, p.base_vertex, p.base_instance)', 'n,inst,p.base_instance,p.base_vertex,true'),
                         ('vkCmdDrawIndexed(F->cb, p.count, inst, 0, p.base_vertex, p.base_instance)', 'p.count,inst,p.base_instance,p.base_vertex,true')]:
        text=replace_once(text,call+';', 'issue16_draw('+params+'); '+call+';', 'fault direct draw')
    write_changed(dst, text)


def patch_gpu_pool(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    # 1. Skip redundant second resolve_in_pool(..., true) on mirror_capture_bind escapes
    # when the first resolve_in_pool(..., false) already found a valid imported VkBuffer.
    esc_old = """    if (!plan.ok()) {
        switch (plan.escape) {
            case BindEscape::NoPool: g_cap_esc[kEscNoPool]++; break;
            case BindEscape::NoMirror: g_cap_esc[kEscNoMirror]++; break;
            case BindEscape::NoChunk: g_cap_esc[kEscNoChunk]++; break;
            case BindEscape::TooBig: g_cap_esc[kEscBig]++; break;
            case BindEscape::None: break;
        }
        return resolve_in_pool(gpu_address, req_size, nullptr, nullptr, nullptr, true);
    }
    if (!cap_ensure(*m, plan.first_page, plan.last_page)) return resolve_in_pool(gpu_address, req_size, nullptr, nullptr, nullptr, true);"""

    esc_new = """    if (!plan.ok()) {
        switch (plan.escape) {
            case BindEscape::NoPool: g_cap_esc[kEscNoPool]++; break;
            case BindEscape::NoMirror: g_cap_esc[kEscNoMirror]++; break;
            case BindEscape::NoChunk: g_cap_esc[kEscNoChunk]++; break;
            case BindEscape::TooBig: g_cap_esc[kEscBig]++; break;
            case BindEscape::None: break;
        }
        if (out.buffer) return out;
        return resolve_in_pool(gpu_address, req_size, nullptr, nullptr, nullptr, true);
    }
    if (!cap_ensure(*m, plan.first_page, plan.last_page)) {
        if (out.buffer) return out;
        return resolve_in_pool(gpu_address, req_size, nullptr, nullptr, nullptr, true);
    }"""
    text = replace_once(text, esc_old, esc_new, "gpu_pool_escape_dedup")

    # 2. Avoid repeated QPC steady_clock::now() inside mirror_capture_take for empty/idle mirrors.
    take_old = """        pages.clear();
        const auto tp0 = std::chrono::steady_clock::now();
        mem::ww::capture_poll(m.ww, pages);
        const auto tp1 = std::chrono::steady_clock::now();
        poll_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(tp1 - tp0).count();
        if (pages.empty()) continue;"""
    take_new = """        pages.clear();
        const auto tp0 = std::chrono::steady_clock::now();
        mem::ww::capture_poll(m.ww, pages);
        if (pages.empty()) {
            poll_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - tp0).count();
            continue;
        }
        const auto tp1 = std::chrono::steady_clock::now();
        poll_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(tp1 - tp0).count();"""
    text = replace_once(text, take_old, take_new, "gpu_pool_take_timing")

    text = replace_once(
        text,
        "BufRef resolve_read(uint64_t gpu_address, uint64_t size, int use) {",
        "uint64_t mirror_bind_byte_limit() { return kMaxBindPages * kPageBytes; }\n\n"
        "BufRef resolve_read(uint64_t gpu_address, uint64_t size, int use) {",
        "pool_bind_byte_limit",
    )
    # The returned span owns the same imported guest memory as before. Entries in
    # the pool's deque remain stable, and this cache lives and dies with the pool.
    anchor = "    std::deque<PoolChunk> spans;"
    text = replace_once(text, anchor, """    const PoolChunk* last_span = nullptr;
    uint64_t last_span_off = 0, last_span_size = 0;
    std::deque<PoolChunk> spans;""", "pool_span_cache")
    text = replace_once(text, """        for (const PoolChunk& s : pg->spans) {
            if (!s.failed && s.buffer && off >= s.off && off < s.off + s.size && size <= s.off + s.size - off) {
                c = &s;
                break;
            }
        }""", """        if (pg->last_span && pg->last_span_off == off && pg->last_span_size == size) {
            c = pg->last_span;
        } else {
            for (const PoolChunk& s : pg->spans) {
                if (!s.failed && s.buffer && off >= s.off && off < s.off + s.size && size <= s.off + s.size - off) {
                    c = &s;
                    pg->last_span = c;
                    pg->last_span_off = off;
                    pg->last_span_size = size;
                    break;
                }
            }
        }""", "pool_span_reuse")

    # Only note_gpu_write publishes these page serials. A fully covered range
    # stamped by the current submission already contains the required value.
    text = replace_once(
        text,
        "    uint64_t cap_id = 0;",
        "    uint64_t stamped_serial = 0, stamped_first = 0, stamped_last = 0;\n    uint64_t cap_id = 0;",
        "pool_write_stamp_fields",
    )
    text = replace_once(
        text,
        "        for (uint64_t p = first; p <= last; ++p) m.gpu_wr[static_cast<size_t>(p)] = ser;",
        """        if (!ser || ser != m.stamped_serial || first < m.stamped_first || last > m.stamped_last) {
            std::fill_n(m.gpu_wr.begin() + static_cast<size_t>(first), static_cast<size_t>(last - first + 1), ser);
            m.stamped_serial = ser;
            m.stamped_first = first;
            m.stamped_last = last;
        }""",
        "pool_gpu_write_stamp",
    )

    # Capture's validity writers run on replay. Other threads can clear bits.
    # The combined pass observes and clears each word using the same atomics.
    text = replace_once(
        text,
        "namespace nxrt::nvn::be {",
        "namespace nxrt::mem::ww {\n"
        "bool invalidate_and_test(Region* r, uint64_t first, uint64_t count);\n"
        "}\n\nnamespace nxrt::nvn::be {",
        "pool_invalidate_declaration",
    )
    text = replace_once(
        text,
        "    if (mirror_capture_on()) {\n"
        "        if (use == kWriteUpdate) return false;",
        "    const bool capture = mirror_capture_on();\n"
        "    if (capture) {\n"
        "        if (use == kWriteUpdate) return false;",
        "pool_gpu_write_capture",
    )
    text = replace_once(
        text,
        "    const bool stale = mem::ww::any_valid(m.ww, first, last - first + 1);\n"
        "    if (stale && !mirror_capture_on()) {",
        "    const uint64_t count = last - first + 1;\n"
        "    const bool stale = capture ? mem::ww::invalidate_and_test(m.ww, first, count)\n"
        "                               : mem::ww::any_valid(m.ww, first, count);\n"
        "    if (stale && !capture) {",
        "pool_combined_validity_scan",
    )
    text = replace_once(
        text,
        "    mem::ww::invalidate(m.ww, first, last - first + 1);\n"
        "    {\n"
        "        const uint64_t ser = current_serial();",
        "    if (!capture) mem::ww::invalidate(m.ww, first, count);\n"
        "    {\n"
        "        const uint64_t ser = current_serial();",
        "pool_skip_second_validity_scan",
    )

    write_changed(dst, text)


def patch_write_watch(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    # 1. Fast lock-free pre-check & defer QPC timer in poll_write_watch until armed pages exist.
    pw_old = """void poll_write_watch(Region* r) {
    NXFT_MIN("ww.poll", 1000000);
    const auto t0 = std::chrono::steady_clock::now();
    static thread_local std::vector<PVOID> addrs(4096);
    ExclusiveLock lk(r);
    uint64_t local_polls = 0, local_hits = 0;
    auto drop = [&](uint64_t pg) {
        if (pg >= r->npages || !test(r->prot.get(), pg)) return;
        const uint64_t b = bit(pg);
        r->prot[pg >> 6].fetch_and(~b, std::memory_order_acq_rel);
        r->valid[pg >> 6].fetch_and(~b, std::memory_order_acq_rel);
        r->written[pg >> 6].fetch_or(b, std::memory_order_acq_rel);
        ++local_hits;
    };
    if (r->armed_lo > r->armed_hi || r->nwords == 0) return;"""

    pw_new = """void poll_write_watch(Region* r) {
    if (!r || !r->vamm || r->nwords == 0) return;
    static thread_local std::vector<PVOID> addrs(4096);
    ExclusiveLock lk(r);
    if (r->armed_lo > r->armed_hi) return;
    NXFT_MIN("ww.poll", 1000000);
    const auto t0 = std::chrono::steady_clock::now();
    uint64_t local_polls = 0, local_hits = 0;
    auto drop = [&](uint64_t pg) {
        if (pg >= r->npages || !test(r->prot.get(), pg)) return;
        const uint64_t b = bit(pg);
        r->prot[pg >> 6].fetch_and(~b, std::memory_order_acq_rel);
        r->valid[pg >> 6].fetch_and(~b, std::memory_order_acq_rel);
        r->written[pg >> 6].fetch_or(b, std::memory_order_acq_rel);
        ++local_hits;
    };"""
    text = replace_once(text, pw_old, pw_new, "ww_poll_early_exit")

    # 2. Tune ww_gap_words default from 256 (64 MiB — measured 2.8x slower kernel VAD scan)
    # to 4 (1 MiB) in both poll_write_watch() and capture_poll().
    pw_gap_old = """        // Coalesce armed words across gaps <= 1 word (256 KiB) so GetWriteWatch skips dead holes between armed slices.
        constexpr uint64_t kMaxGapWords = 1;"""
    pw_gap_new = """        // P1.1: keep 256 words (64 MiB) coalescing — real XC3 telemetry proved 4 words regressed poll from 1.3ms to 2.8ms.
        static const uint64_t kMaxGapWords = static_cast<uint64_t>(std::max<int64_t>(1, nxrt::config_get_int("memory", "ww_gap_words", 256)));"""
    text = replace_once(text, pw_gap_old, pw_gap_new, "ww_poll_gap")

    cp_gap_old = """    // R3: coalesce armed words across larger gaps (default 256 words = 64 MiB) to cut Windows GetWriteWatch syscall count.
    static const uint64_t kMaxGapWords = static_cast<uint64_t>(std::max<int64_t>(1, nxrt::config_get_int("memory", "ww_gap_words", 256)));"""
    cp_gap_new = """    // P1.1: keep 256 words (64 MiB) coalescing — real XC3 telemetry proved 4 words regressed poll from 1.3ms to 2.8ms.
    static const uint64_t kMaxGapWords = static_cast<uint64_t>(std::max<int64_t>(1, nxrt::config_get_int("memory", "ww_gap_words", 256)));"""
    text = replace_once(text, cp_gap_old, cp_gap_new, "ww_capture_poll_gap")

    text = replace_once(
        text,
        "void set_bits(std::atomic<uint64_t>* bm, uint64_t first, uint64_t count, bool on) {\n"
        "    uint64_t p = first;",
        "template <bool ObserveClear = false>\n"
        "bool set_bits(std::atomic<uint64_t>* bm, uint64_t first, uint64_t count, bool on) {\n"
        "    bool cleared = false;\n"
        "    uint64_t p = first;",
        "write_watch_observe_clear",
    )
    text = replace_once(
        text,
        "        const uint64_t cur = bm[w].load(std::memory_order_relaxed);\n"
        "        if (on) { if ((cur & mask) != mask) bm[w].fetch_or(mask, std::memory_order_acq_rel); }\n"
        "        else { if (cur & mask) bm[w].fetch_and(~mask, std::memory_order_acq_rel); }\n"
        "        p += hi - lo;\n"
        "    }\n"
        "}",
        "        const uint64_t cur = bm[w].load(ObserveClear ? std::memory_order_acquire : std::memory_order_relaxed);\n"
        "        if (on) { if ((cur & mask) != mask) bm[w].fetch_or(mask, std::memory_order_acq_rel); }\n"
        "        else if (cur & mask) {\n"
        "            bm[w].fetch_and(~mask, std::memory_order_acq_rel);\n"
        "            if constexpr (ObserveClear) cleared = true;\n"
        "        }\n"
        "        p += hi - lo;\n"
        "    }\n"
        "    return cleared;\n"
        "}",
        "write_watch_clear_bits",
    )
    text = replace_once(
        text,
        "void set_guard_handler(GuardHandler fn)",
        "bool invalidate_and_test(Region* r, uint64_t first, uint64_t count) {\n"
        "    if (!r || first >= r->npages) return false;\n"
        "    count = std::min(count, r->npages - first);\n"
        "    return set_bits<true>(r->valid.get(), first, count, false);\n"
        "}\n\n"
        "void set_guard_handler(GuardHandler fn)",
        "write_watch_invalidate_and_test",
    )

    write_changed(dst, text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--replay-in", type=Path, required=True)
    ap.add_argument("--replay-out", type=Path, required=True)
    ap.add_argument("--pool-in", type=Path, required=True)
    ap.add_argument("--pool-out", type=Path, required=True)
    ap.add_argument("--ww-in", type=Path, required=True)
    ap.add_argument("--ww-out", type=Path, required=True)
    args = ap.parse_args()

    patch_nvn_replay(args.replay_in, args.replay_out)
    patch_gpu_pool(args.pool_in, args.pool_out)
    patch_write_watch(args.ww_in, args.ww_out)
    print("[patch_p1_performance] Generated 3 P1-optimized translation units.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
