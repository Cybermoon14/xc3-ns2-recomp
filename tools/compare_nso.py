"""Compare NSO metadata and uniquely named function exports in two ExeFS trees."""
import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import re
import struct
import sys


NSO_NAME = re.compile(r"(main|rtld|sdk|subsdk[0-9]+)\Z")


def module_files(root):
    return {path.name: path for path in root.iterdir() if path.is_file() and NSO_NAME.fullmatch(path.name)}


def sha(body):
    return hashlib.sha256(body).hexdigest()


def normalize(body):
    """Clear displacement bits in A64 PC-relative encodings. Retain opcodes and register fields."""
    result = bytearray()
    for word, in struct.iter_unpack("<I", body):
        if word & 0x7C000000 == 0x14000000:  # B, BL
            word &= 0xFC000000
        elif word & 0xFF000010 == 0x54000000 or word & 0x7E000000 == 0x34000000:  # B.cond, CBZ
            word &= ~0x00FFFFE0
        elif word & 0x7E000000 == 0x36000000:  # TBZ, TBNZ
            word &= ~0x0007FFE0
        elif word & 0x1F000000 == 0x10000000:  # ADR, ADRP
            word &= ~0x60FFFFE0
        elif word & 0x3B000000 == 0x18000000:  # literal load or prefetch
            word &= ~0x00FFFFE0
        result += struct.pack("<I", word)
    return result


def load_module(path, loader):
    size = path.stat().st_size
    if size < 0x100 or size > 128 * 1024**2:
        raise ValueError(f"NSO outside supported file size: {path.name}")
    with path.open("rb") as stream:
        header = stream.read(0x100)
    if header[:4] != b"NSO0":
        raise ValueError(f"unexpected executable format: {path.name}")
    flags, = struct.unpack_from("<I", header, 0xC)
    layout = [struct.unpack_from("<III", header, 0x10 + index * 16) for index in range(3)]
    bss, = struct.unpack_from("<I", header, 0x3C)
    if max(va + length for _, va, length in layout) + bss > 512 * 1024**2:
        raise ValueError(f"NSO memory image exceeds local cap: {path.name}")
    encoded_sizes = struct.unpack_from("<3I", header, 0x60)
    for (offset, _, length), stored in zip(layout, encoded_sizes):
        if offset > size or stored > size - offset or length > 256 * 1024**2:
            raise ValueError(f"NSO segment exceeds local bounds: {path.name}")
    nso = loader(path)
    segments = {}
    for index, (label, (va, length)) in enumerate(zip(("text", "rodata", "data"),
                                                     (nso.text, nso.rodata, nso.data))):
        if (va, length) != layout[index][1:]:
            raise ValueError(f"NSO segment length mismatch: {path.name}/{label}")
        digest = sha(memoryview(nso.image)[va:va + length])
        start = 0xA0 + 32 * index
        checked = bool(flags & (8 << index))
        if checked and digest != header[start:start + 32].hex():
            raise ValueError(f"NSO segment digest mismatch: {path.name}/{label}")
        segments[label] = {"vaddr": va, "size": length, "sha256": digest,
                           "header_digest_verified": checked}
    facts = {"build_id": header[0x40:0x60].hex(),
             "file_sha256": sha(path.read_bytes()), "file_size": size, "segments": segments,
             "bss": nso.bss_size, "unwind_header": [nso.eh_start, nso.eh_end],
             "relocation_types": dict(Counter(record[1] for record in nso.relocs)),
             "imports": len(nso.imports()), "exports": len(nso.exports()),
             "needed": nso.needed, "dynamic_tags": [hex(tag) for tag in sorted(nso.dyn)]}
    return nso, facts


def functions(nso):
    symbols = defaultdict(set)
    low, length = nso.text
    high = low + length
    for name, info, _, value, size in nso.exports():
        if info & 15 == 2 and size > 0 and (value | size) & 3 == 0 and low <= value <= high - size:
            symbols[name].add((value, size))
    return symbols


def matches(module, left, right):
    left_symbols = functions(left)
    right_symbols = functions(right)
    for name in sorted(left_symbols.keys() | right_symbols.keys()):
        a = sorted(left_symbols.get(name, ()))
        b = sorted(right_symbols.get(name, ()))
        row = {"module": module, "symbol": name, "switch1": repr(a), "switch2": repr(b)}
        if not a or not b:
            yield dict(row, confidence="UNMATCHED", evidence="no sized export with this name on one side")
            continue
        if len(a) != 1 or len(b) != 1:
            yield dict(row, confidence="AMBIGUOUS", evidence="multiple ranges for one name")
            continue
        av, al = a[0]
        bv, bl = b[0]
        a_code = left.image[av:av + al]
        b_code = right.image[bv:bv + bl]
        if a_code == b_code:
            yield dict(row, confidence="HIGH_CONFIDENCE", evidence="same unique export and identical full body bytes")
        elif al == bl and normalize(a_code) == normalize(b_code):
            yield dict(row, confidence="PROBABLE", evidence="same unique export; only masked PC-relative bits differ")
        else:
            yield dict(row, confidence="AMBIGUOUS", evidence="same unique export; body difference needs review")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loader", required=True, type=Path, help="pinned xc3-recomp/recomp directory")
    parser.add_argument("--left", required=True, type=Path)
    parser.add_argument("--right", required=True, type=Path)
    parser.add_argument("--modules", required=True, type=Path)
    parser.add_argument("--matches", required=True, type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.loader.resolve()))
    from nso import Nso
    left = module_files(args.left)
    right = module_files(args.right)
    if not left or not right:
        parser.error("both inputs must contain named NSO modules")
    modules = {}
    all_rows = []
    for name in sorted(left.keys() | right.keys()):
        left_nso, left_facts = load_module(left[name], Nso) if name in left else (None, None)
        right_nso, right_facts = load_module(right[name], Nso) if name in right else (None, None)
        rows = list(matches(name, left_nso, right_nso)) if left_nso and right_nso else []
        all_rows.extend(rows)
        modules[name] = {"switch1": left_facts, "switch2": right_facts,
                         "export_matches": dict(Counter(row["confidence"] for row in rows)),
                         "switch1_sized_function_names": len(functions(left_nso)) if left_nso else 0,
                         "switch2_sized_function_names": len(functions(right_nso)) if right_nso else 0}
    args.modules.write_text(json.dumps(modules, indent=2) + "\n", encoding="utf-8")
    with args.matches.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, ["module", "symbol", "switch1", "switch2", "confidence", "evidence"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(all_rows)


if __name__ == "__main__":
    main()
