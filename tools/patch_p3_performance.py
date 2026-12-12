#!/usr/bin/env python3
"""Generate P3 performance-optimized NXRT runtime translation units.

Pillars implemented here (each independently reversible via nxrt.ini):
1. Large-bind device-local VRAM mirroring (nvn_gpu_pool):
   - Decouples device-local mirror chunking (mirror_granule_bytes / mirror_max_bind_pages)
     from host-import chunking (granule_bytes / import_stride = 32 MiB) so lazy VAMM and
     host RAM pinning remain untouched.
   - On GPUs with mirror_cap_bytes() >= 2048 MiB under mirror_capture, defaults to 256 MiB
     mirror chunks with 128 MiB overlap and 256 MiB max bind size, eliminating ~708-872/frame
     BindEscape::TooBig PCIe host-RAM reads in Z-prepass, G-buffer, and heavy gameplay.
   - Slices cap_ensure_slow() first-use uploads to <= 8 MiB per UploadAlloc so large
     first-use copies never overflow the staging ring.
   - Reversible via [nvn] mirror_granule_mb = 32 and [nvn] mirror_max_bind_mb = 64.
2. Zero-ABI-change NVN command recording & handle optimization (api_cmd_state, api_cmdbuf,
   nvn_cmd_handles):
   - Thread-local per-CmdList hold() deduplication (avoids redundant atomic ref/unref pairs
     and held vector growth for repeated Program/Pool/Texture holds within one recording).
   - Strict intra-list exact redundant state/bind elision (invalidated on BeginRecording,
     EndRecording, CallCommands, CopyCommands; never elides XFB or unknown prior state).
   - Reversible via [nvn] p3_rec_dedup = 0.
   - Small stack buffer in handle_register() eliminating per-EndRecording std::vector heap
     allocations on the common path.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"[patch_p3_performance] Expected 1 match for {label}, found {count}")
    return text.replace(old, new, 1)


def write_changed(dst: Path, text: str) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    content = text.encode("utf-8")
    if not dst.exists() or dst.read_bytes() != content:
        dst.write_bytes(content)


def patch_gpu_pool_p3(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    # 1. Add mirror_granule_bytes() and mirror_max_bind_pages() decoupled from host import granule_bytes().
    overlap_old = """constexpr uint64_t kMirrorCaptureOverlap = 12ull << 20;   // > 11.87 MiB 4K NV12 video frame & 8 MiB import_overlap()

// File-local: both callers below want the same number, and it is the one thing that must not drift
// between the bounds the plan checks and the bounds the copy is actually laid out with.
static uint64_t mirror_capture_overlap() { return mirror_capture_on() ? std::max(kMirrorCaptureOverlap, import_overlap()) : 0; }

void mirror_chunk_bounds(const Mirror& m, size_t ci, uint64_t* lo, uint64_t* hi) {
    bind_chunk_bounds(ci, granule_bytes(), m.pool_bytes, mirror_capture_overlap(), lo, hi);
}"""

    overlap_new = """constexpr uint64_t kMirrorCaptureOverlap = 12ull << 20;   // > 11.87 MiB 4K NV12 video frame & 8 MiB import_overlap()

// P3: Decouple device-local VRAM mirror chunk size & max bind cap from 32 MiB host import chunks
// so large (~100 MiB) XC3 SSBO/VB bindings stay in device-local VRAM instead of escaping over PCIe,
// while keeping host-RAM imports and lazy VAMM commits at 32 MiB.
namespace {
uint64_t mirror_granule_bytes() {
    static const uint64_t s = [] {
        const uint64_t base = granule_bytes();
        if (!mirror_capture_on() || mirror_cap_bytes() < (2048ull << 20)) return base;
        const int64_t mb = std::clamp<int64_t>(config_get_int("nvn", "mirror_granule_mb", 128), 32, 512);
        const uint64_t b = static_cast<uint64_t>(mb) << 20;
        return std::max(base, (b + base - 1) / base * base);
    }();
    return s;
}
uint64_t mirror_max_bind_pages() {
    static const uint64_t p = [] {
        if (!mirror_capture_on() || mirror_cap_bytes() < (2048ull << 20)) return kMaxBindPages;
        const int64_t mb = std::clamp<int64_t>(config_get_int("nvn", "mirror_max_bind_mb", 256), 64, 512);
        return (static_cast<uint64_t>(mb) << 20) / kPageBytes;
    }();
    return p;
}
}  // namespace

// File-local: both callers below want the same number, and it is the one thing that must not drift
// between the bounds the plan checks and the bounds the copy is actually laid out with.
static uint64_t mirror_capture_overlap() {
    if (!mirror_capture_on()) return 0;
    const uint64_t base = std::max(kMirrorCaptureOverlap, import_overlap());
    const uint64_t mg = mirror_granule_bytes();
    return mg >= (128ull << 20) ? std::max(base, 128ull << 20) : base;
}

void mirror_chunk_bounds(const Mirror& m, size_t ci, uint64_t* lo, uint64_t* hi) {
    bind_chunk_bounds(ci, mirror_granule_bytes(), m.pool_bytes, mirror_capture_overlap(), lo, hi);
}"""
    text = replace_once(text, overlap_old, overlap_new, "p3_mirror_granule_helpers")

    # 2. Forward-declare mirror_granule_bytes() inside the same anonymous namespace before mirror_for().
    fwd_old = "Mirror* mirror_for(PoolGpu* pg, MemoryPool* mp) {"
    fwd_new = "uint64_t mirror_granule_bytes();\nuint64_t mirror_max_bind_pages();\nuint64_t g_cap_valid_gen = 1;\nMirror* mirror_for(PoolGpu* pg, MemoryPool* mp) {"
    text = replace_once(text, fwd_old, fwd_new, "p3_mirror_granule_fwd")

    # 3. Use mirror_granule_bytes() in mirror_for(), mirror_chunk(), plan_bind(), cap_flush_writeback(),
    #    mirror_bind_byte_limit(), mirror_span(), out_servable().
    text = replace_once(
        text,
        "    const size_t nchunks = static_cast<size_t>((pg->size + granule_bytes() - 1) / granule_bytes());",
        "    const size_t nchunks = static_cast<size_t>((pg->size + mirror_granule_bytes() - 1) / mirror_granule_bytes());",
        "p3_mirror_for_nchunks",
    )
    text = replace_once(
        text,
        "    const size_t ci = static_cast<size_t>(page * kPageBytes / granule_bytes());",
        "    const size_t ci = static_cast<size_t>(page * kPageBytes / mirror_granule_bytes());",
        "p3_mirror_chunk_ci",
    )
    text = replace_once(
        text,
        "    const BindPlan plan = plan_bind(poff, size, out.avail, m ? m->pool_bytes : 0, m ? m->npages : 0, kPageBytes,\n"
        "                                    granule_bytes(), mirror_capture_overlap(), kMaxBindPages,",
        "    const BindPlan plan = plan_bind(poff, size, out.avail, m ? m->pool_bytes : 0, m ? m->npages : 0, kPageBytes,\n"
        "                                    mirror_granule_bytes(), mirror_capture_overlap(), mirror_max_bind_pages(),",
        "p3_plan_bind_limits",
    )
    text = replace_once(
        text,
        "                const size_t ci = static_cast<size_t>(a / granule_bytes());",
        "                const size_t ci = static_cast<size_t>(a / mirror_granule_bytes());",
        "p3_writeback_ci",
    )
    text = replace_once(
        text,
        "uint64_t mirror_bind_byte_limit() { return kMaxBindPages * kPageBytes; }",
        "uint64_t mirror_bind_byte_limit() { return mirror_max_bind_pages() * kPageBytes; }",
        "p3_mirror_bind_byte_limit",
    )
    text = replace_once(
        text,
        "    if (last - first + 1 > kMaxBindPages) return s;\n"
        "    Mirror* m = mirror_for(pg, mp);\n"
        "    if (!m || last >= m->npages) return s;\n"
        "    const uint64_t chunk_pages = granule_bytes() / kPageBytes;",
        "    if (last - first + 1 > mirror_max_bind_pages()) return s;\n"
        "    Mirror* m = mirror_for(pg, mp);\n"
        "    if (!m || last >= m->npages) return s;\n"
        "    const uint64_t chunk_pages = mirror_granule_bytes() / kPageBytes;",
        "p3_mirror_span_granule",
    )
    text = replace_once(
        text,
        "    const uint64_t chunk_pages = granule_bytes() / kPageBytes;\n"
        "    if (last >= m.npages || last - first + 1 > kMaxBindPages || first / chunk_pages != last / chunk_pages) return false;\n"
        "    if (!m.chunks[static_cast<size_t>(first / chunk_pages)].buffer) return false;",
        "    const uint64_t chunk_pages = mirror_granule_bytes() / kPageBytes;\n"
        "    if (last >= m.npages || last - first + 1 > mirror_max_bind_pages() || first / chunk_pages != last / chunk_pages) return false;\n"
        "    if (!m.chunks[static_cast<size_t>(first / chunk_pages)].buffer) return false;",
        "p3_out_servable_granule",
    )

    # 4. Slice cap_ensure_slow() first-use uploads to <= 8 MiB (2048 pages) per UploadAlloc
    #    so first-use copies of 100+ MiB buffers never overflow a single upload ring chunk.
    cap_old = """        uint64_t q = p + 1;
        while (q <= last && !page_valid(m, q)) ++q;"""
    cap_new = """        constexpr uint64_t kMaxCopyPages = 2048;   // 8 MiB per staging slice
        uint64_t q = p + 1;
        while (q <= last && (q - p) < kMaxCopyPages && !page_valid(m, q)) ++q;"""
    text = replace_once(text, cap_old, cap_new, "p3_cap_ensure_slice_8mb")

    # 5. O(1) per-submission memoization in cap_ensure() so repeated large (100+ MiB, 25k-page)
    #    SSBO/VB binds within the same submission do not re-scan and re-write 400+ bitmap words
    #    hundreds of times per frame. Invalidated on every submission serial change and on every
    #    invalidation site (pool_sweep, note_gpu_write stale, cap_ensure_slow upload failure).
    ens_old = """bool cap_ensure(Mirror& m, uint64_t first, uint64_t last) {
    if (range_valid(m, first, last - first + 1)) {
        bit_set_range(m.touched, first, last);
        return true;
    }
    const auto t0 = std::chrono::steady_clock::now();
    const bool ok = cap_ensure_slow(m, first, last);
    g_cap_ensure_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - t0).count();
    return ok;
}"""
    ens_new = """bool cap_ensure(Mirror& m, uint64_t first, uint64_t last) {
    struct CapMemo { uint64_t ser = 0, gen = 0, cap_id = 0, first = 0, last = 0; };
    static CapMemo memo[64];
    const uint64_t ser = current_serial();
    const uint64_t gen = g_cap_valid_gen;
    uint64_t h = m.cap_id * 0x9e3779b97f4a7c15ull ^ (first * 0xbf58476d1ce4e5b9ull) ^ (last * 0x94d049bb133111ebull);
    h ^= h >> 30; h *= 0xbf58476d1ce4e5b9ull; h ^= h >> 27;
    CapMemo& slot = memo[h & 63u];
    if (slot.ser == ser && slot.gen == gen && slot.cap_id == m.cap_id && slot.first == first && slot.last == last)
        return true;
    if (range_valid(m, first, last - first + 1)) {
        bit_set_range(m.touched, first, last);
        slot = {ser, gen, m.cap_id, first, last};
        return true;
    }
    const auto t0 = std::chrono::steady_clock::now();
    const bool ok = cap_ensure_slow(m, first, last);
    g_cap_ensure_ns += std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now() - t0).count();
    if (ok) {
        bit_set_range(m.touched, first, last);
        slot = {ser, g_cap_valid_gen, m.cap_id, first, last};
    }
    return ok;
}"""
    text = replace_once(text, ens_old, ens_new, "p3_cap_ensure_memo")

    # A newly allocated overlapping chunk clears shared validity bits, even when
    # the affected range already has a memoized hit in this submission.
    text = replace_once(
        text,
        "        if (p1 > p0) mem::ww::invalidate(m.ww, p0, p1 - p0);",
        "        if (p1 > p0) {\n"
        "            mem::ww::invalidate(m.ww, p0, p1 - p0);\n"
        "            ++g_cap_valid_gen;\n"
        "        }",
        "p3_gen_bump_chunk_overlap",
    )

    # Bump g_cap_valid_gen at the remaining in-submission invalidation sites.
    text = replace_once(
        text,
        "mp->copied_at[static_cast<size_t>(p)] = 0;",
        "mp->copied_at[static_cast<size_t>(p)] = 0; ++g_cap_valid_gen;",
        "p3_gen_bump_sweep",
    )
    text = replace_once(
        text,
        "if (!pc) { mem::ww::invalidate(m.ww, p, q - p); g_cap_esc[kEscUpload]++; return false; }",
        "if (!pc) { mem::ww::invalidate(m.ww, p, q - p); ++g_cap_valid_gen; g_cap_esc[kEscUpload]++; return false; }",
        "p3_gen_bump_upload_fail",
    )
    text = replace_once(
        text,
        "    const bool stale = capture ? mem::ww::invalidate_and_test(m.ww, first, count)\n"
        "                               : mem::ww::any_valid(m.ww, first, count);",
        "    const bool stale = capture ? mem::ww::invalidate_and_test(m.ww, first, count)\n"
        "                               : mem::ww::any_valid(m.ww, first, count);\n"
        "    if (stale) ++g_cap_valid_gen;",
        "p3_gen_bump_gpu_write",
    )

    # Correlate driver handles with the NVN owner while both are available.
    text = replace_once(text, "#include <algorithm>", '#include <algorithm>\n#include "xc3_fault_trace.h"', "fault_header")
    def before(site: str, code: str) -> None:
        nonlocal text
        text = replace_once(text, site, code + "\n" + site, "lifetime_" + site.strip()[:32])
    before("    counters().pools_imported.fetch_add(1);",
           """    if (xc3_fault::enabled.load())
        xc3_fault::state->describe((uint64_t)c.buffer, size, what, (uint64_t)c.mem, 0, bci.usage, (uint64_t)g->base, off);""")
    before("    if (c.buffer) buffer_views_forget(c.buffer);",
           """    if (c.buffer && xc3_fault::enabled.load())
        xc3_fault::state->release((uint64_t)c.buffer, c.size, "destroy_chunk");""")
    before("    if (ci < m.chunk_host.size()) m.chunk_host[ci] = use_host ? 1 : 0;",
           """    if (xc3_fault::enabled.load())
        xc3_fault::state->describe((uint64_t)c.buffer, bytes, use_host ? "host-mirror" : "device-mirror",
            0, 0, usage, (uint64_t)m.pg->base, c_lo, m.cap_id);""")
    before("    out.offset = plan.offset;",
           """    if (m->pool_bytes >= xc3_fault::large && xc3_fault::enabled.load(std::memory_order_relaxed))
        xc3_fault::reference((uint64_t)cb, m->pool_bytes, current_serial(), write ? "mirror-write" : is_vertex ? "vertex" : "mirror-read");""")
    before("    out.offset = off - c->off;",
           """    if (c->size >= xc3_fault::large && xc3_fault::enabled.load(std::memory_order_relaxed))
        xc3_fault::reference((uint64_t)c->buffer, c->size, current_serial(), "host-import");""")
    before("            vkCmdCopyBuffer(pc, u.buffer, m.chunks[ci].buffer, 1, &c);",
           '            xc3_fault::reference((uint64_t)m.chunks[ci].buffer, m.chunks[ci].size, current_serial(), "prologue-copy");')
    before("        vkCmdCopyBuffer(cb, buf, m.chunks[ci].buffer, static_cast<uint32_t>(copies.size()), copies.data());",
           '        xc3_fault::reference((uint64_t)m.chunks[ci].buffer, m.chunks[ci].size, current_serial(), "capture-copy");')
    before("                if (src != cur_src || dst != cur_dst) {",
           '                xc3_fault::reference((uint64_t)src, m->chunks[ci].size, current_serial(), "writeback");')

    # Submit captures can outlive a pool or find its address reused by a new mirror.
    text = replace_once(text, "    std::vector<std::pair<Mirror*, uint64_t>> lost;",
                        "    struct LostPage { Mirror* m; uint64_t id, page; };\n    std::vector<LostPage> lost;", "capture_generation")
    text = replace_once(text, "cap->lost.emplace_back(mp, pages[k]);",
                        "cap->lost.push_back({mp, m.cap_id, pages[k]});", "save_generation")
    text = replace_once(text, "if (mirror_alive(l.first, l.first->cap_id)) mem::ww::release_written(l.first->ww, l.second);",
                        "if (mirror_alive(l.m, l.id)) mem::ww::release_written(l.m->ww, l.page);", "check_generation")
    text = replace_once(text, "    out_unregister(m);",
                        """    out_unregister(m);
    // A stale exclusion must not apply to a new mirror at the same address.
    std::erase_if(g_cap_wr, [m](const CapWrite& w) { return w.m == m; });
    std::erase_if(g_cap_wb, [m](const CapWrite& w) { return w.m == m; });""", "forget_capture_writes")
    write_changed(dst, text)


def patch_api_cmdbuf_p3(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    text = replace_once(
        text,
        "void gprof_note_recording(int64_t elapsed_ns, uint32_t cmds);",
        "void gprof_note_recording(int64_t elapsed_ns, uint32_t cmds);\n"
        "void p3_rec_cache_invalidate(const be::CmdList* list);",
        "p3_cmdbuf_decl_invalidate",
    )
    text = replace_once(
        text,
        "    cb->rec_start_ns = std::chrono::steady_clock::now().time_since_epoch().count();\n"
        "    ctl_need(cb, 16);",
        "    cb->rec_start_ns = std::chrono::steady_clock::now().time_since_epoch().count();\n"
        "    p3_rec_cache_invalidate(cb->rec.get());\n"
        "    ctl_need(cb, 16);",
        "p3_cmdbuf_begin_inv",
    )
    text = replace_once(
        text,
        "        list = std::move(cb->rec);",
        "        list = std::move(cb->rec);\n"
        "        p3_rec_cache_invalidate(list.get());",
        "p3_cmdbuf_end_inv",
    )
    text = replace_once(
        text,
        "    P_CallCommands p{static_cast<uint32_t>(count), 0};\n"
        "    cb->rec->emit(Op::CallCommands, p, handles, static_cast<uint32_t>(count) * 8u);",
        "    p3_rec_cache_invalidate(cb->rec.get());\n"
        "    P_CallCommands p{static_cast<uint32_t>(count), 0};\n"
        "    cb->rec->emit(Op::CallCommands, p, handles, static_cast<uint32_t>(count) * 8u);",
        "p3_cmdbuf_call_inv",
    )
    text = replace_once(
        text,
        "    if (!cb->recording || !cb->rec) return;\n"
        "    for (int i = 0; i < count; ++i) {",
        "    if (!cb->recording || !cb->rec) return;\n"
        "    p3_rec_cache_invalidate(cb->rec.get());\n"
        "    for (int i = 0; i < count; ++i) {",
        "p3_cmdbuf_copy_inv",
    )
    write_changed(dst, text)


def patch_api_cmd_state_p3(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    text = replace_once(
        text,
        '#include "nvn_impl.h"',
        '#include "nvn_impl.h"\n#include "nxrt/config.h"',
        "p3_cmdstate_include_config",
    )

    rec_cache_code = """namespace {

// P3: Zero-ABI-change thread-local per-CmdList recording cache.
// Strictly scoped to one active recording (keyed by CmdList* + rec_start_ns) and invalidated
// on BeginRecording, EndRecording, CallCommands, and CopyCommands. Never elides commands across
// secondary command lists or without a prior identical record in the same list.
struct P3RecCache {
    const CmdList* list = nullptr;
    int64_t start_ns = 0;

    // Hold deduplication: avoids repeated atomic ref/unref + held vector growth for the same Obj*.
    Obj* held_mru[16] = {};
    uint32_t held_pos = 0;

    // Exact per-list raw state tracking (0=Color, 1=ChannelMask, 2=DepthStencil, 3=Polygon, 4=Multisample, 5=Blend).
    uint8_t raw_valid = 0;
    uint8_t raw_bytes[6][0x18] = {};
    uint32_t raw_size[6] = {};

    // Per-stage program tracking (exact Program* bound per NVN shader stage bit 0..5).
    uint8_t prog_valid = 0;
    Program* prog_stage[6] = {};

    // Pool pointers.
    bool tpool_valid = false;
    bool spool_valid = false;
    TexturePool* tpool = nullptr;
    SamplerPool* spool = nullptr;

    // Single viewport / scissor tracking.
    bool vp0_valid = false;
    bool sc0_valid = false;
    float vp0[4] = {};
    int32_t sc0[4] = {};

    // Buffer slot tracking (Vertex[16], Uniform[6][16], Storage[6][16]).
    struct BufSlot { uint64_t addr; uint64_t size; };
    uint16_t vtx_valid = 0;
    BufSlot vtx[16] = {};
    uint16_t ubo_valid[6] = {};
    BufSlot ubo[6][16] = {};
    uint16_t ssbo_valid[6] = {};
    BufSlot ssbo[6][16] = {};

    // Texture / Image handle tracking.
    uint64_t tex_valid[6] = {};
    uint64_t tex[6][64] = {};
    uint16_t img_valid[6] = {};
    uint64_t img[6][16] = {};

    void reset(const CmdList* l, int64_t ns) {
        list = l;
        start_ns = ns;
        std::memset(held_mru, 0, sizeof held_mru);
        held_pos = 0;
        raw_valid = 0;
        prog_valid = 0;
        tpool_valid = spool_valid = false;
        vp0_valid = sc0_valid = false;
        vtx_valid = 0;
        std::memset(ubo_valid, 0, sizeof ubo_valid);
        std::memset(ssbo_valid, 0, sizeof ssbo_valid);
        std::memset(tex_valid, 0, sizeof tex_valid);
        std::memset(img_valid, 0, sizeof img_valid);
    }

    bool hold_seen_or_add(Obj* o) {
        if (!o) return true;
        for (int i = 0; i < 16; ++i) {
            if (held_mru[i] == o) return true;
        }
        held_mru[held_pos++ & 15u] = o;
        return false;
    }
};

thread_local P3RecCache t_p3_rec;

bool p3_rec_dedup_on() {
    static const bool on = nxrt::config_get_bool("nvn", "p3_rec_dedup", true);
    return on;
}

inline P3RecCache& p3_cache_for(const CommandBuffer* cb) {
    const CmdList* l = cb->rec.get();
    if (t_p3_rec.list != l || t_p3_rec.start_ns != cb->rec_start_ns)
        t_p3_rec.reset(l, cb->rec_start_ns);
    return t_p3_rec;
}

inline void p3_hold(CommandBuffer* cb, CmdList& l, Obj* o) {
    if (!o) return;
    if (p3_rec_dedup_on() && p3_cache_for(cb).hold_seen_or_add(o)) return;
    l.hold(o);
}

inline int p3_raw_slot(Op op) {
    switch (op) {
        case Op::BindColor: return 0;
        case Op::BindChannelMask: return 1;
        case Op::BindDepthStencil: return 2;
        case Op::BindPolygon: return 3;
        case Op::BindMultisample: return 4;
        case Op::BindBlend: return 5;
        default: return -1;
    }
}

CommandBuffer* cb_of(NVNcommandBuffer* c) { return host_of<CommandBuffer>(c); }"""

    text = replace_once(
        text,
        "namespace {\n\nCommandBuffer* cb_of(NVNcommandBuffer* c) { return host_of<CommandBuffer>(c); }",
        rec_cache_code,
        "p3_cmdstate_cache_def",
    )

    # Export invalidation hook for api_cmdbuf.cpp
    text = replace_once(
        text,
        "}  // namespace\n\nvoid register_api_cmd_state() {",
        "}  // namespace\n\nvoid p3_rec_cache_invalidate(const be::CmdList* list) {\n"
        "    if (!list || t_p3_rec.list == list) t_p3_rec.list = nullptr;\n"
        "}\n\nvoid register_api_cmd_state() {",
        "p3_cmdstate_invalidate_export",
    )

    # 1. Raw state dedup in record_state()
    rs_old = """template <class S>
void record_state(NVNcommandBuffer* c, Op op, const S* s) {
    if (!s) return;
    const P_RawState p = raw_state(s);
    with_rec(c, [&](CmdList& l) { l.emit(op, p); });
}"""
    rs_new = """template <class S>
void record_state(NVNcommandBuffer* c, Op op, const S* s) {
    if (!s) return;
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    const P_RawState p = raw_state(s);
    if (p3_rec_dedup_on()) {
        const int slot = p3_raw_slot(op);
        if (slot >= 0) {
            P3RecCache& rc = p3_cache_for(cb);
            const uint8_t bit = static_cast<uint8_t>(1u << slot);
            if ((rc.raw_valid & bit) && rc.raw_size[slot] == p.size &&
                std::memcmp(rc.raw_bytes[slot], p.bytes, p.size) == 0)
                return;
            rc.raw_valid |= bit;
            rc.raw_size[slot] = p.size;
            std::memcpy(rc.raw_bytes[slot], p.bytes, p.size);
        }
    }
    cb->rec->emit(op, p);
}"""
    text = replace_once(text, rs_old, rs_new, "p3_cmdstate_record_state")

    # 2. Buffer bind dedup in emit_buffers()
    eb_old = """void emit_buffers(NVNcommandBuffer* c, uint32_t kind, uint32_t stage, int first, int count, const NVNbufferRange* ranges) {
    if (count <= 0 || !ranges) return;
    const P_BindBuffers p{kind, stage, static_cast<uint32_t>(first), static_cast<uint32_t>(count)};
    const uint32_t bytes = static_cast<uint32_t>(count) * static_cast<uint32_t>(sizeof(NVNbufferRange));
    with_rec(c, [&](CmdList& l) { l.emit(Op::BindBuffers, p, ranges, bytes); });
}"""
    eb_new = """void emit_buffers(NVNcommandBuffer* c, uint32_t kind, uint32_t stage, int first, int count, const NVNbufferRange* ranges) {
    if (count <= 0 || !ranges) return;
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    if (p3_rec_dedup_on() && first >= 0 && kind != kBufXfb) {
        P3RecCache& rc = p3_cache_for(cb);
        uint16_t* valid = nullptr;
        P3RecCache::BufSlot* slots = nullptr;
        if (kind == kBufVertex) { valid = &rc.vtx_valid; slots = rc.vtx; }
        else if (kind == kBufUniform && stage < 6) { valid = &rc.ubo_valid[stage]; slots = rc.ubo[stage]; }
        else if (kind == kBufStorage && stage < 6) { valid = &rc.ssbo_valid[stage]; slots = rc.ssbo[stage]; }
        if (valid && first + count <= 16) {
            bool same = true;
            for (int i = 0; i < count; ++i) {
                const uint32_t k = static_cast<uint32_t>(first + i);
                const uint16_t bit = static_cast<uint16_t>(1u << k);
                if (!(*valid & bit) || slots[k].addr != ranges[i].address || slots[k].size != ranges[i].size) {
                    same = false;
                    *valid |= bit;
                    slots[k] = {ranges[i].address, ranges[i].size};
                }
            }
            if (same) return;
        }
    }
    const P_BindBuffers p{kind, stage, static_cast<uint32_t>(first), static_cast<uint32_t>(count)};
    const uint32_t bytes = static_cast<uint32_t>(count) * static_cast<uint32_t>(sizeof(NVNbufferRange));
    cb->rec->emit(Op::BindBuffers, p, ranges, bytes);
}"""
    text = replace_once(text, eb_old, eb_new, "p3_cmdstate_emit_buffers")

    # 3. Texture / Image handle dedup in emit_handles()
    eh_old = """void emit_handles(NVNcommandBuffer* c, Op op, NVNshaderStage stage, int first, int count, const uint64_t* handles) {
    if (count <= 0 || !handles) return;
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    const P_BindTextures p{static_cast<uint32_t>(stage), static_cast<uint32_t>(first), static_cast<uint32_t>(count), 0};
    const uint32_t bytes = static_cast<uint32_t>(count) * 8u;
    cb->rec->emit(op, p, handles, bytes);
    if (op == Op::BindTextures && cb->tpool && g_tex_prep_on.load(std::memory_order_relaxed))
        textures_note_bound(cb->tpool, handles, count);
}"""
    eh_new = """void emit_handles(NVNcommandBuffer* c, Op op, NVNshaderStage stage, int first, int count, const uint64_t* handles) {
    if (count <= 0 || !handles) return;
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    const uint32_t st = static_cast<uint32_t>(stage);
    if (p3_rec_dedup_on() && first >= 0 && st < 6) {
        P3RecCache& rc = p3_cache_for(cb);
        if (op == Op::BindTextures && first + count <= 64) {
            bool same = true;
            uint64_t& vm = rc.tex_valid[st];
            uint64_t* dst = rc.tex[st];
            for (int i = 0; i < count; ++i) {
                const uint32_t k = static_cast<uint32_t>(first + i);
                const uint64_t bit = 1ull << k;
                if (!(vm & bit) || dst[k] != handles[i]) {
                    same = false;
                    vm |= bit;
                    dst[k] = handles[i];
                }
            }
            if (same) return;
        } else if (op == Op::BindImages && first + count <= 16) {
            bool same = true;
            uint16_t& vm = rc.img_valid[st];
            uint64_t* dst = rc.img[st];
            for (int i = 0; i < count; ++i) {
                const uint32_t k = static_cast<uint32_t>(first + i);
                const uint16_t bit = static_cast<uint16_t>(1u << k);
                if (!(vm & bit) || dst[k] != handles[i]) {
                    same = false;
                    vm |= bit;
                    dst[k] = handles[i];
                }
            }
            if (same) return;
        }
    }
    const P_BindTextures p{st, static_cast<uint32_t>(first), static_cast<uint32_t>(count), 0};
    const uint32_t bytes = static_cast<uint32_t>(count) * 8u;
    cb->rec->emit(op, p, handles, bytes);
    if (op == Op::BindTextures && cb->tpool && g_tex_prep_on.load(std::memory_order_relaxed))
        textures_note_bound(cb->tpool, handles, count);
}"""
    text = replace_once(text, eh_old, eh_new, "p3_cmdstate_emit_handles")

    # 4. BindProgram dedup + p3_hold
    bp_old = """void nvnCommandBufferBindProgram(NVNcommandBuffer* c, const NVNprogram* program, int stages) {
    Program* prog = host_of<Program>(program);
    if (prog && prog->linked && !prog->gpl_bound.load(std::memory_order_relaxed)) {
        prog->gpl_bound.store(1, std::memory_order_relaxed);
        be::gpu::program_bound(prog->stage);
    }
    const P_BindProgram p{prog, static_cast<uint32_t>(stages), 0};
    with_rec(c, [&](CmdList& l) { l.hold(prog); l.emit(Op::BindProgram, p); });
}"""
    bp_new = """void nvnCommandBufferBindProgram(NVNcommandBuffer* c, const NVNprogram* program, int stages) {
    Program* prog = host_of<Program>(program);
    if (prog && prog->linked && !prog->gpl_bound.load(std::memory_order_relaxed)) {
        prog->gpl_bound.store(1, std::memory_order_relaxed);
        be::gpu::program_bound(prog->stage);
    }
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    const uint32_t st_mask = static_cast<uint32_t>(stages);
    if (p3_rec_dedup_on() && (st_mask & 0x3Fu) == st_mask && st_mask != 0) {
        P3RecCache& rc = p3_cache_for(cb);
        bool same = true;
        for (int s = 0; s < 6; ++s) {
            const uint8_t bit = static_cast<uint8_t>(1u << s);
            if (!(st_mask & bit)) continue;
            if (!(rc.prog_valid & bit) || rc.prog_stage[s] != prog) {
                same = false;
                rc.prog_valid |= bit;
                rc.prog_stage[s] = prog;
            }
        }
        if (same) return;
    }
    const P_BindProgram p{prog, st_mask, 0};
    p3_hold(cb, *cb->rec, prog);
    cb->rec->emit(Op::BindProgram, p);
}"""
    text = replace_once(text, bp_old, bp_new, "p3_cmdstate_bind_program")

    # 5. SetTexturePool / SetSamplerPool dedup + p3_hold (SetTexturePool resets tex_valid/img_valid)
    pool_old = """void nvnCommandBufferSetTexturePool(NVNcommandBuffer* c, const NVNtexturePool* pool) {
    TexturePool* tp = host_of<TexturePool>(pool);
    const P_Pool p{tp};
    with_rec(c, [&](CmdList& l) {
        l.hold(tp);
        l.emit(Op::SetTexturePool, p);
        if (CommandBuffer* cb = cb_of(c)) cb->tpool = tp;
    });
}
void nvnCommandBufferSetSamplerPool(NVNcommandBuffer* c, const NVNsamplerPool* pool) {
    SamplerPool* sp = host_of<SamplerPool>(pool);
    const P_Pool p{sp};
    with_rec(c, [&](CmdList& l) { l.hold(sp); l.emit(Op::SetSamplerPool, p); });
}"""
    pool_new = """void nvnCommandBufferSetTexturePool(NVNcommandBuffer* c, const NVNtexturePool* pool) {
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    TexturePool* tp = host_of<TexturePool>(pool);
    if (p3_rec_dedup_on()) {
        P3RecCache& rc = p3_cache_for(cb);
        if (rc.tpool_valid && rc.tpool == tp) return;
        rc.tpool_valid = true;
        rc.tpool = tp;
        std::memset(rc.tex_valid, 0, sizeof rc.tex_valid);
        std::memset(rc.img_valid, 0, sizeof rc.img_valid);
    }
    const P_Pool p{tp};
    p3_hold(cb, *cb->rec, tp);
    cb->rec->emit(Op::SetTexturePool, p);
    cb->tpool = tp;
}
void nvnCommandBufferSetSamplerPool(NVNcommandBuffer* c, const NVNsamplerPool* pool) {
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    SamplerPool* sp = host_of<SamplerPool>(pool);
    if (p3_rec_dedup_on()) {
        P3RecCache& rc = p3_cache_for(cb);
        if (rc.spool_valid && rc.spool == sp) return;
        rc.spool_valid = true;
        rc.spool = sp;
    }
    const P_Pool p{sp};
    p3_hold(cb, *cb->rec, sp);
    cb->rec->emit(Op::SetSamplerPool, p);
}"""
    text = replace_once(text, pool_old, pool_new, "p3_cmdstate_set_pools")

    # 6. Single Viewport / Scissor dedup (multi-rect calls invalidate vp0/sc0)
    vp_old = """void nvnCommandBufferSetViewport(NVNcommandBuffer* c, int x, int y, int w, int h) {
    const float r[4] = {static_cast<float>(x), static_cast<float>(y), static_cast<float>(w), static_cast<float>(h)};
    const P_Rects p{0, 1};
    with_rec(c, [&](CmdList& l) { l.emit(Op::SetViewports, p, r, static_cast<uint32_t>(sizeof r)); });
}
void nvnCommandBufferSetViewports(NVNcommandBuffer* c, int first, int count, const float* rects) {
    if (count <= 0 || !rects) return;
    const P_Rects p{static_cast<uint32_t>(first), static_cast<uint32_t>(count)};
    const uint32_t bytes = static_cast<uint32_t>(count) * 16u;
    with_rec(c, [&](CmdList& l) { l.emit(Op::SetViewports, p, rects, bytes); });
}
void nvnCommandBufferSetViewportSwizzles(NVNcommandBuffer*, int, int, const NVNviewportSwizzle*) {}   // not recorded

void nvnCommandBufferSetScissor(NVNcommandBuffer* c, int x, int y, int w, int h) {
    const int32_t r[4] = {x, y, w, h};
    const P_Rects p{0, 1};
    with_rec(c, [&](CmdList& l) { l.emit(Op::SetScissors, p, r, static_cast<uint32_t>(sizeof r)); });
}
void nvnCommandBufferSetScissors(NVNcommandBuffer* c, int first, int count, const int* rects) {
    if (count <= 0 || !rects) return;
    const P_Rects p{static_cast<uint32_t>(first), static_cast<uint32_t>(count)};
    const uint32_t bytes = static_cast<uint32_t>(count) * 16u;
    with_rec(c, [&](CmdList& l) { l.emit(Op::SetScissors, p, rects, bytes); });
}"""
    vp_new = """void nvnCommandBufferSetViewport(NVNcommandBuffer* c, int x, int y, int w, int h) {
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    const float r[4] = {static_cast<float>(x), static_cast<float>(y), static_cast<float>(w), static_cast<float>(h)};
    if (p3_rec_dedup_on()) {
        P3RecCache& rc = p3_cache_for(cb);
        if (rc.vp0_valid && std::memcmp(rc.vp0, r, sizeof r) == 0) return;
        rc.vp0_valid = true;
        std::memcpy(rc.vp0, r, sizeof r);
    }
    const P_Rects p{0, 1};
    cb->rec->emit(Op::SetViewports, p, r, static_cast<uint32_t>(sizeof r));
}
void nvnCommandBufferSetViewports(NVNcommandBuffer* c, int first, int count, const float* rects) {
    if (count <= 0 || !rects) return;
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    if (p3_rec_dedup_on()) {
        P3RecCache& rc = p3_cache_for(cb);
        if (first == 0 && count == 1) {
            if (rc.vp0_valid && std::memcmp(rc.vp0, rects, 16) == 0) return;
            rc.vp0_valid = true;
            std::memcpy(rc.vp0, rects, 16);
        } else if (first == 0) {
            rc.vp0_valid = false;
        }
    }
    const P_Rects p{static_cast<uint32_t>(first), static_cast<uint32_t>(count)};
    const uint32_t bytes = static_cast<uint32_t>(count) * 16u;
    cb->rec->emit(Op::SetViewports, p, rects, bytes);
}
void nvnCommandBufferSetViewportSwizzles(NVNcommandBuffer*, int, int, const NVNviewportSwizzle*) {}   // not recorded

void nvnCommandBufferSetScissor(NVNcommandBuffer* c, int x, int y, int w, int h) {
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    const int32_t r[4] = {x, y, w, h};
    if (p3_rec_dedup_on()) {
        P3RecCache& rc = p3_cache_for(cb);
        if (rc.sc0_valid && std::memcmp(rc.sc0, r, sizeof r) == 0) return;
        rc.sc0_valid = true;
        std::memcpy(rc.sc0, r, sizeof r);
    }
    const P_Rects p{0, 1};
    cb->rec->emit(Op::SetScissors, p, r, static_cast<uint32_t>(sizeof r));
}
void nvnCommandBufferSetScissors(NVNcommandBuffer* c, int first, int count, const int* rects) {
    if (count <= 0 || !rects) return;
    CommandBuffer* cb = cb_of(c);
    if (!cb || !cb->recording || !cb->rec) return;
    if (p3_rec_dedup_on()) {
        P3RecCache& rc = p3_cache_for(cb);
        if (first == 0 && count == 1) {
            if (rc.sc0_valid && std::memcmp(rc.sc0, rects, 16) == 0) return;
            rc.sc0_valid = true;
            std::memcpy(rc.sc0, rects, 16);
        } else if (first == 0) {
            rc.sc0_valid = false;
        }
    }
    const P_Rects p{static_cast<uint32_t>(first), static_cast<uint32_t>(count)};
    const uint32_t bytes = static_cast<uint32_t>(count) * 16u;
    cb->rec->emit(Op::SetScissors, p, rects, bytes);
}"""
    text = replace_once(text, vp_old, vp_new, "p3_cmdstate_vp_sc")

    # 7. Deduplicate holds in SetRenderTargets
    rt_old = """    with_rec(c, [&](CmdList& l) {
        for (uint32_t i = 0; i < p.count; ++i) l.hold(p.color[i].tex);
        l.hold(p.depth.tex);
        l.emit(Op::SetRenderTargets, p);
    });"""
    rt_new = """    if (CommandBuffer* cb = cb_of(c); cb && cb->recording && cb->rec) {
        CmdList& l = *cb->rec;
        for (uint32_t i = 0; i < p.count; ++i) p3_hold(cb, l, p.color[i].tex);
        p3_hold(cb, l, p.depth.tex);
        l.emit(Op::SetRenderTargets, p);
    }"""
    text = replace_once(text, rt_old, rt_new, "p3_cmdstate_rt_hold")

    write_changed(dst, text)


def patch_cmd_handles_p3(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    old = """        std::vector<uint64_t> drop;
        for (; it != g_regions.end() && it->first < list->mem_end; ++it) drop.push_back(it->second);
        for (uint64_t d : drop) drop_locked(d);"""
    new = """        uint64_t drop_small[16];
        size_t drop_n = 0;
        std::vector<uint64_t> drop_extra;
        for (; it != g_regions.end() && it->first < list->mem_end; ++it) {
            if (drop_n < 16) drop_small[drop_n++] = it->second;
            else drop_extra.push_back(it->second);
        }
        for (size_t i = 0; i < drop_n; ++i) drop_locked(drop_small[i]);
        for (uint64_t d : drop_extra) drop_locked(d);"""
    text = replace_once(text, old, new, "p3_handle_register_stack_drop")
    write_changed(dst, text)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pool-in", type=Path, required=True)
    ap.add_argument("--pool-out", type=Path, required=True)
    ap.add_argument("--cmdbuf-in", type=Path, required=True)
    ap.add_argument("--cmdbuf-out", type=Path, required=True)
    ap.add_argument("--cmdstate-in", type=Path, required=True)
    ap.add_argument("--cmdstate-out", type=Path, required=True)
    ap.add_argument("--handles-in", type=Path, required=True)
    ap.add_argument("--handles-out", type=Path, required=True)
    args = ap.parse_args()

    patch_gpu_pool_p3(args.pool_in, args.pool_out)
    patch_api_cmdbuf_p3(args.cmdbuf_in, args.cmdbuf_out)
    patch_api_cmd_state_p3(args.cmdstate_in, args.cmdstate_out)
    patch_cmd_handles_p3(args.handles_in, args.handles_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
