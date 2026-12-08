"""Exercise the source installer lifter with a synthetic AArch64 NSO."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile


def arm64_nso():
    text = bytearray(24)
    struct.pack_into("<II4I", text, 0, 0xD503201F, 0x200,
                     0xD2800540, 0xD65F03C0, 0xD2800020, 0xD65F03C0)
    rodata = bytearray(0x80)
    rodata[:4] = b"MOD0"
    struct.pack_into("<iiii", rodata, 4, 0x100, 0x340, 0x340, -0x200)
    # ELF dynamic symbols describe two hand-written MOV/RET functions.
    struct.pack_into("<IBBHQQ", rodata, 0x20 + 24, 1, 0x12, 0, 1, 8, 8)
    struct.pack_into("<IBBHQQ", rodata, 0x20 + 48, 7, 0x12, 0, 1, 16, 8)
    names = b"\0first\0second\0"
    rodata[0x68:0x68 + len(names)] = names
    data = b"".join(struct.pack("<qQ", tag, value) for tag, value in
                    ((6, 0x220), (5, 0x268), (10, len(names)), (0, 0)))
    header = bytearray(0x100)
    header[:4] = b"NSO0"
    contents = bytearray()
    for slot, (address, segment) in enumerate(((0, text), (0x200, rodata), (0x300, data))):
        struct.pack_into("<III", header, 0x10 + slot * 0x10, 0x100 + len(contents), address, len(segment))
        struct.pack_into("<I", header, 0x60 + slot * 4, len(segment))
        start = 0xA0 + slot * 32
        header[start:start + 32] = hashlib.sha256(segment).digest()
        contents.extend(segment)
    return header + contents


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("lifter", type=Path)
    args = cli.parse_args()
    root = args.root.resolve(strict=True)
    lifter = args.lifter.resolve(strict=True)
    sys.path[:0] = [str(root / "tools"), str(root / "launcher")]
    from build_inputs import LIFTER
    from lift_profile import generate, lifter_command, tool_commit

    if tool_commit(lifter, os.environ.get("OUROBOROS_QA_GIT", "git")) != LIFTER:
        raise ValueError("Unexpected lifter revision.")
    report = json.loads(subprocess.check_output(
        lifter_command(lifter, "--preflight"), encoding="utf-8"))
    if not report["isolated"]:
        raise RuntimeError("The lifting subprocess did not run in isolated mode.")
    help_text = subprocess.check_output(lifter_command(lifter, "lift", "--help"), encoding="utf-8")
    if "usage: nxrecomp lift" not in help_text:
        raise RuntimeError("The nxrecomp CLI did not expose its Lift entry point.")
    with tempfile.TemporaryDirectory(prefix="Ouroboros Ação 日本語 ") as scratch:
        work = Path(scratch)
        out = work / "generated"
        out.mkdir()
        (work / "rtld").write_bytes(arm64_nso())
        generate(out, {"name": "rtld", "base": 0x7100000000, "index": 0}, work, lifter, 2)
        generated = out / "rtld-lift"
        source = "".join(shard.read_text(encoding="utf-8") for shard in generated.glob("c_*.cpp"))
        if "f_7100000008" not in source or "f_7100000010" not in source:
            raise RuntimeError("The synthetic function symbols were not lifted.")
        report["synthetic"] = {"input_bytes": (work / "rtld").stat().st_size,
                               "shards": len(list(generated.glob("c_*.cpp"))),
                               "functions": 2, "jobs": 2, "unicode_and_spaces": True}
    print(json.dumps(report))


if __name__ == "__main__":
    main()
