"""Generate R3 production temporal adapter (api_dlss_replay_r3.cpp, extras/taau.h, extras/taau.cpp,
extras/taau_shaders.inc) from the pinned v0.3.6 runtime sources without modifying the reference tree.

Improvements over R2 temporal probe:
1. Preserves forward-to-reversed depth conversion (PrepPush.invert_depth) for real Streamline DLSS SR
   and AMD FSR 3.1.6 on XC3 (which provides forward depth, flags=0x3).
2. Upgrades built-in TAAU compute shader (kTaauComp) with:
   - motion-adaptive variance box tightening (gamma 1.10 static -> 0.65 under motion),
   - velocity-based history weight attenuation + stronger clip rejection (6.0x),
   - zero-extra-fetch 3x3 depth-edge disocclusion damping around moving silhouettes,
   - lower default history_weight (6.0 vs 12.0) to eliminate sticky trails while preserving AA stability.
3. Keeps zero-overhead production path when dump_trigger/dump_every are unset, while retaining
   4-channel RGBA16F motion vector readback support when explicitly requested for visual A/B verification.
"""
from argparse import ArgumentParser
from pathlib import Path
import re
import runpy
import tempfile


def replace_once(src: str, old: str, new: str) -> str:
    n = src.count(old)
    if n != 1:
        raise RuntimeError(f"Temporal R3 anchor mismatch (count={n}): {old[:100]!r}")
    return src.replace(old, new)


def write_changed(path: Path, text: str) -> None:
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8", newline="\n")


def patch_api_dlss_replay(src: str) -> str:
    src = src.replace("\r\n", "\n")

    def chg(old: str, new: str) -> None:
        nonlocal src
        src = replace_once(src, old, new)

    chg('#include "api_dlss.h"', '#include "api_dlss.h"\n#include <filesystem>')
    # Lower default TAAU history_weight from 12.0 -> 6.0 for cleaner motion convergence (still configurable via INI)
    chg(
        'r.max_weight = static_cast<float>(std::clamp(config_get_double("dlss", "history_weight", 12.0), 2.0, 64.0));',
        'r.max_weight = static_cast<float>(std::clamp(config_get_double("dlss", "history_weight", 6.0), 2.0, 64.0));',
    )
    chg(
        "    bool dump_pair = false;   // the next evaluation is dumped too",
        "    Img dump_final;      // output-sized conversion target\n    unsigned dump_remaining = 0;",
    )
    chg(
        "    n.dump = Img();",
        "    n.dump = Img();\n"
        "    if (n.dump_final.img) device().destroy_image(n.dump_final.img);\n"
        "    n.dump_final = Img();",
    )
    chg(
        "    const bool second = n.dump_pair;\n"
        "    n.dump_pair = false;\n"
        "    if (every <= 0 || dumps >= max_dumps || (!second && n.evals % static_cast<uint64_t>(every) != 0)) return;",
        "    if (dumps >= max_dumps) return;\n"
        '    static const auto trigger = config_get_str("dlss", "dump_trigger", "");\n'
        "    if (every <= 0 && trigger.empty()) return;\n"
        '    static const auto burst = static_cast<unsigned>(std::clamp<int64_t>(config_get_int("dlss", "dump_burst", 2), 1, 16));\n'
        "    static std::filesystem::file_time_type last_request{};\n"
        "    bool requested = false;\n"
        "    if (!trigger.empty()) {\n"
        "        std::error_code error;\n"
        "        const auto modified = std::filesystem::last_write_time(trigger, error);\n"
        "        if (!error && modified != last_request) {\n"
        "            last_request = modified;\n"
        "            requested = true;\n"
        "        }\n"
        "    }\n"
        "    if (requested || (!n.dump_remaining && every > 0 && n.evals % static_cast<uint64_t>(every) == 0))\n"
        "        n.dump_remaining = burst;\n"
        "    if (!n.dump_remaining) return;",
    )
    chg(
        '    if (!ensure(n, n.dump, in, VK_FORMAT_R16G16B16A16_SFLOAT, "dlss dump")) return;',
        '    if (!ensure(n, n.dump, in, VK_FORMAT_R16G16B16A16_SFLOAT, "dlss dump")) return;\n'
        "    const VkExtent2D out{result.extent.width, result.extent.height};\n"
        '    if (!ensure(n, n.dump_final, out, VK_FORMAT_R16G16B16A16_SFLOAT, "dlss final dump")) return;',
    )
    chg(
        "    const bool mv_ok = motion && gpu::tex_gpu(motion) && gpu::tex_vk_format(motion) == VK_FORMAT_R16G16_SFLOAT && rm.w > 0 && rm.h > 0;",
        "    const VkFormat motion_format = motion && gpu::tex_gpu(motion) ? gpu::tex_vk_format(motion) : VK_FORMAT_UNDEFINED;\n"
        "    const unsigned mv_channels = motion_format == VK_FORMAT_R16G16_SFLOAT ? 2u\n"
        "                               : motion_format == VK_FORMAT_R16G16B16A16_SFLOAT ? 4u : 0u;\n"
        "    const bool mv_ok = mv_channels != 0 && rm.w > 0 && rm.h > 0;",
    )
    chg(
        "static_cast<VkDeviceSize>(mv.width) * mv.height * 4",
        "static_cast<VkDeviceSize>(mv.width) * mv.height * mv_channels * sizeof(uint16_t)",
    )
    chg("for (gfx::Buffer* b : {&bi, &bo, &bm})", "for (gfx::Buffer* b : {&bi, &bo, &bm, &bf})")
    chg("    n.dump_pair = !second;", "    --n.dump_remaining;")
    chg("    bool final_ok = false;", "    bool final_ok = false;\n    to_general(f, n.dump_final);")
    chg(
        "final_tex), VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, n.dump.img.image,",
        "final_tex), VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, n.dump_final.img.image,",
    )
    chg(
        "f.cb, n.dump.img.image, VK_IMAGE_LAYOUT_GENERAL, bf.buffer",
        "f.cb, n.dump_final.img.image, VK_IMAGE_LAYOUT_GENERAL, bf.buffer",
    )
    chg(
        r'mv %u %u\nmv_low_res %d\nreset %d\n",',
        r'mv %u %u\nmv_low_res %d\nreset %d\nmv_channels %u\nflags %d\nout %u %u\n",',
    )
    chg(
        "(e.net->flags & kDlssFlagMvLowRes) ? 1 : 0, e.p.reset);",
        "(e.net->flags & kDlssFlagMvLowRes) ? 1 : 0, e.p.reset, mv_channels, e.net->flags, out.width, out.height);",
    )
    chg(
        "    const VkExtent2D out{result.extent.width, result.extent.height};\n    f.defer([bi, bo, bm, bf, final_ok, in, out, mv,",
        "    f.defer([bi, bo, bm, bf, final_ok, in, out, mv, mv_channels,",
    )
    chg(
        "static_cast<size_t>(mv.width) * mv.height * 4",
        "static_cast<size_t>(mv.width) * mv.height * mv_channels * sizeof(uint16_t)",
    )
    chg(
        "    extras::TaauPrepFrame p = prep;\n    p.out_color",
        "    extras::TaauPrepFrame p = prep;\n"
        "    p.invert_depth = (e.net->flags & kDlssFlagDepthInverted) == 0;\n"
        "    p.out_color",
    )
    chg(
        "        if (run_sdk(f, u, n, *e, prep, in_img, out_img, tf.jitter, sdk_reset, frame_ms)) {",
        "        if (tf.depth != tf.color && tf.motion != tf.color &&\n"
        "            run_sdk(f, u, n, *e, prep, in_img, out_img, tf.jitter, sdk_reset, frame_ms)) {",
    )
    chg(
        "            n.sdk_valid = true;",
        "            if (!n.sdk_valid)\n"
        '                NXLOG_I(kTag, "%s evaluated real XC3 resources: %ux%u -> %ux%u, depth %s, reset %d",\n'
        "                        upscaler_name(u), in_img.width, in_img.height, out_img.width, out_img.height,\n"
        '                        tf.depth_inverted ? "reversed" : "forward converted to reversed", sdk_reset ? 1 : 0);\n'
        "            n.sdk_valid = true;",
    )
    chg('#include "api_dlss.h"',
        '#include "api_dlss.h"\n#if defined(OUROBOROS_SCENE_RESOLUTION)\n#include "xc3_scene_resolution.h"\n#endif')
    for mode in ("u", "active"):
        store_active = f"g_in_use.store(static_cast<int>({mode}), std::memory_order_relaxed);"
        chg(store_active, store_active + f"""
#if defined(OUROBOROS_SCENE_RESOLUTION)
    if (net.method == 0 && (net.flags & kDlssFlagMvLowRes) != 0 && e->depth && e->motion) {{
        const char* mode = {mode} == Upscaler::Bilinear ? "Spatial" : {mode} == Upscaler::Taau ? "TAAU" : upscaler_name({mode});
        ouroboros::scene_resolution::record(
            {{static_cast<unsigned>(c.w), static_cast<unsigned>(c.h)}},
            {{static_cast<unsigned>(ro.w), static_cast<unsigned>(ro.h)}},
            {{in_img.width, in_img.height}}, {{out_img.width, out_img.height}}, mode);
    }}
#endif""")
    return src


def build_taau_and_shaders(runtime: Path, out_extras: Path, glslang: str, spirv_val: str) -> None:
    out_extras.mkdir(parents=True, exist_ok=True)
    extras = runtime / "src/gfx/extras"

    header = (extras / "taau.h").read_text(encoding="utf-8").replace("\r\n", "\n")
    header = replace_once(header, "};\n\nclass Taau {", "    bool invert_depth = false;\n};\n\nclass Taau {")
    write_changed(out_extras / "taau.h", header)

    impl = (extras / "taau.cpp").read_text(encoding="utf-8").replace("\r\n", "\n")
    impl = replace_once(
        impl,
        "};\nstatic_assert(sizeof(PrepPush) == 64",
        "    uint32_t invert_depth;\n};\nstatic_assert(sizeof(PrepPush) == 68",
    )
    impl = replace_once(
        impl,
        "    vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, prep_pipe_);",
        "    p.invert_depth = f.invert_depth ? 1u : 0u;\n"
        "    vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, prep_pipe_);",
    )
    write_changed(out_extras / "taau.cpp", impl)

    upstream = runpy.run_path(str(runtime / "scripts/gen_taau_shaders.py"))

    # 1. Patch PREP shader with forward->reversed depth conversion for DLSS / FSR SDKs
    prep = replace_once(
        upstream["PREP"],
        "    vec2 mv_ratio;\n} pc;",
        "    vec2 mv_ratio;\n    uint invert_depth;\n} pc;",
    )
    prep = replace_once(
        prep,
        "    imageStore(o_depth, t, vec4(texelFetch(u_depth, ivec2(pc.depth_base + floor((vec2(t) + 0.5) * pc.depth_ratio)), 0).r, 0.0, 0.0, 0.0));",
        "    float d = texelFetch(u_depth, ivec2(pc.depth_base + floor((vec2(t) + 0.5) * pc.depth_ratio)), 0).r;\n"
        "    imageStore(o_depth, t, vec4(pc.invert_depth != 0u ? 1.0 - d : d, 0.0, 0.0, 0.0));",
    )

    # 2. Upgrade TAAU shader with motion-adaptive variance clamping, velocity weight decay, and depth-edge disocclusion damping
    taau = upstream["TAAU"]
    taau = replace_once(
        taau,
        "    ivec2 best = region(ic);   // the nearest-depth texel, the centre one on ties\n"
        "    float best_z = texelFetch(u_depth, aux(pc.depth_base, pc.depth_ratio, best), 0).r;",
        "    ivec2 best = region(ic);   // the nearest-depth texel, the centre one on ties\n"
        "    float best_z = texelFetch(u_depth, aux(pc.depth_base, pc.depth_ratio, best), 0).r;\n"
        "    float far_z = best_z;",
    )
    taau = replace_once(
        taau,
        "            if (inv ? z > best_z : z < best_z) {\n"
        "                best_z = z;\n"
        "                best = tc;\n"
        "            }",
        "            if (inv ? z > best_z : z < best_z) {\n"
        "                best_z = z;\n"
        "                best = tc;\n"
        "            }\n"
        "            if (inv ? z < far_z : z > far_z) {\n"
        "                far_z = z;\n"
        "            }",
    )
    taau = replace_once(
        taau,
        "    vec3 lo = max(bmin, mean - 1.25 * sd), hi = min(bmax, mean + 1.25 * sd);\n"
        "\n"
        "    ivec2 mt = (pc.flags & kMotionOut) != 0u ? ivec2(pc.mv_base + floor((vec2(o) + 0.5) * pc.mv_ratio)) : aux(pc.mv_base, pc.mv_ratio, best);\n"
        "    vec2 puv = uv + texelFetch(u_motion, mt, 0).rg * pc.mv_scale + pc.mv_offset;\n"
        "    float hw = 0.0;\n"
        "    vec3 hist = cur;\n"
        "    if ((pc.flags & kReset) == 0u && all(greaterThanEqual(puv, vec2(0.0))) && all(lessThanEqual(puv, vec2(1.0)))) {\n"
        "        vec3 hy = ycocg(tonemap(history(puv), k));\n"
        "        vec3 cy = clip_box(lo, hi, hy);\n"
        "        hist = rgb(cy);\n"
        "        hw = textureLod(u_hist, puv, 0.0).a * clamp(1.0 - 4.0 * length(cy - hy), 0.0, 1.0);\n"
        "    }",
        "    ivec2 mt = (pc.flags & kMotionOut) != 0u ? ivec2(pc.mv_base + floor((vec2(o) + 0.5) * pc.mv_ratio)) : aux(pc.mv_base, pc.mv_ratio, best);\n"
        "    vec2 mv_uv = texelFetch(u_motion, mt, 0).rg * pc.mv_scale + pc.mv_offset;\n"
        "    vec2 puv = uv + mv_uv;\n"
        "    float mv_px = length(mv_uv * pc.out_size);\n"
        "    float motion_t = clamp(mv_px * 0.25, 0.0, 1.0);\n"
        "    float depth_edge = clamp(abs(best_z - far_z) * 40.0, 0.0, 1.0);\n"
        "    float gamma = mix(1.10, 0.65, max(motion_t, depth_edge * 0.6));\n"
        "    vec3 lo = max(bmin, mean - gamma * sd), hi = min(bmax, mean + gamma * sd);\n"
        "    float hw = 0.0;\n"
        "    vec3 hist = cur;\n"
        "    if ((pc.flags & kReset) == 0u && all(greaterThanEqual(puv, vec2(0.0))) && all(lessThanEqual(puv, vec2(1.0)))) {\n"
        "        vec3 hy = ycocg(tonemap(history(puv), k));\n"
        "        vec3 cy = clip_box(lo, hi, hy);\n"
        "        hist = rgb(cy);\n"
        "        float vel_damp = mix(1.0, 0.35, motion_t) * mix(1.0, 0.40, depth_edge * motion_t);\n"
        "        hw = textureLod(u_hist, puv, 0.0).a * vel_damp * clamp(1.0 - 6.0 * length(cy - hy), 0.0, 1.0);\n"
        "    }",
    )

    with tempfile.TemporaryDirectory() as scratch:
        taau_words = upstream["compile_one"](glslang, spirv_val, scratch, "xc3_r3_taau", taau)
        prep_words = upstream["compile_one"](glslang, spirv_val, scratch, "xc3_r3_prep", prep)

    original = (extras / "taau_shaders.inc").read_text(encoding="utf-8").replace("\r\n", "\n")

    def fmt_array(name: str, words: list[int]) -> str:
        rows = ["    " + ", ".join(f"0x{w:08x}" for w in words[i:i + 8]) + "," for i in range(0, len(words), 8)]
        return f"static const uint32_t {name}[] = {{\n" + "\n".join(rows) + "\n};"

    shader, c1 = re.subn(r"static const uint32_t kTaauComp\[\] = \{.*?\n\};", fmt_array("kTaauComp", taau_words), original, flags=re.S)
    shader, c2 = re.subn(r"static const uint32_t kTaauPrepComp\[\] = \{.*?\n\};", fmt_array("kTaauPrepComp", prep_words), shader, flags=re.S)
    if c1 != 1 or c2 != 1:
        raise RuntimeError(f"Expected 1 kTaauComp and 1 kTaauPrepComp replacement, got {c1}, {c2}")
    write_changed(out_extras / "taau_shaders.inc", shader)


def main() -> int:
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--runtime", type=Path, required=True)
    ap.add_argument("--glslang", required=True)
    ap.add_argument("--spirv-val", required=True)
    args = ap.parse_args()
    build_taau_and_shaders(args.runtime, args.output.parent / "extras", args.glslang, args.spirv_val)
    write_changed(args.output, patch_api_dlss_replay(args.source.read_text(encoding="utf-8")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
