#!/usr/bin/env python3
"""Extract all NVN2 shader blocks (zlib + Zstd xbc1 records & NDSR containers) from XC3 .ard archives.

Derived in concept from XC2 NS2 Recomp's ard_index.py + extract_embedded.py, extended for Xenoblade
Chronicles 3 Switch 2 Edition 3.0.0 where xbc1 version 3 payloads use Zstandard (0x28b52ffd) in
addition to xbc1 version 1 zlib (0x789c) payloads. Opens source archives strictly read-only.
"""
from __future__ import annotations

import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import struct
import sys
import threading
import time
import zlib

import zstandard as zstd

MAGIC = b"xbc1"
HEADER = 0x30
CHUNK = 64 * 1024 * 1024

CONTROL_MAGIC = b"\x34\x12\x76\x98"
CONTROL_SIZE = 0xD8
CONTROL_ID = 201
NDSR_MAGIC = b"NDSR"

STAGE = {0: "vertex", 1: "fragment", 2: "geometry", 3: "tess_control", 4: "tess_eval", 5: "compute"}
MANIFEST_COLUMNS = (
    "id\tstage\tcode_off\tcode_size\tctrl_off\tctrl_size\tprogram_start\tprogram_bytes"
    "\tconst_off\tconst_size\tcode_sha1_16\tcode_file\tctrl_file\n"
)


def scan_xbc1_records(ard_path: Path) -> list[tuple[int, int, int, int]]:
    """Scan an .ard archive read-only for valid xbc1 records (ver 1 zlib and ver 3 zstd).

    Returns list of (offset, version, unc_size, comp_size).
    """
    records: list[tuple[int, int, int, int]] = []
    size = ard_path.stat().st_size
    with ard_path.open("rb") as f:
        base = 0
        while True:
            chunk = f.read(CHUNK)
            if not chunk:
                break
            i = chunk.find(MAGIC)
            while i >= 0:
                off = base + i
                if i + HEADER + 4 <= len(chunk):
                    head = chunk[i : i + HEADER + 4]
                else:
                    pos = f.tell()
                    f.seek(off)
                    head = f.read(HEADER + 4)
                    f.seek(pos)
                if len(head) == HEADER + 4:
                    ver, unc, comp, _csum = struct.unpack_from("<IIII", head, 4)
                    pmag = head[HEADER : HEADER + 4]
                    if 0 < comp <= size - off - HEADER and 0 < unc <= 512 * 1024 * 1024:
                        if ver == 1 and pmag[0] == 0x78:
                            records.append((off, ver, unc, comp))
                        elif ver == 3 and pmag == b"\x28\xb5\x2f\xfd":
                            records.append((off, ver, unc, comp))
                i = chunk.find(MAGIC, i + 4)
            base += len(chunk)
    return records


def parse_record(data: bytes) -> list[tuple[bytes, bytes, str, str, str]]:
    """Extract all (code_bytes, ctrl_bytes, sha1_16, stage_name, manifest_row) from one decompressed record."""
    ctrls = []
    j = data.find(CONTROL_MAGIC)
    while j >= 0:
        if j + CONTROL_SIZE <= len(data) and struct.unpack_from("<I", data, j + 4)[0] == CONTROL_ID:
            ctrls.append(j)
        j = data.find(CONTROL_MAGIC, j + 4)
    if not ctrls:
        return []

    runs, cur = [], [ctrls[0]]
    for c in ctrls[1:]:
        if c == cur[-1] + CONTROL_SIZE:
            cur.append(c)
        else:
            runs.append(cur)
            cur = [c]
    runs.append(cur)

    entries: list[tuple[bytes, bytes, str, str, str]] = []

    def build_entry(code_off: int, size: int, ctrl_off: int):
        code = data[code_off : code_off + size]
        ctrl = data[ctrl_off : ctrl_off + CONTROL_SIZE]
        h = hashlib.sha1(code).hexdigest()[:16]
        st = struct.unpack_from("<H", ctrl, 0x56)[0]
        st_name = STAGE.get(st, "unknown")
        prog_end = struct.unpack_from("<I", ctrl, 0x38)[0]
        const_size = struct.unpack_from("<I", ctrl, 0x3C)[0]
        const_off = struct.unpack_from("<I", ctrl, 0x40)[0]
        row = (
            f"run_{h}\t{st_name}\t0x0\t0x{size:x}\t0x0\t0xd8\t0x{prog_end:x}\t0x{prog_end:x}"
            f"\t0x{const_off:x}\t0x{const_size:x}\t{h}\tcode_{h}.bin\tctrl_{h}.bin\n"
        )
        return (code, ctrl, h, st_name, row)

    for run in runs:
        end = run[-1] + CONTROL_SIZE
        pos = (end + 0xFFF) & ~0xFFF
        if pos >= len(data):
            continue
        for c in run:
            cs = struct.unpack_from("<I", data, c + 0x44)[0]
            if cs == 0 or pos + cs > len(data):
                break
            entries.append(build_entry(pos, cs, c))
            pos += (cs + 0xFF) & ~0xFF

    if data[:4] == NDSR_MAGIC:
        lo, hi = ctrls[0], ctrls[-1] + CONTROL_SIZE
        for k in range(0, len(data) - 16, 4):
            ctrl, _unused, code_off, field = struct.unpack_from("<IIII", data, k)
            if not (lo <= ctrl < hi) or not (0 < code_off < lo):
                continue
            size = field >> 4
            if size == 0 or code_off + size > len(data):
                continue
            entries.append(build_entry(code_off, size, ctrl))

    return entries


def extract_archive(ard_path: Path, out_dir: Path, seen: set[str], rows: list[str], stage_counts: collections.Counter, jobs: int) -> None:
    t0 = time.time()
    recs = scan_xbc1_records(ard_path)
    n_zlib = sum(1 for _, v, _, _ in recs if v == 1)
    n_zstd = sum(1 for _, v, _, _ in recs if v == 3)
    print(f"[scan] {ard_path.name}: {len(recs)} xbc1 records (zlib={n_zlib}, zstd={n_zstd}) in {time.time() - t0:.1f}s", flush=True)
    if not recs:
        return

    lock = threading.Lock()
    tls = threading.local()
    handles = []
    stat = collections.Counter()

    def process_batch(batch):
        f = getattr(tls, "f", None)
        if f is None:
            f = ard_path.open("rb")
            tls.f = f
            tls.zdc = zstd.ZstdDecompressor()
            with lock:
                handles.append(f)
        zdc = tls.zdc
        local_entries = []
        fail = 0
        for off, ver, unc, comp in batch:
            f.seek(off + HEADER)
            raw = f.read(comp)
            try:
                if ver == 1:
                    data = zlib.decompress(raw)
                else:
                    data = zdc.decompress(raw, max_output_size=unc + 65536)
            except Exception:
                fail += 1
                continue
            ents = parse_record(data)
            if ents:
                local_entries.extend(ents)

        to_write = []
        with lock:
            stat["fail"] += fail
            stat["blocks"] += len(local_entries)
            for code, ctrl, h, st_name, row in local_entries:
                if h in seen:
                    continue
                seen.add(h)
                stage_counts[st_name] += 1
                rows.append(row)
                to_write.append((code, ctrl, h))
        for code, ctrl, h in to_write:
            (out_dir / f"code_{h}.bin").write_bytes(code)
            (out_dir / f"ctrl_{h}.bin").write_bytes(ctrl)

    batch_size = 512
    batches = [recs[i : i + batch_size] for i in range(0, len(recs), batch_size)]
    t1 = time.time()
    try:
        with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            for idx, _ in enumerate(pool.map(process_batch, batches), 1):
                if idx % 40 == 0 or idx == len(batches):
                    print(
                        f"  [{ard_path.name}] {min(idx * batch_size, len(recs))}/{len(recs)} "
                        f"elapsed={time.time() - t1:.1f}s blocks={stat['blocks']} distinct_total={len(seen)} fail={stat['fail']}",
                        flush=True,
                    )
    finally:
        for h in handles:
            h.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ard", type=Path, action="append", required=True, help="One or more .ard archives (read-only)")
    ap.add_argument("--out", type=Path, required=True, help="Output directory for code_*.bin, ctrl_*.bin, manifest.tsv")
    ap.add_argument("--jobs", type=int, default=2, help="Parallel decompression threads (default: 2)")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    seen: set[str] = set()
    rows: list[str] = []
    stage_counts: collections.Counter = collections.Counter()

    # Preserve already-extracted blocks if re-running incrementally
    man_path = args.out / "manifest.tsv"
    if man_path.is_file():
        for line in man_path.read_text(encoding="utf-8").splitlines()[1:]:
            p = line.split("\t")
            if len(p) > 10 and (args.out / f"code_{p[10]}.bin").is_file():
                seen.add(p[10])
                stage_counts[p[1]] += 1
                rows.append(line + "\n")
        if seen:
            print(f"[resume] Loaded {len(seen)} existing blocks from {man_path}", flush=True)

    for ard in args.ard:
        extract_archive(ard.resolve(strict=True), args.out, seen, rows, stage_counts, args.jobs)

    man_path.write_text(MANIFEST_COLUMNS + "".join(rows), encoding="utf-8")
    print(f"[done] Total distinct NVN2 shader blocks: {len(seen)} -> {args.out}", flush=True)
    print(f"[done] By stage: {dict(stage_counts)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
