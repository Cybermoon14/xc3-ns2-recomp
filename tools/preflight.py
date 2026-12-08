"""Check source identities and candidate guest map before integrating the NS2 loader."""
import argparse
import csv
import json
import struct
import sys
from pathlib import Path

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from audit_nup import describe_exefs
from compare_nso import sha


TARGET_PROGRAM = "040074f013262001"
BASES = {
    "main": 0x7100000000,
    "sdk": 0x7500000000,
    "subsdk0": 0x7600000000,
    "rtld": 0x7700000000,
    "subsdk1": 0x7640000000,
    "subsdk2": 0x7680000000,
    "subsdk3": 0x76C0000000,
}


def generate_manifest(exefs, expected, output):
    """Write a build manifest from verified local NSO headers."""
    names = [*BASES, "main.npdm"]
    if set(expected) != set(names):
        raise ValueError("The executable identity set does not match Program 1.")
    rows = []
    fields = ["module", "build_id", "sha256", "file_bytes", "bss_bytes"]
    for segment in ("text", "rodata", "data"):
        fields.extend((f"{segment}_vaddr", f"{segment}_bytes"))
    for name in names:
        path = exefs / name
        if not 0 < path.stat().st_size <= 256 << 20:
            raise ValueError(f"Executable input exceeds bounds: {name}.")
        body = path.read_bytes()
        metadata = describe_exefs(body)
        if sha(body) != expected[name]:
            raise ValueError(f"Unexpected SHA-256 for {name}.")
        row = {"module": name, "sha256": expected[name], "file_bytes": len(body)}
        if name == "main.npdm":
            if metadata.get("program_id") != TARGET_PROGRAM:
                raise ValueError("Unexpected NPDM Program ID.")
        else:
            if metadata.get("format") != "NSO0":
                raise ValueError(f"Unexpected NSO header: {name}.")
            row.update(build_id=metadata["build_id"], bss_bytes=struct.unpack_from("<I", body, 0x3C)[0])
            for segment, offset in (("text", 0x10), ("rodata", 0x20), ("data", 0x30)):
                _, vaddr, size = struct.unpack_from("<3I", body, offset)
                row[f"{segment}_vaddr"] = hex(vaddr)
                row[f"{segment}_bytes"] = size
        rows.append(row)
    temporary = output.with_suffix(".tmp")
    with temporary.open("w", encoding="ascii", newline="") as stream:
        writer = csv.DictWriter(stream, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(output)


def plan(exefs, manifest):
    with manifest.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
        modules = {row["module"]: row for row in rows}
    expected_names = set(BASES) | {"main.npdm"}
    if set(modules) != expected_names or len(rows) != len(expected_names):
        raise ValueError("module manifest names do not match Program 1")
    npdm = (exefs / "main.npdm").read_bytes()
    if (sha(npdm) != modules["main.npdm"]["sha256"]
            or describe_exefs(npdm).get("program_id") != TARGET_PROGRAM):
        raise ValueError("unexpected NPDM SHA-256 or Program ID")
    planned = []
    for index, (name, base) in enumerate(BASES.items()):
        row = modules[name]
        data = (exefs / name).read_bytes()
        fmt = describe_exefs(data)
        if (fmt.get("build_id") != row["build_id"] or sha(data) != row["sha256"]
                or len(data) != int(row["file_bytes"])):
            raise ValueError(f"unexpected Build ID, SHA-256 or size: {name}")
        # Guest address spans include BSS and the 4 KiB rounding used by the baseline loader.
        end = max(int(row[f"{seg}_vaddr"], 16) + int(row[f"{seg}_bytes"])
                  for seg in ("text", "rodata", "data"))
        cap = (end + int(row["bss_bytes"]) + 4095) & ~4095
        if cap == 0 or base + cap >= 1 << 39:
            raise ValueError(f"module address or size exceeds mapped guest space: {name}")
        if any(base < saved["end"] and saved["base"] < base + cap for saved in planned):
            raise ValueError(f"candidate image overlaps another module: {name}")
        planned.append({"name": name, "index": index, "base": base, "end": base + cap,
                        "build_id": row["build_id"], "sha256": row["sha256"]})
    return {"program_id": TARGET_PROGRAM, "modules": planned,
            "status": "preflight_separation_only",
            "release_notes": {"candidate_layout": "XC2 NS2 Program 1 module bases",
                              "romfs_candidate": "010074f013263009",
                              "game_hooks_enabled": False}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exefs", type=Path)
    parser.add_argument("--manifest", type=Path, default=Path("reports/08_MODULE_MAP.csv"))
    args = parser.parse_args()
    print(json.dumps(plan(args.exefs, args.manifest), indent=2))


if __name__ == "__main__":
    main()
