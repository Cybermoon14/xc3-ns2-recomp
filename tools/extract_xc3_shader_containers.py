#!/usr/bin/env python3
"""Extract NVN2 shaders offline from indexed XC3 archives and NSO segments."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from dataclasses import dataclass
import hashlib
import json
import mmap
from pathlib import Path
import re
import shutil
import struct
import sys
import zlib

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import lz4.block
import zstandard

from audit_xc3_corpus import ArchiveIndex, archive_pairs, entry_status, sha256
from extract_xc3_shaders import MANIFEST_COLUMNS, STAGE

CONTROL_TAG = b"\x34\x12\x76\x98\xc9\x00\x00\x00"
SELECTOR_TAG = b"SLCT\x03\x10\x00\x00"
MAX_PAYLOAD = 128 << 20
MAX_NESTING = 4
MAX_NV_CODE = 64 << 20
BOOT_TARGETS = {"5f722ce1044057c7", "be38679c314933f6"}
MISS = re.compile(rb"no translated shader for block ([a-f0-9]{16})")
SOURCES = ("source", "resource", "record_offset", "nested_offsets", "container", "container_offset",
           "code_offset", "control_offset", "stage", "code_bytes", "control_bytes", "sha256", "runtime_hash")


@dataclass(frozen=True)
class Block:
    code_at: int
    control_at: int
    code: bytes
    control: bytes
    stage: str
    method: str
    container: int

    @property
    def key(self):
        return hashlib.sha1(self.code).hexdigest()[:16]


def marks(data, magic, start=0, end=None):
    end = len(data) if end is None else end
    at = data.find(magic, start, end)
    while at >= 0:
        yield at
        at = data.find(magic, at + len(magic), end)


def windows(data, c, clen, k, klen, header_end):
    end = len(data)
    return (header_end <= c < c + clen <= end and header_end <= k < k + klen <= end
            and (c + clen <= k or k + klen <= c))



def legacy_control(data, c, end):
    if c + 0x710 > end or data[c:c + 4] != CONTROL_TAG[:4] or data.startswith(CONTROL_TAG, c):
        return None
    length, = struct.unpack_from("<I", data, c + 0x20)
    program, const_size, const_off, size, start = struct.unpack_from("<5I", data, c + 0x6F8)
    if (not 0x760 <= length <= 0x880 or c + length > end or not 0 < program <= size <= MAX_NV_CODE
            or start > size or (const_size and const_off + const_size > size)):
        return None
    return length, size


def legacy_stage(data, code_at, code_size):
    magic = data[code_at:code_at + 4]
    if magic == b"\x79\x56\x34\x12":
        return "compute"
    if magic == b"\x78\x56\x34\x12" and code_size >= 0x34:
        sph, = struct.unpack_from("<I", data, code_at + 0x30)
        return {1: "vertex", 2: "tess_control", 3: "tess_eval", 4: "geometry", 5: "fragment"}.get(sph >> 10 & 15)
    return None


def read_legacy_walk(data, c, clen, k, klen, method, container):
    cend, kend = c + clen, k + klen
    results = []
    while c < cend:
        dimensions = legacy_control(data, c, cend)
        if not dimensions:
            return None
        length, size = dimensions
        if k + size > kend:
            return None
        stage = legacy_stage(data, k, size)
        if not stage:
            return None
        results.append(Block(k, c, data[k:k + size], data[c:c + length], stage, "legacy/" + method, container))
        c += (length + 7) & ~7
        next_code = data[k + size:k + size + 4]
        k += size if next_code in (b"\x78\x56\x34\x12", b"\x79\x56\x34\x12") else (size + 0xFF) & ~0xFF
    return results if k <= kend else None


def read_walk(data, c, clen, k, klen, method, container):
    """Walk a selector's independently bounded legacy NVN or NVN2 regions."""
    if not data.startswith(CONTROL_TAG, c):
        return read_legacy_walk(data, c, clen, k, klen, method, container)
    cend, kend = c + clen, k + klen
    results = []
    while c < cend:
        if c + 0x58 > cend or not data.startswith(CONTROL_TAG, c, cend):
            return None
        csize, _, program_end, const_size, const_off, size = struct.unpack_from("<6I", data, c + 0x30)
        stage, = struct.unpack_from("<H", data, c + 0x56)
        if (csize not in (0xD0, 0xD8, 0x108) or c + csize > cend or stage not in STAGE
                or not 0 < program_end <= size <= MAX_NV_CODE or k + size > kend
                or (const_size and (const_off > size or const_size > size - const_off))):
            return None
        # The extended selector control has a 0x30-byte trailer outside the
        # translator's 0xd8-byte control. Advance through it without emitting it.
        results.append(Block(k, c, data[k:k + size], data[c:c + min(csize, 0xD8)], STAGE[stage], method, container))
        c += csize
        k += (size + 0xFF) & ~0xFF
    if k != kend:
        return None
    return results


def hcps(data, at):
    if at + 0x38 > len(data):
        return None
    version, _, _, _, _, sel, selsize, code, code_size, ctrl, ctrl_size = struct.unpack_from("<11I", data, at + 4)
    if (version != 0x3F2 or not 0x38 <= sel < sel + selsize <= min(code, ctrl)
            or not windows(data, at + ctrl, ctrl_size, at + code, code_size, at + 0x38)):
        return None
    claimed = []
    for sl in marks(data, SELECTOR_TAG, at + sel, at + sel + selsize):
        if sl + 0x38 > at + sel + selsize:
            continue
        c, n, k, m = struct.unpack_from("<4I", data, sl + 0x28)
        if not (n and m and c + n <= ctrl_size and k + m <= code_size):
            continue
        found = read_walk(data, at + ctrl + c, n, at + code + k, m, "HCPS/SLCT", at)
        if found:
            claimed.append((sl, found))
    return claimed or None


def standalone_selector(data, at):
    if at + 0x38 > len(data):
        return None
    c, n, k, m = struct.unpack_from("<4I", data, at + 0x28)
    if not windows(data, at + c, n, at + k, m, at + 0x38):
        return None
    return read_walk(data, at + c, n, at + k, m, "SLCT", at)


def explicit_block(data, c, k, limit, method, container, expected_size=None):
    if not (0 <= c <= limit - 0x58 and 0 <= k < limit) or not data.startswith(CONTROL_TAG, c, limit):
        return None
    csize, _, program_end, const_size, const_off, size = struct.unpack_from("<6I", data, c + 0x30)
    stage, = struct.unpack_from("<H", data, c + 0x56)
    if (csize not in (0, 0xD0, 0xD8) or stage not in STAGE
            or not 0 < program_end <= size <= MAX_NV_CODE or k + size > limit
            or (expected_size is not None and size != expected_size)
            or (const_size and const_off + const_size > size)):
        return None
    control_size = csize or 0xD8  # NDSR's 0xe0-byte slots store zero in the HCPS length field.
    if c + control_size > limit or not (k + size <= c or c + control_size <= k):
        return None
    return Block(k, c, data[k:k + size], data[c:c + control_size], STAGE[stage], method, container)


def ndsr(data, at):
    if at + 0x30 > len(data):
        return
    table_end, marker = struct.unpack_from("<2I", data, at + 4)
    if marker != 0x90FEFF or not 0x30 <= table_end <= min(0x100000, len(data) - at) or table_end % 16:
        return
    for row in range(at + 0x30, at + table_end, 16):
        co, _, ko, size_flags = struct.unpack_from("<4I", data, row)
        if not table_end <= ko < co or ko % 0x100:
            continue
        block = explicit_block(data, at + co, at + ko, len(data), "NDSR", at, size_flags >> 4)
        if block:
            yield block


def glslc(data, at):
    if at + 0xA8 > len(data):
        return
    size, _, count = struct.unpack_from("<3I", data, at + 0x5C)
    if not 0 < count <= 16 or not 0xA8 + 0x98 * count <= size <= len(data) - at:
        return
    for head in range(at + 0xA8, at + 0xA8 + 0x98 * count, 0x98):
        section_size, base, section_type = struct.unpack_from("<3I", data, head)
        co, ko, code_size, control_size = struct.unpack_from("<4I", data, head + 0x30)
        if (section_type or not 0xA8 + 0x98 * count <= base <= size - section_size
                or co + control_size > section_size or ko + code_size > section_size
                or control_size < 0x58):
            continue
        block = explicit_block(data, at + base + co, at + base + ko, at + base + section_size,
                               "GLSLC/NVN2", at, code_size)
        if block and len(block.control) <= control_size:
            yield block



def glslc_legacy(data, at):
    if at + 0x90 > len(data):
        return
    size, _, count = struct.unpack_from("<3I", data, at + 0x44)
    if not 0 < count <= 16 or not 0x90 * (count + 1) <= size <= len(data) - at:
        return
    for head in range(at + 0x90, at + 0x90 * (count + 1), 0x90):
        section_size, base, section_type = struct.unpack_from("<3I", data, head)
        co, ko, code_size = struct.unpack_from("<3I", data, head + 0x30)
        if section_type or not 0x90 * (count + 1) <= base <= size - section_size or ko + code_size > section_size:
            continue
        control_at, code_at, section_end = at + base + co, at + base + ko, at + base + section_size
        dims = legacy_control(data, control_at, section_end)
        if dims and dims[1] == code_size:
            stage = legacy_stage(data, code_at, code_size)
            if stage:
                yield Block(code_at, control_at, data[code_at:code_at + code_size],
                            data[control_at:control_at + dims[0]], stage, "legacy/GLSLC", at)


def bnsh(data, at):
    if at + 0x30 > len(data) or data[at + 0xC:at + 0xE] != b"\xff\xfe":
        return
    first, = struct.unpack_from("<H", data, at + 0x16)
    size, = struct.unpack_from("<I", data, at + 0x1C)
    if not 0x20 <= first <= size - 0x28 <= len(data) - at - 0x28:
        return
    base, end = at + first, at + size
    if not data.startswith(b"grsc", base, end):
        return
    count, ptr = struct.unpack_from("<IQ", data, base + 0x1C)
    if ptr < 0x20 or ptr + 0x40 * count > size:
        return
    for variation in range(at + ptr, at + ptr + 0x40 * count, 0x40):
        program, = struct.unpack_from("<Q", data, variation + 0x10)
        if not 0x20 <= program <= size - 0x38:
            continue
        for pointer in struct.unpack_from("<6Q", data, at + program + 8):
            if not 0x20 <= pointer <= size - 0x20:
                continue
            co, ko, code_size, control_size = struct.unpack_from("<QQII", data, at + pointer + 8)
            if co + control_size > size or ko + code_size > size or control_size < 0x58:
                continue
            block = explicit_block(data, at + co, at + ko, end, "BNSH/NVN2", at, code_size)
            if block and len(block.control) <= control_size:
                yield block


def decompress(packed, codec, expected):
    if not 0 < expected <= MAX_PAYLOAD:
        raise ValueError("decoded size exceeds limit or is zero")
    if codec == 1:
        stream = zlib.decompressobj()
        data = stream.decompress(packed, expected + 1)
        if not stream.eof or stream.unused_data:
            raise ValueError("zlib frame does not fill its declared extent")
    elif codec == 3:
        size = zstandard.frame_content_size(packed)
        if size not in (expected, zstandard.CONTENTSIZE_UNKNOWN):
            raise ValueError("Zstandard frame size disagrees with header")
        data = zstandard.ZstdDecompressor().decompress(packed, max_output_size=expected, allow_extra_data=False)
    else:
        raise ValueError(f"unsupported compression {codec}")
    if len(data) != expected:
        raise ValueError("decoded size disagrees with header")
    return data



def inline_targets(data, visible, expected):
    """Recover independently identified NVN2 graphics blocks in inline effect records.

    The local XC3 Linux reference documents three observed control-to-code offsets.
    Require the logged length and the runtime's code digest as well as a matching
    NVN2 stage header. When multiple offsets qualify, retain the exact provenance.
    """
    shader_types = {"vertex": 1, "tess_control": 2, "tess_eval": 3, "geometry": 4, "fragment": 5}
    for control_at in visible(CONTROL_TAG):
        if control_at + 0xD8 > len(data):
            continue
        code_size, = struct.unpack_from("<I", data, control_at + 0x44)
        if code_size not in expected:
            continue
        for relative in (0xE0, 0xF8, 0x170):
            code_at = control_at + relative
            if code_at + code_size > len(data):
                continue
            sph, = struct.unpack_from("<I", data, code_at)
            if (sph >> 5) & 31 != 4 or sph & 31 not in (1, 2):
                continue
            block = explicit_block(data, control_at, code_at, len(data), "inline/NVN2", control_at, code_size)
            if (block and shader_types.get(block.stage) == (sph >> 10) & 15
                    and sph & 31 == (2 if block.stage == "fragment" else 1) and block.key in expected[code_size]):
                yield block


def reference_layouts(data, controls, opaque, fingerprints):
    """Recover aligned control runs and inline NVN2 records using original bytes.

    A complete local code/control fingerprint is required to disambiguate layouts.
    The control run includes every valid header, even when only one key is required.
    """
    positions = [at for at in controls if at + 0xD8 <= len(data)]
    matches = {}

    def check(c, k, method):
        item = matches.get(c)
        if item is None:
            return None
        control, identities, size = item
        if not c + 0xD8 <= k <= len(data) - size:
            return None
        if any(k < end and k + size > start for start, end in opaque):
            return None
        code = data[k:k + size]
        digest = hashlib.sha256(code).hexdigest()
        for identity in identities:
            if digest == identity.code_sha256:
                return Block(k, c, code, control, identity.stage, method, c)
        return None

    for c in positions:
        control = data[c:c + 0xD8]
        options = fingerprints.get(hashlib.sha256(control).hexdigest(), ())
        if not options or any(c < end and c + 0xD8 > start for start, end in opaque):
            continue
        stage, = struct.unpack_from("<H", control, 0x56)
        span, _, program_end, constants, constant_at, size = struct.unpack_from("<6I", control, 0x30)
        if not 0 < program_end <= size <= MAX_NV_CODE or constants and constant_at + constants > size:
            continue
        identities = [identity for identity in options if STAGE.get(stage) == identity.stage]
        if identities:
            matches[c] = (control, identities, size)
            if 0xD8 <= span <= 0x200:
                inline = check(c, c + span, "NVN2/reference-inline")
                if inline:
                    yield inline

    i = 0
    while i < len(positions):
        first = i
        i += 1
        while i < len(positions) and positions[i - 1] + 0xD8 == positions[i]:
            i += 1
        code_at = (positions[i - 1] + 0xD8 + 0xFFF) & ~0xFFF
        for c in positions[first:i]:
            size, = struct.unpack_from("<I", data, c + 0x44)
            if not 0 < size <= MAX_NV_CODE or code_at + size > len(data):
                break
            block = check(c, code_at, "NVN2/reference-control-run")
            if block:
                yield block
            code_at += (size + 0xFF) & ~0xFF


def nested_frames(data, lo=0, hi=None):
    """Enumerate bounded encoded frame extents in a bytes object or file mapping."""
    hi = len(data) if hi is None else hi
    signatures = ((b"xbc1", 0x30), (b"cmp\0zlib", 0x10))
    positions = sorted((at, head) for sig, head in signatures for at in marks(data, sig, lo, hi))
    previous_end = lo
    for at, head in positions:
        if at < previous_end or at + head + 2 > hi:
            continue
        if head == 0x30:
            codec, decoded, packed = struct.unpack_from("<3I", data, at + 4)
        else:
            packed, decoded = struct.unpack_from("<2I", data, at + 8)
            codec = 1
        start = at + head
        prefix = data[start:min(hi, start + 4)]
        if (not (0 < packed <= hi - start and codec in (1, 3))
                or (codec == 1 and (prefix[0] & 15 != 8 or int.from_bytes(prefix[:2], "big") % 31))
                or (codec == 3 and prefix != b"\x28\xb5\x2f\xfd")):
            continue
        previous_end = start + packed
        yield at, start, previous_end, codec, decoded


def payload_views(data, counts, chain=()):
    """Inspect each decoded extent once, excluding opaque encoded frames from parent searches."""
    opaque = []
    for at, start, end, codec, decoded in nested_frames(data):
        opaque.append((at, end))
        if len(chain) == MAX_NESTING:
            counts["nesting_limit"] += 1
            continue
        try:
            inner = decompress(data[start:end], codec, decoded)
        except (ValueError, zlib.error, zstandard.ZstdError):
            counts["nested_decode_error"] += 1
            continue
        counts["nested_decoded"] += 1
        yield from payload_views(inner, counts, (*chain, at))
    yield chain, data, tuple(opaque)


def inspect_payload(data, counts, chain=(), scan_selectors=True, expected=None, reference_controls=None):
    for chain, decoded, opaque in payload_views(data, counts, chain):
        yield from inspect_view(decoded, counts, chain, opaque, scan_selectors, expected, reference_controls)


def bl_shader_archive(data, visible):
    """Read inline NVN2 records inside decoded effect shader archives."""
    if (not data.startswith(b"ARC\0") or data[0x10:0x20] != b"BlShaderArchive\0"
            or data[0x40:0x44] != b"SHG\0"):
        return
    for c in visible(CONTROL_TAG):
        if c < 0x108 or c + 0xD8 > len(data) or c % 16:
            continue
        extent, _, program_end, const_size, const_at, size = struct.unpack_from("<6I", data, c + 0x30)
        stage, = struct.unpack_from("<H", data, c + 0x56)
        name = STAGE.get(stage)
        k = c + extent
        end = k + size
        if (extent not in (0xE0, 0xF8) or name not in ("vertex", "fragment", "geometry")
                or not 0x50 <= program_end <= size <= MAX_NV_CODE or size % 0x100
                or (const_size and const_at + const_size > size)
                or not data.startswith(b"\x19\x29\x29\x19", end)):
            continue
        sph, = struct.unpack_from("<I", data, k)
        if sph & 31 != (2 if name == "fragment" else 1):
            continue
        yield Block(k, c, data[k:end], data[c:c + 0xD8], name, "ARC/BlShaderArchive", 0)


def inspect_view(data, counts, chain, opaque, scan_selectors, expected, reference_controls=None):
    def visible(signature):
        start = 0
        for lo, hi in opaque:
            yield from marks(data, signature, start, lo)
            start = hi
        yield from marks(data, signature, start)

    for signature, parser in ((b"NDSR", ndsr), (b"\x91\x68\x86\x19", glslc),
                              (b"\x91\x68\x86\x19", glslc_legacy), (b"BNSH\0\0\0\0", bnsh)):
        for pos in visible(signature):
            records = list(parser(data, pos))
            if records:
                counts[parser.__name__] += 1
                for item in records:
                    yield chain, item
    if scan_selectors:
        yield from inspect_selectors(data, counts, chain, visible)
    for item in bl_shader_archive(data, visible):
        counts["bl_shader_archive_blocks"] += 1
        yield chain, item
    if reference_controls:
        for item in reference_layouts(data, visible(CONTROL_TAG), opaque, reference_controls):
            counts[item.method] += 1
            yield chain, item
    if expected:
        for item in inline_targets(data, visible, expected):
            counts["inline_runtime_matches"] += 1
            yield chain, item


def inspect_selectors(data, counts, chain, visible):
    consumed = set()
    for at in visible(b"HCPS"):
        claimed = hcps(data, at)
        if claimed is None:
            counts["hcps_marker_unparsed"] += 1
            continue
        counts["hcps"] += 1
        for selector, records in claimed:
            consumed.add(selector)
            counts["hcps_selectors"] += 1
            for item in records:
                yield chain, item
    for pos in visible(SELECTOR_TAG):
        if pos in consumed:
            continue
        records = standalone_selector(data, pos)
        if not records:
            counts["slct_marker_unparsed"] += 1
            continue
        counts["standalone_slct"] += 1
        for item in records:
            yield chain, item


def nso_segments(path):
    with path.open("rb") as stream:
        header = stream.read(0x100)
        if not header.startswith(b"NSO0") or len(header) != 0x100:
            return
        flags, = struct.unpack_from("<I", header, 0xC)
        for index in range(3):
            offset, virtual, size = struct.unpack_from("<3I", header, 0x10 + index * 0x10)
            packed, = struct.unpack_from("<I", header, 0x60 + index * 4)
            compressed = bool(flags & (1 << index))
            stored = packed if compressed else size
            if size > MAX_PAYLOAD or offset + stored > path.stat().st_size:
                raise ValueError(f"{path.name}: NSO segment outside size limits")
            if not size:
                continue
            stream.seek(offset)
            data = stream.read(stored)
            if compressed:
                data = lz4.block.decompress(data, uncompressed_size=size)
            if len(data) != size:
                raise ValueError(f"{path.name}: malformed NSO segment")
            if flags & (8 << index) and hashlib.sha256(data).digest() != header[0xA0 + index * 0x20:0xC0 + index * 0x20]:
                raise ValueError(f"{path.name}: NSO segment SHA-256 differs")
            yield index, offset, virtual, data


def save_pair(out, block, key):
    code_file, ctrl_file = out / f"code_{key}.bin", out / f"ctrl_{key}.bin"
    # The runtime capture and harness use a 0xd8-byte window. The selector's 0xd0 form
    # ends before that window, with all translator fields in the declared control.
    legacy = block.method.startswith("legacy/")
    control = block.control if legacy else block.control.ljust(0xD8, b"\0")
    for file, data in ((code_file, block.code), (ctrl_file, control)):
        if file.is_file() and file.read_bytes() == data:
            continue
        tmp = file.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(file)
    if legacy:
        program_end, constants, const_at, _, program_start = struct.unpack_from("<5I", control, 0x6F8)
    else:
        program_end, constants, const_at = struct.unpack_from("<3I", control, 0x38)
        program_start = program_end
    return (f"run_{key}\t{block.stage}\t0x0\t{len(block.code):#x}\t0x0\t{len(control):#x}\t{program_start:#x}\t"
            f"{program_end:#x}\t{const_at:#x}\t{constants:#x}\t{key}\t{code_file.name}\t{ctrl_file.name}\n")


def indexed_payloads(ard, arh, counts, effects_only=False):
    index = ArchiveIndex(arh.read_bytes())
    counts["indexed_records"] = len(index.entries)
    with ard.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as image:
        for entry in sorted(index.entries, key=lambda row: row.offset):
            paths = index.paths.get(entry.index, [])
            if effects_only and not any(name.lower().endswith((".wipac", ".wiefxa", ".arc", ".pac", ".pck")) for name in paths):
                continue
            status = entry_status(image, entry)
            counts[status] += 1
            if status not in ("raw", "zlib", "zstd"):
                continue
            if entry.size > MAX_PAYLOAD + 0x30:
                counts["record_size_limit"] += 1
                continue
            if status == "raw":
                data = image[entry.offset:entry.offset + entry.size]
            else:
                start = entry.offset + 0x30
                packed = image[start:start + entry.packed]
                decoded_size, = struct.unpack_from("<I", image, entry.offset + 8)
                try:
                    data = decompress(packed, 1 if status == "zlib" else 3, decoded_size)
                except (ValueError, zlib.error, zstandard.ZstdError):
                    counts["record_decode_error"] += 1
                    continue
            counts["examined_records"] += 1
            resources = "|".join(sorted(paths))
            yield resources, entry.offset, data


def scan_archive(ard, arh, counts, scan_selectors=True, expected=None, effects_only=False, reference_controls=None):
    for resources, offset, data in indexed_payloads(ard, arh, counts, effects_only):
        for chain, block in inspect_payload(data, counts, scan_selectors=scan_selectors, expected=expected,
                                              reference_controls=reference_controls):
            yield resources, offset, chain, block


def scan_large_archive(ard, arh, counts, scan_selectors=True, expected=None, reference_controls=None):
    """Read only bounded child frames inside ARH records too large to load at once."""
    index = ArchiveIndex(arh.read_bytes())
    with ard.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as image:
        for entry in sorted(index.entries, key=lambda row: row.offset):
            if entry.size <= MAX_PAYLOAD + 0x30:
                continue
            counts["large_records"] += 1
            if entry_status(image, entry) not in ("raw", "zlib", "zstd"):
                counts["large_record_unreadable"] += 1
                continue
            resource = "|".join(sorted(index.paths.get(entry.index, ())))
            for at, start, end, codec, decoded in nested_frames(image, entry.offset, entry.offset + entry.size):
                if decoded > MAX_PAYLOAD or end - start > MAX_PAYLOAD:
                    counts["large_nested_size_limit"] += 1
                    continue
                try:
                    inner = decompress(image[start:end], codec, decoded)
                except (ValueError, zlib.error, zstandard.ZstdError):
                    counts["large_nested_decode_error"] += 1
                    continue
                counts["large_nested_decoded"] += 1
                for chain, block in inspect_payload(inner, counts, (at - entry.offset,), scan_selectors, expected,
                                                      reference_controls):
                    yield resource, entry.offset, chain, block


def scan_exefs(exefs, counts, reference_controls=None):
    for module in sorted(exefs.iterdir()):
        if not module.is_file():
            continue
        for index, offset, virtual, data in nso_segments(module):
            counts["nso_segments"] += 1
            for chain, block in inspect_payload(data, counts, reference_controls=reference_controls):
                yield f"{module.name}:segment{index}:va={virtual:#x}", offset, chain, block



def input_fingerprint(content, exefs, baseline_keys, history, flags):
    archives = []
    for ard, arh in archive_pairs(content):
        files = []
        for path in (ard, arh):
            if path:
                info = path.stat()
                files.append([path.relative_to(content).as_posix(), info.st_size, info.st_mtime_ns,
                              sha256(path) if path.suffix == ".arh" else None])
        archives.append(files)
    data = {"archives": archives, "exefs": {file.name: sha256(file) for file in sorted(exefs.iterdir()) if file.is_file()},
            "baseline": sorted(baseline_keys), "boot_log": hashlib.sha256(history).hexdigest(), "options": flags,
            "extractor": sha256(Path(__file__)), "archive_index": sha256(Path(__file__).with_name("audit_xc3_corpus.py"))}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def digest_prefix(path, size):
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while size:
            block = file.read(min(size, 1 << 20))
            if not block:
                raise ValueError("checkpoint occurrence file is truncated")
            digest.update(block)
            size -= len(block)
    return digest.hexdigest()


def load_checkpoint(out, partial, fingerprint):
    path = out / "extraction_checkpoint.json"
    if not path.is_file():
        return None
    state = json.loads(path.read_text(encoding="utf-8"))
    if state["input_fingerprint"] != fingerprint:
        raise ValueError("checkpoint inputs changed; use a new output path")
    if not partial.is_file() or digest_prefix(partial, state["bytes"]) != state["sha256"]:
        raise ValueError("checkpoint occurrence prefix does not match its SHA-256")
    control_identities = {(key, digest) for key, digest in state["variants"]}
    for key in state["emitted"]:
        code = out / f"code_{key}.bin"
        control = (out / f"ctrl_{key}.bin").read_bytes()
        checks = (control, control[:0xD0]) if len(control) == 0xD8 else (control,)
        if sha256(code) != state["found"][key][0] or not any(
            (key, hashlib.sha256(data).hexdigest()) in control_identities for data in checks
        ):
            raise ValueError(f"checkpoint shader pair failed integrity check: {key}")
    return state


def scan(content, exefs, out, baseline, boot_log, only_nso=False, scan_selectors=True, effects_only=False, resume=False,
         runtime_targets_only=False, large_records_only=False, allow_empty_baseline=False,
         reference=None, reference_digest=None, check=lambda: None):
    out.mkdir(parents=True, exist_ok=True)
    known = {p.stem for p in baseline.glob("*.spv")} if baseline else set()
    if not known and not allow_empty_baseline:
        raise ValueError("the baseline cache contains no .spv files")
    history = boot_log.read_bytes() if boot_log else b""
    reference_controls = {}
    for identity in (reference or {}).values():
        reference_controls.setdefault(identity.control_sha256, []).append(identity)
    misses = {s.decode() for s in MISS.findall(history)} - known
    expected = {}
    for key, size in re.findall(rb"shader ([a-f0-9]{16}) \(code (0x[a-f0-9]+) bytes\): no usable", history):
        if key.decode() in misses:
            expected.setdefault(int(size, 16), set()).add(key.decode())
    partial = out / "shader_occurrences.tsv.partial"
    fingerprint = input_fingerprint(content, exefs, known, history, [only_nso, scan_selectors, effects_only, runtime_targets_only, large_records_only, 4, reference_digest])
    state = load_checkpoint(out, partial, fingerprint) if resume else None
    found = {key: tuple(value) for key, value in state["found"].items()} if state else {}
    variants = {tuple(item) for item in state["variants"]} if state else set()
    emitted = state["emitted"] if state else {}
    target_sources = state["targets"] if state else {}
    summary = {"baseline_cache_entries": len(known), "runtime_missing_before": sorted(misses),
               "sources": state["sources"] if state else {},
               "archive_coverage": "not_scanned" if only_nso else "effects_only" if effects_only else "indexed_records"}

    if large_records_only:
        summary["archive_coverage"] = "large_record_nested_frames"

    with partial.open("r+" if state else "w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        if state:
            stream.seek(state["bytes"])
            stream.truncate()
        else:
            writer.writerow(SOURCES)

        def seal(source, counts):
            summary["sources"][source] = dict(counts)
            if not resume:
                return
            stream.flush()
            length = stream.tell()
            checkpoint = {"input_fingerprint": fingerprint, "bytes": length, "sha256": digest_prefix(partial, length),
                          "found": found, "variants": sorted(variants), "emitted": emitted, "targets": target_sources,
                          "sources": summary["sources"]}
            pending = out / "extraction_checkpoint.json.tmp"
            pending.write_text(json.dumps(checkpoint, separators=(",", ":")), encoding="utf-8")
            pending.replace(out / "extraction_checkpoint.json")

        def record(source, resource, offset, chain, block):
            key = block.key
            identity = hashlib.sha256(block.code).hexdigest()
            if key in found and found[key] != (identity, block.stage):
                raise ValueError(f"Runtime hash collision or stage conflict: {key}")
            found[key] = identity, block.stage
            variants.add((key, hashlib.sha256(block.control).hexdigest()))
            row = [source, resource, hex(offset), "/".join(map(hex, chain)), block.method, hex(block.container),
                   hex(block.code_at), hex(block.control_at), block.stage, len(block.code), len(block.control), identity, key]
            writer.writerow(row)
            if key in misses:
                target_sources.setdefault(key, row)
            should_emit = key in misses or (not runtime_targets_only and not block.method.startswith("legacy/"))
            if reference and key in reference:
                target = reference[key]
                control = block.control.ljust(0xD8, b"\0")
                should_emit = (identity == target.code_sha256 and block.stage == target.stage
                               and hashlib.sha256(control).hexdigest() == target.control_sha256)
            if key not in known and key not in emitted and should_emit:
                emitted[key] = save_pair(out, block, key)

        if not large_records_only and "ExeFS" not in summary["sources"]:
            counts = Counter()
            for resource, offset, chain, block in scan_exefs(exefs, counts, reference_controls):
                record("ExeFS", resource, offset, chain, block)
            seal("ExeFS", counts)
            print("ExeFS", dict(counts), flush=True)
        if not only_nso:
            for ard, arh in archive_pairs(content):
                check()
                if ard is None or arh is None:
                    summary["sources"][(ard or arh).relative_to(content).as_posix()] = {"missing_pair": True}
                    continue
                source = ard.relative_to(content).as_posix()
                if source in summary["sources"]:
                    print(f"Resuming after {source}", flush=True)
                    continue
                counts = Counter()
                print(f"Scanning {source}", flush=True)
                if not large_records_only:
                    for resource, offset, chain, block in scan_archive(ard, arh, counts, scan_selectors, expected, effects_only, reference_controls):
                        record(source, resource, offset, chain, block)
                if not effects_only:
                    for resource, offset, chain, block in scan_large_archive(ard, arh, counts, scan_selectors, expected, reference_controls):
                        record(source, resource, offset, chain, block)
                seal(source, counts)
                check()
                print(source, dict(counts), f"{len(target_sources)}/{len(misses)} runtime hashes located", flush=True)
    complete = out / "shader_occurrences.tsv.tmp"
    shutil.copyfile(partial, complete)
    complete.replace(out / "shader_occurrences.tsv")
    with (out / "MISSING_RUNTIME_HASHES.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(("status", *SOURCES))
        for key in sorted(misses):
            row = target_sources.get(key)
            writer.writerow(["extracted", *row] if row else ["unlocated", *[""] * (len(SOURCES) - 1), key])
    (out / "manifest.tsv.tmp").write_text(MANIFEST_COLUMNS + "".join(emitted[key] for key in sorted(emitted)), encoding="utf-8")
    (out / "manifest.tsv.tmp").replace(out / "manifest.tsv")
    summary.update(unique_code=len(found), unique_code_control_identities=len(variants),
                   code_already_in_cache=len(found.keys() & known), candidates_extracted=len(emitted),
                   runtime_hashes_located=sorted(target_sources), runtime_hashes_unlocated=sorted(misses - found.keys()),
                   stage_counts=dict(Counter(stage for _, stage in found.values())))
    (out / "shader_inventory.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"{len(found)} unique runtime keys, {len(emitted)} new codes, {len(target_sources)}/{len(misses)} missing keys located", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("content", "exefs", "out", "baseline", "boot-log"):
        parser.add_argument("--" + name, type=Path, required=True)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--only-nso", action="store_true")
    scope.add_argument("--large-records-only", action="store_true",
                       help="Scan only the bounded child frames of oversized indexed archive records")
    scope.add_argument("--effects-only", action="store_true", help="Scan indexed effect resources as a focused first pass")
    parser.add_argument("--skip-selectors", action="store_true", help="Focused supplemental archive pass")
    parser.add_argument("--runtime-targets-only", action="store_true",
                        help="Inventory all detected blocks and emit only previously observed misses")
    parser.add_argument("--resume", action="store_true", help="Verify and reuse completed source checkpoints")
    args = parser.parse_args()
    scan(args.content, args.exefs, args.out, args.baseline, args.boot_log, args.only_nso,
         not args.skip_selectors, args.effects_only, args.resume, args.runtime_targets_only, args.large_records_only)


if __name__ == "__main__":
    main()
