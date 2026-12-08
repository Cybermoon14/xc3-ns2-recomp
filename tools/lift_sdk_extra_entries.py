"""Lift the 16 symbol-less libjpeg-turbo NEON routines from read-only XC3 NS2 sdk NSO.

Upstream reference: references/xc3-linux-port/recomp/games/xc3ns2/config.py (GPL-3.0-or-later).
These 16 routines in sdk (0x5bf50..0x5ea88) are called indirectly through sdk+0xe74ef8 by
nn::image::JpegDecoder when entering gameplay/menus and are absent from the initial m4 lift.
Generated C++ is written only to the requested build-tree path (outside Git).
"""
from __future__ import annotations

import argparse
import pathlib
import sys

SDK_BASE = 0x7500000000
EXPECTED_BUILD_ID_PREFIX = "41D4DE4A3B78214AD20C896960DF0E5EA0ED595F"
SDK_JPEG_EXTRA_OFFSETS = [
    0x5BF50, 0x5C1B8, 0x5C420, 0x5C688,
    0x5C8F0, 0x5CB58, 0x5D034, 0x5D354,
    0x5D674, 0x5D938, 0x5DBFC, 0x5DEC0,
    0x5E184, 0x5E448, 0x5E70C, 0x5EA88,
]
SDK_JPEG_END = 0x60674
AARCH64_RET_X30 = 0xD65F03C0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sdk", required=True, help="Path to read-only sdk NSO")
    ap.add_argument("--recomp-dir", required=True, help="Path to nxrecomp Python package parent dir")
    ap.add_argument("--out", required=True, help="Output C++ file path (in build directory)")
    args = ap.parse_args()

    sys.path.insert(0, str(pathlib.Path(args.recomp_dir).resolve()))
    from nxrecomp.config import GameConfig
    from nxrecomp.image import Image
    from nxrecomp.program import Env, lift_function

    sdk_path = pathlib.Path(args.sdk)
    if not sdk_path.is_file():
        raise FileNotFoundError(f"sdk NSO not found: {sdk_path}")

    img = Image.from_nso(sdk_path.read_bytes(), SDK_BASE, "sdk")
    build_id = img.meta["build_id"].upper()
    if not build_id.startswith(EXPECTED_BUILD_ID_PREFIX):
        raise ValueError(f"sdk Build ID mismatch: got {build_id}, expected prefix {EXPECTED_BUILD_ID_PREFIX}")
    if not img.meta["segments_sha_ok"]:
        raise ValueError("sdk NSO segment SHA-256 verification failed")

    class SdkCfg(GameConfig):
        extra_entries = {"sdk": SDK_JPEG_EXTRA_OFFSETS}

    env = Env(img, SdkCfg(), full=True)
    env.compute_starts()

    # The pinned lifter inserts a one-instruction placeholder for unnamed extra
    # entries. These routines are contiguous in the verified SDK, ending at
    # the final RET before the three alignment words at 0x60674..0x6067c.
    bounds = dict(zip(SDK_JPEG_EXTRA_OFFSETS, [*SDK_JPEG_EXTRA_OFFSETS[1:], SDK_JPEG_END]))
    for start, end in bounds.items():
        entry, limit = SDK_BASE + start, SDK_BASE + end
        if not env.text_lo <= entry < limit <= env.text_hi or env.word(limit - 4) != AARCH64_RET_X30:
            raise ValueError(f"SDK JPEG function has an unexpected extent: 0x{entry:x}..0x{limit:x}")
        env.ends[entry] = limit

    bodies: list[str] = []
    entries: list[int] = []
    total_insns = 0
    for off in SDK_JPEG_EXTRA_OFFSETS:
        entry = SDK_BASE + off
        text, n_insns, bad, pads = lift_function(env, entry)
        if n_insns != (bounds[off] - off) // 4:
            raise RuntimeError(f"Incomplete SDK JPEG function at 0x{entry:x}: emitted {n_insns} instructions")
        if bad:
            raise RuntimeError(f"Unimplemented instructions in 0x{entry:x}: {bad[:3]}")
        if pads:
            raise RuntimeError(f"Unexpected landing pads in 0x{entry:x}: {pads}")
        total_insns += n_insns
        entries.append(entry)
        bodies.append(text)

    entry_set = set(entries)
    externs = [a for a in env.wanted if a not in entry_set]

    out_lines = [
        "/* generated at build time by tools/lift_sdk_extra_entries.py -- do not commit */",
        "#include <nxrecomp/cxx.h>",
        "#include \"nxrt/dispatch.h\"",
        "#include \"nxrt/log.h\"",
        "",
    ]
    for a in externs:
        out_lines.append(f"void f_{a:x}(Ctx *__restrict c);")
    for a in entries:
        out_lines.append(f"void f_{a:x}(Ctx *__restrict c);")
    out_lines.append("")
    out_lines.extend(bodies)
    out_lines.append("")
    out_lines.append("namespace ouroboros {")
    out_lines.append("void register_sdk_jpeg_extra_entries() {")
    for a in entries:
        out_lines.append(f"    nxrt::fn_register(0x{a:x}ULL, &f_{a:x});")
    out_lines.append(
        f"    NXLOG_I(\"ouroboros\", \"registered {len(entries)} sdk libjpeg-turbo NEON extra entries (0x750005bf50..0x750005ea88, {total_insns} insns)\");"
    )
    out_lines.append("}")
    out_lines.append("}  // namespace ouroboros")
    out_lines.append("")

    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(out_lines), encoding="utf-8")
    print(f"wrote {out_path} ({len(entries)} functions, {total_insns} insns, build_id={build_id[:40]})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
