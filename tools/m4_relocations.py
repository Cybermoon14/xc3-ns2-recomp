"""Independently expand the XC3 RELR tables and catalogue intermodule references."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
import struct
import sys

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from compare_nso import load_module
from preflight import BASES, plan

DT_RELA, DT_RELASZ = 7, 8
DT_JMPREL, DT_PLTRELSZ = 23, 2
DT_RELRSZ, DT_RELR, DT_RELRENT = 35, 36, 37
WORD = struct.Struct("<Q")


def relr_offsets(words, writable):
    next_slot = None
    seen = set()
    for word in words:
        if not word & 1:
            offsets = (word,)
            next_slot = word + 8
        else:
            if next_slot is None:
                raise ValueError("RELR bitmap precedes an address")
            first_slot = next_slot
            offsets = (first_slot + 8 * bit for bit in range(63) if word & (2 << bit))
            next_slot += 63 * 8
        for offset in offsets:
            if offset & 7 or not writable(offset):
                raise ValueError(f"RELR target not aligned and writable: {offset:#x}")
            if offset in seen:
                raise ValueError(f"duplicate RELR target: {offset:#x}")
            seen.add(offset)
            yield offset


def words(image, offset, size, stride=8):
    if offset < 0 or size < 0 or size % stride or offset + size > len(image):
        raise ValueError("invalid relocation table bounds")
    return [WORD.unpack_from(image, address)[0] for address in range(offset, offset + size, stride)]


def audit_relocations(exefs, loader, manifest, output, link_map):
    profile = plan(exefs, manifest)
    modules = {name: load_module(exefs / name, loader)[0] for name in BASES}
    providers = defaultdict(set)
    for name, nso in modules.items():
        for sym, info, _, _, _ in nso.exports():
            if info >> 4 in (1, 2):
                providers[sym].add(name)

    with output.open("w", encoding="ascii", newline="\n") as audit, link_map.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(("module", "base", "relocation_offset", "type", "symbol", "candidate_providers", "classification"))
        for placed in profile["modules"]:
            name = placed["name"]
            base = placed["base"]
            image = modules[name]
            data_start, data_size = image.data
            writable = lambda offset: data_start <= offset <= data_start + data_size + image.bss_size - 8
            tags = image.dyn
            relr_table = words(image.image, tags.get(DT_RELR, 0), tags.get(DT_RELRSZ, 0))
            if tags.get(DT_RELRENT, 8) != 8:
                raise ValueError(f"{name}: invalid DT_RELRENT")
            offsets = list(relr_offsets(relr_table, writable))
            rela = set(words(image.image, tags.get(DT_RELA, 0), tags.get(DT_RELASZ, 0), 24))
            plt = set(words(image.image, tags.get(DT_JMPREL, 0), tags.get(DT_PLTRELSZ, 0), 24))
            if set(offsets) & (rela | plt):
                raise ValueError(f"{name}: RELR target also present in RELA or PLT")
            for offset in offsets:
                addend = WORD.unpack_from(image.image, offset)[0]
                audit.write(f"{name}\t{offset:x}\t{((base + addend) & ((1 << 64) - 1)):x}\n")
            writer.writerow((name, hex(base), "", "RELR", "", name, f"validated {len(offsets)} target offsets"))
            for offset, typ, sym_index, addend in image.relocs:
                if not sym_index and typ != 1031:
                    continue
                sym, info, section, _, _ = image.syms[sym_index]
                choices = [name] if section else sorted(providers[sym] - {name})
                if typ == 1031 and not sym_index:
                    state = f"TLSDESC local module, addend {addend}; execution required"
                elif section:
                    state = "local"
                elif not choices:
                    state = "undefined weak" if info >> 4 == 2 else "no named guest provider"
                else:
                    state = "unique named guest provider" if len(choices) == 1 else "precedence to confirm"
                writer.writerow((name, hex(base), hex(offset), typ, sym, " ".join(choices), state))
            print(f"{name}: {len(offsets)} RELR targets from {len(relr_table)} encoded words, {len(rela)} RELA, {len(plt)} PLT")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("exefs", "manifest", "loader", "output", "link-map"):
        parser.add_argument(f"--{flag}", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.loader.resolve()))
    from nso import Nso
    audit_relocations(args.exefs, Nso, args.manifest, args.output, args.link_map)


if __name__ == "__main__":
    main()
