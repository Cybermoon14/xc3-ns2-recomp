"""Audit ARH1 paths against the staged ARD and report observed resource origins."""
import argparse
from collections import Counter
import csv
import mmap
from pathlib import Path, PurePosixPath
import struct
import sys

FIELDS = ("path", "source", "title_id", "status", "bytes", "offset", "detail")
UPGRADE = "010074f013263009"
UPGRADE_ROMFS = Path("aoc") / UPGRADE / "romfs"
HEADER = struct.Struct("<4sIII")


def inspect_payload(image, entry):
    offset, compressed, uncompressed, flags, _ = entry
    if offset > len(image):
        return "INVALID_OFFSET", "offset beyond ARD"
    if flags & 2:
        if offset + 0x30 + compressed > len(image):
            return "INVALID_SIZE", "XBC1 header or extent beyond ARD"
        magic, codec, decoded, encoded = HEADER.unpack_from(image, offset)
        if magic != b"xbc1":
            return "INVALID_OFFSET", "compressed extent does not start at XBC1"
        if encoded != compressed or (uncompressed and decoded != uncompressed):
            return "INVALID_SIZE", "XBC1 sizes differ from ARH"
        if codec not in (1, 3):
            return "UNKNOWN_DEPENDENCY", f"XBC1 codec {codec}"
        return "FOUND_IN_ADDON", f"XBC1 codec={codec} header and bounds verified"
    if offset + (uncompressed or compressed) > len(image):
        return "INVALID_SIZE", "raw extent beyond ARD"
    return "FOUND_IN_ADDON", "raw extent bounds verified"


def resolve_required(raw, content, known, base=None, update=None):
    path = PurePosixPath(raw)
    if path.is_absolute() or ".." in path.parts or "\\" in raw or ":" in raw:
        raise ValueError("required path must name a relative RomFS resource")
    if update is not None and (update / path).is_file():
        return {"path": raw, "status": "FOUND_IN_UPDATE", "source": "explicit update RomFS",
                "bytes": (update / path).stat().st_size, "detail": "candidate search order"}
    if path.as_posix() in known:
        row = dict(known[path.as_posix()])
        row["detail"] = "requested candidate: " + row["detail"]
        return row
    if (content / UPGRADE_ROMFS / path).is_file():
        return {"path": raw, "status": "FOUND_IN_ADDON", "source": "addon 0009 / loose",
                "title_id": UPGRADE, "bytes": (content / UPGRADE_ROMFS / path).stat().st_size}
    if base is not None and (base / path).is_file():
        return {"path": raw, "status": "FOUND_IN_BASE", "source": "explicit base RomFS",
                "bytes": (base / path).stat().st_size, "detail": "candidate search order"}
    return {"path": raw, "status": "MISSING", "detail": "not found in examined candidate roots"}


def audit(content, reference, required, receipt, output, base=None, update=None):
    sys.path.insert(0, str(reference.resolve()))
    from tour_list import Arh

    with (content / UPGRADE_ROMFS / "bf3.ard").open("rb") as data, receipt.open(encoding="utf-8-sig", newline="") as inventory:
        with mmap.mmap(data.fileno(), 0, access=mmap.ACCESS_READ) as image, output.open("w", encoding="utf-8", newline="") as csvfile:
            arh = Arh((content / UPGRADE_ROMFS / "bf3.arh").read_bytes())
            rows = csv.DictWriter(csvfile, FIELDS, lineterminator="\n")
            rows.writeheader()
            rows.writerows(csv.DictReader(inventory))
            known = {}
            counts = Counter()
            for path, index in arh.paths():
                origin = {"path": path, "source": "addon 0009 / bf3.ard", "title_id": UPGRADE}
                if index is None or not 0 <= index < len(arh.files):
                    result = dict(origin, status="INVALID_OFFSET", detail="trie index outside ARH")
                else:
                    entry = arh.files[index]
                    status, detail = inspect_payload(image, entry)
                    result = dict(origin, status=status, offset=entry[0], bytes=entry[2], detail=detail)
                rows.writerow(result)
                known[path.lstrip("/")] = result
                counts[result["status"]] += 1
            for raw in required:
                rows.writerow(resolve_required(raw, content, known, base, update))
            rows.writerow({"path": "<standalone base RomFS>", "status": "UNKNOWN_DEPENDENCY",
                           "detail": "base package absent from NUP; necessity requires boot trace"})
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("content", type=Path)
    parser.add_argument("reference_tools", type=Path)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--require", action="append", default=[])
    parser.add_argument("--base", type=Path)
    parser.add_argument("--update", type=Path)
    args = parser.parse_args()
    print(dict(audit(args.content, args.reference_tools, args.require, args.receipt, args.output, args.base, args.update)))


if __name__ == "__main__":
    main()
