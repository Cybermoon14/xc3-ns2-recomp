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

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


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

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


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
    pw_gap_new = """        // P1: coalesce armed words across small gaps (default 4 words = 1 MiB) so GetWriteWatch avoids multi-MiB dead VAD scans.
        static const uint64_t kMaxGapWords = static_cast<uint64_t>(std::max<int64_t>(1, nxrt::config_get_int("memory", "ww_gap_words", 4)));"""
    text = replace_once(text, pw_gap_old, pw_gap_new, "ww_poll_gap")

    cp_gap_old = """    // R3: coalesce armed words across larger gaps (default 256 words = 64 MiB) to cut Windows GetWriteWatch syscall count.
    static const uint64_t kMaxGapWords = static_cast<uint64_t>(std::max<int64_t>(1, nxrt::config_get_int("memory", "ww_gap_words", 256)));"""
    cp_gap_new = """    // P1: coalesce armed words across small gaps (default 4 words = 1 MiB; measured optimal vs 64 MiB VAD scan cliff).
    static const uint64_t kMaxGapWords = static_cast<uint64_t>(std::max<int64_t>(1, nxrt::config_get_int("memory", "ww_gap_words", 4)));"""
    text = replace_once(text, cp_gap_old, cp_gap_new, "ww_capture_poll_gap")

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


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
