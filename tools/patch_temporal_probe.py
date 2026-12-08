"""Generate the XC3 temporal diagnostic adapter from the pinned v0.3.6 translation unit."""
from argparse import ArgumentParser
from pathlib import Path
import re
import runpy
import tempfile


def replace(source, original, revised):
    if source.count(original) != 1:
        raise RuntimeError(f"Temporal runtime anchor changed: {original[:100]!r}")
    return source.replace(original, revised)


def patch(source):
    def change(original, revised):
        nonlocal source
        source = replace(source, original, revised)

    change('#include "api_dlss.h"', '#include "api_dlss.h"\n#include <filesystem>')
    change('    bool dump_pair = false;   // the next evaluation is dumped too',
           '    Img dump_final;      // output-sized conversion target\n    unsigned dump_remaining = 0;')
    change('    n.dump = Img();', '''    n.dump = Img();
    if (n.dump_final.img) device().destroy_image(n.dump_final.img);
    n.dump_final = Img();''')
    change('''    const bool second = n.dump_pair;
    n.dump_pair = false;
    if (every <= 0 || dumps >= max_dumps || (!second && n.evals % static_cast<uint64_t>(every) != 0)) return;''',
           '''    if (dumps >= max_dumps) return;
    static const auto trigger = config_get_str("dlss", "dump_trigger", "");
    static const auto burst = static_cast<unsigned>(std::clamp<int64_t>(config_get_int("dlss", "dump_burst", 2), 1, 16));
    static std::filesystem::file_time_type last_request{};
    bool requested = false;
    if (!trigger.empty()) {
        std::error_code error;
        const auto modified = std::filesystem::last_write_time(trigger, error);
        if (!error && modified != last_request) {
            last_request = modified;
            requested = true;
        }
    }
    if (requested || (!n.dump_remaining && every > 0 && n.evals % static_cast<uint64_t>(every) == 0))
        n.dump_remaining = burst;
    if (!n.dump_remaining) return;''')
    change('    if (!ensure(n, n.dump, in, VK_FORMAT_R16G16B16A16_SFLOAT, "dlss dump")) return;',
           '''    if (!ensure(n, n.dump, in, VK_FORMAT_R16G16B16A16_SFLOAT, "dlss dump")) return;
    const VkExtent2D out{result.extent.width, result.extent.height};
    if (!ensure(n, n.dump_final, out, VK_FORMAT_R16G16B16A16_SFLOAT, "dlss final dump")) return;''')
    change('    const bool mv_ok = motion && gpu::tex_gpu(motion) && gpu::tex_vk_format(motion) == VK_FORMAT_R16G16_SFLOAT && rm.w > 0 && rm.h > 0;',
           '''    const VkFormat motion_format = motion && gpu::tex_gpu(motion) ? gpu::tex_vk_format(motion) : VK_FORMAT_UNDEFINED;
    const unsigned mv_channels = motion_format == VK_FORMAT_R16G16_SFLOAT ? 2u
                               : motion_format == VK_FORMAT_R16G16B16A16_SFLOAT ? 4u : 0u;
    const bool mv_ok = mv_channels != 0 && rm.w > 0 && rm.h > 0;''')
    change('static_cast<VkDeviceSize>(mv.width) * mv.height * 4',
           'static_cast<VkDeviceSize>(mv.width) * mv.height * mv_channels * sizeof(uint16_t)')
    change('for (gfx::Buffer* b : {&bi, &bo, &bm})', 'for (gfx::Buffer* b : {&bi, &bo, &bm, &bf})')
    change('    n.dump_pair = !second;', '    --n.dump_remaining;')
    change('    bool final_ok = false;', '    bool final_ok = false;\n    to_general(f, n.dump_final);')
    change('final_tex), VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, n.dump.img.image,',
           'final_tex), VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, n.dump_final.img.image,')
    change('f.cb, n.dump.img.image, VK_IMAGE_LAYOUT_GENERAL, bf.buffer', 'f.cb, n.dump_final.img.image, VK_IMAGE_LAYOUT_GENERAL, bf.buffer')
    change(r'mv %u %u\nmv_low_res %d\nreset %d\n",', r'mv %u %u\nmv_low_res %d\nreset %d\nmv_channels %u\nflags %d\nout %u %u\n",')
    change('(e.net->flags & kDlssFlagMvLowRes) ? 1 : 0, e.p.reset);',
           '(e.net->flags & kDlssFlagMvLowRes) ? 1 : 0, e.p.reset, mv_channels, e.net->flags, out.width, out.height);')
    change('    const VkExtent2D out{result.extent.width, result.extent.height};\n    f.defer([bi, bo, bm, bf, final_ok, in, out, mv,',
           '    f.defer([bi, bo, bm, bf, final_ok, in, out, mv, mv_channels,')
    change('static_cast<size_t>(mv.width) * mv.height * 4',
           'static_cast<size_t>(mv.width) * mv.height * mv_channels * sizeof(uint16_t)')
    change('    extras::TaauPrepFrame p = prep;\n    p.out_color',
           '    extras::TaauPrepFrame p = prep;\n'
           '    p.invert_depth = (e.net->flags & kDlssFlagDepthInverted) == 0;\n    p.out_color')
    change('        if (run_sdk(f, u, n, *e, prep, in_img, out_img, tf.jitter, sdk_reset, frame_ms)) {',
           '        if (tf.depth != tf.color && tf.motion != tf.color &&\n'
           '            run_sdk(f, u, n, *e, prep, in_img, out_img, tf.jitter, sdk_reset, frame_ms)) {')
    change('            n.sdk_valid = true;',
           """            if (!n.sdk_valid)
                NXLOG_I(kTag, "%s evaluated real XC3 resources: %ux%u -> %ux%u, depth %s, reset %d",
                        upscaler_name(u), in_img.width, in_img.height, out_img.width, out_img.height,
                        tf.depth_inverted ? "reversed" : "forward converted to reversed", sdk_reset ? 1 : 0);
            n.sdk_valid = true;"""
           )
    return source


def write_changed(path, result):
    if not path.exists() or result != path.read_text(encoding="utf-8"):
        path.write_text(result, encoding="utf-8", newline="\n")


def sdk_depth_adapter(runtime, output, glslang, spirv_val):
    """Adapt the SDK prep pass, preserving the guest's forward depth in built-in TAAU."""
    output.mkdir(parents=True, exist_ok=True)
    extras = runtime / "src/gfx/extras"
    header = (extras / "taau.h").read_text(encoding="utf-8")
    header = replace(header, "};\n\nclass Taau {", "    bool invert_depth = false;\n};\n\nclass Taau {")
    write_changed(output / "taau.h", header)
    implementation = (extras / "taau.cpp").read_text(encoding="utf-8")
    implementation = replace(implementation, '};\nstatic_assert(sizeof(PrepPush) == 64',
                             '    uint32_t invert_depth;\n};\nstatic_assert(sizeof(PrepPush) == 68')
    implementation = replace(implementation, '    vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, prep_pipe_);',
                             '    p.invert_depth = f.invert_depth ? 1u : 0u;\n'
                             '    vkCmdBindPipeline(cb, VK_PIPELINE_BIND_POINT_COMPUTE, prep_pipe_);')
    write_changed(output / "taau.cpp", implementation)
    upstream = runpy.run_path(str(runtime / "scripts/gen_taau_shaders.py"))
    prep = replace(upstream["PREP"], "    vec2 mv_ratio;\n} pc;", "    vec2 mv_ratio;\n    uint invert_depth;\n} pc;")
    prep = replace(prep,
        "    imageStore(o_depth, t, vec4(texelFetch(u_depth, ivec2(pc.depth_base + floor((vec2(t) + 0.5) * pc.depth_ratio)), 0).r, 0.0, 0.0, 0.0));",
        """    float d = texelFetch(u_depth, ivec2(pc.depth_base + floor((vec2(t) + 0.5) * pc.depth_ratio)), 0).r;
    imageStore(o_depth, t, vec4(pc.invert_depth != 0u ? 1.0 - d : d, 0.0, 0.0, 0.0));""")
    with tempfile.TemporaryDirectory() as scratch:
        words = upstream["compile_one"](glslang, spirv_val, scratch, "xc3_sdk_prep", prep)
    original = (extras / "taau_shaders.inc").read_text(encoding="utf-8")
    rows = ["    " + ", ".join(f"0x{w:08x}" for w in words[i:i + 8]) + "," for i in range(0, len(words), 8)]
    shader, count = re.subn(r"static const uint32_t kTaauPrepComp\[\] = \{.*?\n\};",
                           "static const uint32_t kTaauPrepComp[] = {\n" + "\n".join(rows) + "\n};",
                           original, flags=re.S)
    if count != 1:
        raise RuntimeError("Expected exactly one pinned prep shader")
    write_changed(output / "taau_shaders.inc", shader)


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--runtime", type=Path, required=True)
    cli.add_argument("--glslang", required=True)
    cli.add_argument("--spirv-val", required=True)
    args = cli.parse_args()
    sdk_depth_adapter(args.runtime, args.output.parent / "extras", args.glslang, args.spirv_val)
    result = patch(args.source.read_text(encoding="utf-8"))
    write_changed(args.output, result)


if __name__ == "__main__":
    main()
