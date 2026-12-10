"""Adapt NXRT's performance overlay and attachment profile for XC3 scene resolution."""
from argparse import ArgumentParser
from pathlib import Path

import runpy

helpers = runpy.run_path(str(Path(__file__).with_name("patch_r3_temporal.py")))
replace_once = helpers["replace_once"]
write_changed = helpers["write_changed"]


def patch_overlay(src: str) -> str:
    src = replace_once(src, '#include "nxrt/overlay.h"', '#include "nxrt/overlay.h"\n#include "xc3_scene_resolution.h"')
    first = "    // Display & Resolution section\n"
    last = "\n    if (fg.requested) {"
    begin = src.index(first)
    end = src.index(last, begin)
    return src[:begin] + """    // Display and resolution. Use the active reconstruction's sampled 3D region.
    const auto scene = ouroboros::scene_resolution::current();
    const bool fixed = ouroboros::scene_resolution::fixed_requested();
    std::snprintf(buf1, sizeof buf1, "%ux%u", f.extent.width, f.extent.height);
    draw_kv(y, cCyan, zh ? "窗口输出" : "Output", buf1); y += line_h;
    const char* policy = zh ? "动态" : "Dynamic";
    if (fixed) {
        if (!ouroboros::scene_resolution::fixed_applied())
            policy = zh ? "动态 (请求 1920x1080)" : "Dynamic (requested 1920x1080)";
        else if (!scene.scene)
            policy = zh ? "1920x1080 (待测量)" : "1920x1080 (awaiting scene)";
        else if (scene.scene == ouroboros::scene_resolution::presentation_1080p)
            policy = zh ? "1920x1080 (已测量)" : "1920x1080 (measured)";
        else
            policy = zh ? "1920x1080 (未达到)" : "1920x1080 (mismatch)";
    }
    draw_kv(y, cCyan, zh ? "请求的内部尺寸" : "Requested internal", policy); y += line_h;
    if (scene.scene && f.extent.width && f.extent.height) {
        const double w_scale = 100.0 * scene.scene.width / f.extent.width;
        const double h_scale = 100.0 * scene.scene.height / f.extent.height;
        std::snprintf(buf1, sizeof buf1, "%ux%u (%.1f%% x %.1f%%)", scene.scene.width, scene.scene.height, w_scale, h_scale);
    } else {
        std::snprintf(buf1, sizeof buf1, "%s", zh ? "暂无测量" : "Unavailable");
    }
    draw_kv(y, cCyan, zh ? "3D 场景" : "3D scene", buf1); y += line_h;
    draw_kv(y, cCyan, zh ? "重建" : "Reconstruction",
            scene.reconstruction ? scene.reconstruction : (zh ? "暂无测量" : "Unavailable")); y += line_h;
""" + src[end:]


def patch_texture(src: str) -> str:
    src = replace_once(src, '#include "nxrt/config.h"', '#include "nxrt/config.h"\n#include "xc3_scene_resolution.h"')
    return replace_once(
        src,
        '        const std::string key = nxrt::config_get_str("upscale", "render_quality", "");',
        '''        // The fixed guest scene uses the native attachment scale. Keep the
        // user's stored attachment profile for subsequent dynamic launches.
        const std::string key = ouroboros::scene_resolution::fixed_applied()
                                    ? "native" : nxrt::config_get_str("upscale", "render_quality", "");''',
    )


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("overlay", type=Path)
    parser.add_argument("texture", type=Path)
    args = parser.parse_args()
    source = args.runtime / "src/gfx"
    write_changed(args.overlay, patch_overlay((source / "overlay.cpp").read_text(encoding="utf-8")))
    write_changed(args.texture, patch_texture((source / "nvn/nvn_gpu_texture.cpp").read_text(encoding="utf-8")))
