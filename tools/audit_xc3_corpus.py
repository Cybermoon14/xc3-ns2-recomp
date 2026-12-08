#!/usr/bin/env python3
"""Inventory the local XC3 dump and verify indexed archive headers without extracting assets."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
import hashlib
import json
import mmap
from pathlib import Path, PurePosixPath
import struct
import sys

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from audit_nup import NO_DIR, PACKAGE, TOC, Nup, audit as audit_nup, describe_exefs
from stage_m4_content import walk

ARH_HEADER = struct.Struct("<4s9I")
ARH_ENTRY = struct.Struct("<QIIII")
XBC_HEADER = struct.Struct("<4sIII")
TARGET_PROGRAM = "040074f013262001"
EXPECTED_MODULES = frozenset(("main", "rtld", "sdk", "subsdk0", "subsdk1", "subsdk2", "subsdk3"))


@dataclass(frozen=True)
class Entry:
    index: int
    offset: int
    packed: int
    decoded: int
    flags: int

    @property
    def size(self):
        return 0x30 + self.packed if self.flags & 2 else self.decoded or self.packed


class ArchiveIndex:
    """ARH1 file table and reverse-parent trie, with validated extents and leaf indices."""

    def __init__(self, data: bytes):
        if len(data) < ARH_HEADER.size:
            raise ValueError("truncated ARH1 header")
        magic, _, _, str_at, str_size, trie_at, trie_size, file_at, count, key = ARH_HEADER.unpack_from(data)
        if magic != b"arh1" or trie_size % 8 or not trie_size:
            raise ValueError("invalid ARH1 magic or trie size")
        extents = sorted(((str_at, str_size), (trie_at, trie_size), (file_at, count * ARH_ENTRY.size)))
        end = ARH_HEADER.size
        for offset, size in extents:
            if offset < end or offset + size > len(data):
                raise ValueError("ARH1 table overlap or out-of-bounds extent")
            end = offset + size

        strings = self._decode(data, str_at, str_size, key)
        nodes = tuple(struct.iter_unpack("<ii", self._decode(data, trie_at, trie_size, key)))
        children = [[] for _ in nodes]
        for child, (_, parent) in enumerate(nodes[1:], 1):
            if 0 <= parent < len(nodes) and nodes[parent][0] >= 0:
                edge = nodes[parent][0] ^ child
                if 0 < edge < 256:
                    children[parent].append((edge, child))

        self.entries = tuple(
            Entry(i, offset, packed, decoded, flags)
            for i, (offset, packed, decoded, flags, _) in enumerate(
                ARH_ENTRY.iter_unpack(data[file_at:file_at + count * ARH_ENTRY.size])
            )
        )
        self.paths: dict[int, list[str]] = {}
        visited = set()
        stack = [(0, b"")]
        while stack:
            node, prefix = stack.pop()
            if node in visited:
                raise ValueError("cycle in ARH1 trie")
            visited.add(node)
            nxt = nodes[node][0]
            if nxt >= 0:
                stack.extend((child, prefix + bytes([edge])) for edge, child in children[node])
                continue
            end = strings.find(b"\0", -nxt)
            if end == -1 or end + 5 > len(strings):
                raise ValueError("ARH1 leaf string or index outside table")
            index, = struct.unpack_from("<I", strings, end + 1)
            if index >= count:
                raise ValueError(f"ARH1 file index out of bounds: {index}")
            path = (prefix + strings[-nxt:end]).decode("latin-1").lstrip("/")
            self.paths.setdefault(index, []).append(path)

    @staticmethod
    def _decode(data, offset, size, key):
        decoded = bytearray(data[offset:offset + size])
        key ^= 0xF3F35353
        for pos in range(0, size - size % 4, 4):
            word, = struct.unpack_from("<I", decoded, pos)
            struct.pack_into("<I", decoded, pos, word ^ key)
        return decoded


def entry_status(image, entry: Entry) -> str:
    if entry.offset + entry.size > len(image):
        return "outside_archive"
    if not entry.flags & 2:
        return "raw"
    magic, codec, decoded, packed = XBC_HEADER.unpack_from(image, entry.offset)
    if magic != b"xbc1" or packed != entry.packed or (entry.decoded and decoded != entry.decoded):
        return "header_mismatch"
    return {1: "zlib", 3: "zstd"}.get(codec, f"unsupported_codec_{codec}")


def archive_pairs(content):
    archives = {p.with_suffix(""): p for p in content.rglob("*.ard")}
    indexes = {p.with_suffix(""): p for p in content.rglob("*.arh")}
    for stem in sorted(archives.keys() | indexes.keys()):
        yield archives.get(stem), indexes.get(stem)


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inspect_exefs(exefs):
    modules = []
    for path in sorted(exefs.iterdir()):
        if not path.is_file():
            continue
        with path.open("rb") as stream:
            header = stream.read(0x100)
        build_id = header[0x40:0x60].hex() if header.startswith(b"NSO0") else None
        modules.append({"name": path.name, "bytes": path.stat().st_size, "sha256": sha256(path), "build_id": build_id})
    return modules


def addon_payloads(path, packages):
    """Map extracted add-on paths to the verified NUP TOC's original payload identities."""
    with path.open("rb") as stream:
        container = Nup(stream)
        for item in packages:
            if item["kind"] not in ("addon", "addon_update"):
                continue
            row_at = TOC.size + PACKAGE.size * item["index"]
            romfs = PACKAGE.unpack_from(container.data, row_at)[3]
            if romfs == NO_DIR:
                continue
            root = PurePosixPath("aoc", item["title_id"], "romfs")
            for parts, record in walk(container, romfs):
                yield root.joinpath(*parts).as_posix(), record["size"], record["sha256"]


def inventory(content, exefs, nup, out, hash_archives=False):
    out.mkdir(parents=True, exist_ok=True)
    metadata = audit_nup(nup)
    modules = inspect_exefs(exefs)
    updates = [row for row in metadata["packages"] if row["title_id"] == TARGET_PROGRAM and row["kind"] == "update"]
    if len(updates) != 1:
        raise ValueError(f"expected one update ExeFS for {TARGET_PROGRAM}")
    expected = {row["name"]: row["sha256"] for row in updates[0]["exefs"] if row.get("payload_verified")}
    staged = {row["name"]: row["sha256"] for row in modules}
    if staged != expected or {row["name"] for row in modules if row["build_id"]} != EXPECTED_MODULES:
        raise ValueError("staged ExeFS differs from the verified NUP payloads")
    program = describe_exefs((exefs / "main.npdm").read_bytes())["program_id"]
    if program != TARGET_PROGRAM:
        raise ValueError(f"unexpected staged NPDM program ID: {program}")
    nacp = (content / "control.nacp").read_bytes()
    version = nacp[0x3060:0x3070].split(b"\0", 1)[0].decode("ascii")
    if version != "3.0.0":
        raise ValueError(f"unexpected staged display version: {version}")
    expected_payloads = {name: (size, digest) for name, size, digest in addon_payloads(nup, metadata["packages"])}
    comparisons = {}
    for name, (size, expected_digest) in expected_payloads.items():
        path = content / name
        actual_size = path.stat().st_size if path.is_file() else None
        actual_digest = sha256(path) if hash_archives and actual_size == size else None
        status = ("missing" if actual_size is None else "size_mismatch" if actual_size != size
                  else "size_match" if actual_digest is None else
                  "sha256_match" if actual_digest == expected_digest else "sha256_mismatch")
        comparisons[name] = {"status": status, "bytes": actual_size, "expected_sha256": expected_digest,
                             "sha256": actual_digest}
    totals = Counter()
    extension_counts = Counter()
    archives = []
    with (out / "RESOURCE_INVENTORY.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("source", "record", "resource", "offset", "packed", "decoded", "flags", "status"))
        for ard, arh in archive_pairs(content):
            name = (ard or arh).relative_to(content).as_posix()
            if ard is None or arh is None:
                archives.append({"path": name, "status": "missing_pair"})
                continue
            index = ArchiveIndex(arh.read_bytes())
            counts = Counter()
            with ard.open("rb") as archive, mmap.mmap(archive.fileno(), 0, access=mmap.ACCESS_READ) as image:
                for entry in index.entries:
                    status = entry_status(image, entry)
                    counts[status] += 1
                    for resource in sorted(index.paths.get(entry.index, [""])):
                        if resource:
                            extension_counts[PurePosixPath(resource).suffix.lower() or "(none)"] += 1
                        writer.writerow((name, entry.index, resource, entry.offset, entry.packed, entry.decoded, hex(entry.flags), status))
            totals.update(counts)
            archives.append({"path": name, "bytes": ard.stat().st_size, "ard_sha256": comparisons.get(name, {}).get("sha256"),
                             "arh_sha256": sha256(arh), "indexed_records": len(index.entries),
                             "unmapped_records": len(index.entries) - len(index.paths),
                             "record_status": dict(sorted(counts.items()))})
            print(name, len(index.entries), dict(counts), flush=True)
        for path in sorted(content.rglob("*")):
            if path.is_file() and path.suffix.lower() not in (".ard", ".arh"):
                size = path.stat().st_size
                extension_counts[path.suffix.lower() or "(none)"] += 1
                writer.writerow(("loose", "", path.relative_to(content).as_posix(), 0, size, size, "", "present"))
    manifest = {"schema": 1, "expected_program_id": TARGET_PROGRAM, "display_version": version,
                "control_nacp_sha256": sha256(content / "control.nacp"),
                "modules": modules, "verified_program_id": program, "staged_exefs_matches_nup": True,
                "source_nup": {"name": nup.name, "bytes": nup.stat().st_size, "audit": metadata},
                "archives": archives, "record_status": dict(sorted(totals.items())),
                "addon_payloads": comparisons, "addon_payload_status": dict(Counter(row["status"] for row in comparisons.values())),
                "resource_extensions": dict(sorted(extension_counts.items()))}
    (out / "GAME_CONTENT_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("content", "exefs", "nup", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--hash-archives", action="store_true", help="Hash every staged add-on payload against its NUP record")
    args = parser.parse_args()
    inventory(args.content, args.exefs, args.nup, args.out, args.hash_archives)


if __name__ == "__main__":
    main()
