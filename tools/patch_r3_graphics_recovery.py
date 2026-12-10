"""Generate R3 Enemy Rendering & Texture Recovery patches without modifying pinned references/.

Patches generated into build directory:
1. api_program_r3.cpp:
   - Enforces api_program.cpp's documented invariant ("A block missing from the shader cache leaves
     the program unlinked (its draws are skipped)"): when !all_found, clears all p->stage[] slots
     so a half-linked program (valid VS + missing FS) can NEVER execute an unintended depth-only
     silhouette draw that corrupts deferred lighting / DoF buffers. Legitimate depth-only passes
     (e.g., count == 1 with only VS, all_found == true) are 100% preserved.
2. nvn_replay_multipool.cpp (extension on top of MultiPoolSnap):
   - Exposes runtime controls [nvn] multipool_snap (default 1; 0 = single-slot reference mode B)
     and [nvn] multipool_strict_sync (default 0; 1 = force full pool resync on pool switch, mode C)
     for controlled A/B/C/D verification without rebuilding.
   - Deduplicates per-(shader, texture) warnings on storage-image non-storage-view hits (preserving
     diagnostic visibility while eliminating 10,000+ duplicate per-draw log-mutex stalls in combat).
"""
from argparse import ArgumentParser
from pathlib import Path


def replace_once(src: str, old: str, new: str) -> str:
    n = src.count(old)
    if n != 1:
        raise RuntimeError(f"R3 Graphics Recovery anchor mismatch (count={n}): {old[:100]!r}")
    return src.replace(old, new)


def write_changed(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8", newline="\n")


def patch_api_program(src: str) -> str:
    src = src.replace("\r\n", "\n")
    old = """    p->linked = all_found;
    if (all_found && gpu::active()) gpu::prewarm_program_shaders(p->stage);"""
    new = """    p->linked = all_found;
    if (!all_found) {
        // R3 Graphics Recovery: never leave partial stages (e.g., valid VS with missing FS) live
        // in p->stage[], which previously executed depth-only draws and left flat-gray silhouettes
        // in XC3's deferred G-buffer and DoF passes. Legitimate depth-only passes have all_found=true.
        for (int s = 0; s < 6; ++s) {
            p->stage[s] = nullptr;
            p->code_hash[s] = 0;
        }
    }
    if (all_found && gpu::active()) gpu::prewarm_program_shaders(p->stage);"""
    return replace_once(src, old, new)


def patch_nvn_replay(src: str) -> str:
    # The begin call writes the query index. Initialize it before constructing
    # the scope, so the destructor ends the same query instead of always index 0.
    src = replace_once(src, """struct DrawOccScope {
    bool on;
    uint32_t q = 0;
    DrawOccScope() : on(draw_occ_begin(&q)) {}""", """struct DrawOccScope {
    uint32_t q = 0;
    bool on = draw_occ_begin(&q);""")
    src = src.replace("\r\n", "\n")
    # 1. Deduplicate storage-image no-storage-view warning per (shader, tex_id) so diagnostic info is
    # preserved without 10,000+ repeated log writes per combat encounter.
    old_warn = """                if (r.tex) NXLOG_W(kTag, "storage image: texture %u (%s %dx%dx%d) has no storage view (gpu %d, storage usage %d)", r.tex->id, r.tex->fmt ? r.tex->fmt->name : "?",
                                   r.tex->b.width, r.tex->b.height, r.tex->b.depth, tex_gpu(r.tex) ? 1 : 0, tex_has_storage(r.tex) ? 1 : 0);"""
    new_warn = """                if (r.tex && first_time_key("storage-no-view " + (d.shader ? d.shader->hash : std::string("-")) + " " + std::to_string(r.tex->id)))
                    NXLOG_W(kTag, "storage image: fs/cs %s texture %u (%s %dx%dx%d) has no storage view (gpu %d, storage usage %d)",
                            d.shader ? d.shader->hash.c_str() : "-", r.tex->id, r.tex->fmt ? r.tex->fmt->name : "?",
                            r.tex->b.width, r.tex->b.height, r.tex->b.depth, tex_gpu(r.tex) ? 1 : 0, tex_has_storage(r.tex) ? 1 : 0);"""
    src = replace_once(src, old_warn, new_warn)

    # 2. Add runtime [nvn] multipool_snap and [nvn] multipool_strict_sync controls inside MultiPoolSnap
    old_sync = """    SnapT* sync(PoolT* p) {
        if (!p) return active;
        if (active->pool.get() == p) {
            ++hits_active;
            active->sync(p);
            return active;
        }
        size_t lru = 0;
        bool has_free = false;
        for (size_t i = 0; i < kSlots; ++i) {
            if (slots[i].pool.get() == p) {
                ++hits_slot;
                active = &slots[i];
                stamp[i] = ++tick;
                active->sync(p);
                return active;
            }
            if (!slots[i].pool && !has_free) { lru = i; has_free = true; }
            if (!has_free && stamp[i] < stamp[lru]) lru = i;
        }
        if (has_free) ++misses_free;
        else ++evictions;
        active = &slots[lru];
        stamp[lru] = ++tick;
        active->sync(p);
        return active;
    }"""
    new_sync = """    SnapT* sync(PoolT* p) {
        if (!p) return active;
        static const bool mp_enabled = nxrt::config_get_bool("nvn", "multipool_snap", true);
        static const bool mp_strict = nxrt::config_get_bool("nvn", "multipool_strict_sync", false);
        if (!mp_enabled) {
            active = &slots[0];
            if (active->pool.get() == p) ++hits_active;
            else ++evictions;
            active->sync(p);
            return active;
        }
        if (active->pool.get() == p) {
            ++hits_active;
            active->sync(p);
            return active;
        }
        size_t lru = 0;
        bool has_free = false;
        for (size_t i = 0; i < kSlots; ++i) {
            if (slots[i].pool.get() == p) {
                ++hits_slot;
                active = &slots[i];
                stamp[i] = ++tick;
                if (mp_strict) active->version = ~0ull;
                active->sync(p);
                return active;
            }
            if (!slots[i].pool && !has_free) { lru = i; has_free = true; }
            if (!has_free && stamp[i] < stamp[lru]) lru = i;
        }
        if (has_free) ++misses_free;
        else ++evictions;
        active = &slots[lru];
        stamp[lru] = ++tick;
        active->sync(p);
        return active;
    }"""
    src = replace_once(src, old_sync, new_sync)

    # SpoolSnap caches the actual VkSampler. Match every tuning input used by sampler_for().
    begin = src.index("struct SpoolSnap {")
    end = src.index("    VkSampler get_vk(", begin)
    snap = src[begin:end]
    snap = replace_once(snap, "    float bias = 1e9f;\n",
                        "    float bias = 1e9f;\n    float upscale_bias = 0.0f;\n")
    snap = replace_once(
        snap,
        '''        const int a = nxrt::gfx::tuning().anisotropy.load(std::memory_order_relaxed);
        const float b = nxrt::gfx::tuning().lod_bias.load(std::memory_order_relaxed);
        if (pool.get() == sp && version == v && aniso == a && bias == b) return;''',
        '''        const auto& tuning = nxrt::gfx::tuning();
        const int a = tuning.anisotropy.load(std::memory_order_relaxed);
        const float b = tuning.lod_bias.load(std::memory_order_relaxed);
        const float u = tuning.upscale_lod_bias.load(std::memory_order_relaxed);
        const bool tuning_changed = aniso != a || bias != b || upscale_bias != u;
        if (pool.get() == sp && version == v && !tuning_changed) return;''',
    )
    snap = replace_once(snap, "            if (aniso != a || bias != b) {", "            if (tuning_changed) {")
    snap = replace_once(snap, "            bias = b;\n", "            bias = b;\n            upscale_bias = u;\n")
    snap = replace_once(snap, "        bias = b;\n    }", "        bias = b;\n        upscale_bias = u;\n    }")
    return src[:begin] + snap + src[end:]


def patch_r4_program_binding(src: str) -> str:
    src = replace_once(src, "struct GState {", 'struct GState {\n    uint32_t failed_program_stages = 0;')
    anchor = "    const ShaderInfo* vs = S.stage[kVertex];\n    if (!vs) { log_once("
    src = replace_once(src, anchor,
                       "    if (S.failed_program_stages & ouroboros::graphics_stage_mask) return false;\n" + anchor)
    old = """void apply_bind_program(const P_BindProgram& p) {
    for (int st = 0; st < 6; ++st)
        if (p.stages & (1u << st)) S.stage[st] = p.program ? p.program->stage[st] : nullptr;"""
    new = """bool apply_bind_program(const P_BindProgram& p) {
    const bool changed = ouroboros::apply_program_mask(S, p.program, p.stages);"""
    src = replace_once(src, old, new)
    old = """    }
}

// [nvn] same_binds"""
    src = replace_once(src, old, """    }
    return changed;
}

// [nvn] same_binds""")
    old = """            for (int st = 0; st < 6; ++st)
                if ((p.stages & (1u << st)) && S.stage[st] != (p.program ? p.program->stage[st] : nullptr)) return false;
            return true;"""
    new = """            const uint32_t stages = p.stages & (ouroboros::graphics_stage_mask | ouroboros::compute_stage_mask);
            const bool failed = p.program && !p.program->linked;
            if ((S.failed_program_stages & stages) != (failed ? stages : 0)) return false;
            for (int st = 0; st < 6; ++st)
                if ((stages & (1u << st)) && S.stage[st] != (p.program && !failed ? p.program->stage[st] : nullptr))
                    return false;
            return true;"""
    src = replace_once(src, old, new)
    begin = "                bool same = check_same;\n                if (check_same) ++g_rs.binds;\n                for (int st = 0; st < 6; ++st) {"
    end = "                if (same) { ++g_rs.binds_same; if (sb_on) break; }"
    first_indices = src.count(begin)
    if first_indices != 1:
        raise ValueError("Replay program bind anchor changed")
    start = src.index(begin)
    stop = src.index(end, start)
    src = src[:start] + """                if (check_same) ++g_rs.binds;
                const bool changed = apply_bind_program(p);
                const bool same = check_same && !changed;
""" + src[stop:]
    return '#include "program_bind_state.h"\n' + src


def main() -> int:
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("--api-program-in", type=Path, required=True)
    ap.add_argument("--api-program-out", type=Path, required=True)
    ap.add_argument("--nvn-replay-in", type=Path, required=True)
    ap.add_argument("--nvn-replay-out", type=Path, required=True)
    ap.add_argument("--r4-program-binding", action="store_true")
    args = ap.parse_args()

    ap_src = args.api_program_in.read_text(encoding="utf-8")
    write_changed(args.api_program_out, patch_api_program(ap_src))

    rp_src = args.nvn_replay_in.read_text(encoding="utf-8")
    replay = patch_nvn_replay(rp_src)
    if args.r4_program_binding:
        replay = patch_r4_program_binding(replay)
    write_changed(args.nvn_replay_out, replay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
