#!/usr/bin/env python3
"""Build and verify a local R4 candidate by extending a SHA-256-pinned R3 shader pack."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile

import zstandard

HEADER = struct.Struct("<8sIIQ8x")
ENTRY = struct.Struct("<16sQQII")
MAGIC = b"NXSPACK1"
SPIRV = b"\x03\x02\x23\x07"
R3_PACK_SHA256 = "1ce7b1951f030978200b471f88144e36f03999726a92fec8476af7ecea9cafde"
R3_EXE_SHA256 = "445cf789bebabe3a6862657332b35baa012987e0cf2fdfb6ffc3b3853b704f87"
HASH = re.compile(r"[a-f0-9]{16}\Z")
VALID_STATUS = {"ok", "ok-retry"}
PROFILES = ("PLAY_XC3_PERFORMANCE_R3.bat", "PLAY_XC3_PERFORMANCE_R3_DIAGNOSTICS.bat")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fnv1a(text):
    result = 0xCBF29CE484222325
    for char in text.encode("utf-8"):
        result = ((result ^ char) * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return result


def read_rows(folder):
    rows = {}
    with (folder / "results.tsv").open(encoding="utf-8", newline="") as stream:
        header = stream.readline().rstrip("\r\n")
        fields = header.split("\t")
        if not fields or fields[0] != "hash" or "status" not in fields:
            raise ValueError("unexpected results.tsv schema")
        for line in stream:
            line = line.rstrip("\r\n")
            key = line.split("\t", 1)[0]
            if not HASH.fullmatch(key) or key in rows:
                raise ValueError(f"duplicate or invalid runtime key: {key}")
            rows[key] = line
    return header, rows


def packed_index(path):
    with path.open("rb") as stream:
        magic, version, count, index = HEADER.unpack(stream.read(HEADER.size))
        size = path.stat().st_size
        if magic != MAGIC or version != 1 or count > 1_000_000 or not HEADER.size <= index <= size:
            raise ValueError("unsupported pack header")
        if index + count * ENTRY.size != size:
            raise ValueError("pack index extent is invalid")
        stream.seek(index)
        result = {}
        ranges = []
        for _ in range(count):
            raw_key, line_hash, offset, packed, decoded = ENTRY.unpack(stream.read(ENTRY.size))
            key = raw_key.decode("ascii")
            if not HASH.fullmatch(key) or key in result or not 0 < packed <= index - offset:
                raise ValueError("invalid pack entry")
            if not HEADER.size <= offset or not 0 < decoded <= 64 << 20:
                raise ValueError("pack entry exceeds bounds")
            result[key] = (line_hash, offset, packed, decoded)
            ranges.append((offset, offset + packed))
        end = HEADER.size
        for start, stop in sorted(ranges):
            if start < end:
                raise ValueError("overlapping shader pack entries")
            end = stop
    return result


def verify_pack(path, folder, rows):
    entries = packed_index(path)
    if entries.keys() != rows.keys():
        raise ValueError("manifest and pack runtime key sets differ")
    dctx = zstandard.ZstdDecompressor()
    with path.open("rb") as stream:
        for key, (line_hash, offset, packed, decoded) in entries.items():
            if line_hash != fnv1a(rows[key]):
                raise ValueError(f"metadata digest mismatch: {key}")
            stream.seek(offset)
            shader = dctx.decompress(stream.read(packed), max_output_size=decoded, allow_extra_data=False)
            if len(shader) != decoded or not shader.startswith(SPIRV) or shader != (folder / f"{key}.spv").read_bytes():
                raise ValueError(f"shader pack round-trip mismatch: {key}")
    return len(entries)


def write_pack(original, target, folder, rows, compression_level=19):
    inherited = packed_index(original)
    cctx = zstandard.ZstdCompressor(level=compression_level)
    records = []
    with original.open("rb") as source, target.open("xb") as out:
        out.write(bytes(HEADER.size))
        for key, line in sorted(rows.items()):
            line_hash = fnv1a(line)
            offset = out.tell()
            if key in inherited:
                old_hash, start, size, decoded = inherited[key]
                if line_hash != old_hash:
                    raise ValueError(f"baseline pack metadata changed: {key}")
                source.seek(start)
                frame = source.read(size)
            else:
                shader = (folder / f"{key}.spv").read_bytes()
                if not shader.startswith(SPIRV):
                    raise ValueError(f"invalid shader magic: {key}")
                decoded = len(shader)
                frame = cctx.compress(shader)
            out.write(frame)
            records.append(ENTRY.pack(key.encode("ascii"), line_hash, offset, len(frame), decoded))
        index = out.tell()
        out.writelines(records)
        out.seek(0)
        out.write(HEADER.pack(MAGIC, 1, len(records), index))


def stage(base, exe, added, validator, dest, exclude):
    if dest.exists():
        raise ValueError(f"destination already exists: {dest}")
    original_pack = base / "shaders.preload.pack"
    if sha256(original_pack) != R3_PACK_SHA256 or sha256(base / "xc3.exe") != R3_EXE_SHA256:
        raise ValueError("protected R3 identities differ")
    header, baseline_rows = read_rows(base / "shaders")
    baseline_keys = {path.stem for path in (base / "shaders").glob("*.spv")}
    if baseline_keys != packed_index(original_pack).keys():
        raise ValueError("R3 loose shader keys and pack keys differ")
    rows = {key: baseline_rows[key] for key in baseline_keys}
    added_rows, diagnostics = {}, {}
    manifest_fields = header.split("\t")
    for folder in added:
        added_header, ledger = read_rows(folder)
        if added_header != header:
            raise ValueError("incompatible translator result schema")
        for key, line in ledger.items():
            metadata = dict(zip(manifest_fields, line.split("\t")))
            diag = {"status": metadata["status"], "error": metadata.get("error", "")}
            diagnostics[key] = diag
            shader = folder / f"{key}.spv"
            if key in exclude or key in baseline_keys or metadata["status"] not in VALID_STATUS:
                continue
            if not shader.is_file() or int(metadata["spv_bytes"]) != shader.stat().st_size:
                raise ValueError(f"missing or different translation result: {key}")
            if key in added_rows:
                prior = added_rows[key][1]
                if sha256(shader) != sha256(prior):
                    raise ValueError(f"different newly translated modules for {key}")
                continue
            subprocess.run([str(validator), "--target-env", "vulkan1.3", str(shader)], check=True)
            added_rows[key] = line, shader

    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".r4-", dir=dest.parent) as temporary:
        staged = Path(temporary) / "stage"
        staged.mkdir()
        for file in sorted(base.iterdir()):
            if file.name in (*PROFILES, "SHA256SUMS.txt", "BUILD_INFO.json", "xc3.exe", "shaders", "save",
                             "shaders.preload.pack", "README.md", "CHANGELOG.md"):
                continue
            if file.is_file() and file.suffix.lower() in (".dll", ".ini", ".bin", ".tsv", ".md", ".py"):
                shutil.copyfile(file, staged / file.name)
            elif file.is_dir() and file.name in ("config", "licenses"):
                shutil.copytree(file, staged / file.name)
        shutil.copyfile(exe, staged / "xc3.exe")
        shaders = staged / "shaders"
        shaders.mkdir()
        for key in sorted(baseline_keys):
            shutil.copyfile(base / "shaders" / f"{key}.spv", shaders / f"{key}.spv")
        for key, (line, file) in sorted(added_rows.items()):
            shutil.copyfile(file, shaders / f"{key}.spv")
            rows[key] = line
        (shaders / "results.tsv").write_text(header + "\n" + "\n".join(rows[key] for key in sorted(rows)) + "\n",
                                              encoding="utf-8", newline="\n")
        pack = staged / "shaders.preload.pack"
        write_pack(original_pack, pack, shaders, rows)
        verified = verify_pack(pack, shaders, rows)
        for name in PROFILES:
            body = (base / name).read_text(encoding="ascii").replace("PERFORMANCE_R3", "PERFORMANCE_R4")
            (staged / name.replace("PERFORMANCE_R3", "PERFORMANCE_R4")).write_text(body, encoding="ascii")
        info = json.loads((base / "BUILD_INFO.json").read_text(encoding="utf-8"))
        project = Path(__file__).resolve().parents[1]
        git = ["git", "-C", str(project)]
        revision = changed = None
        if shutil.which("git"):
            head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True)
            if head.returncode == 0:
                revision = (head.stdout or b"").decode("utf-8", errors="replace").strip()
                status = subprocess.run([*git, "status", "--short", "--untracked-files=no"], capture_output=True)
                if status.returncode == 0:
                    changed = bool((status.stdout or b"").decode("utf-8", errors="replace").strip())
        info.update(edition="Performance Edition R4 candidate", status="local_validation_candidate",
                    baseline_git_commit=info.get("git_commit"), packaging_git_commit=revision,
                    packaging_tracked_changes=changed,
                    exe_sha256=sha256(staged / "xc3.exe"), shaders_validated_spirv=verified,
                    shader_preload_pack_sha256=sha256(pack), baseline_shader_count=len(baseline_keys),
                    additional_validated_shaders=sorted(added_rows), payload_abi="NXSPACK1/version 1",
                    validator_sha256=sha256(validator), new_translation_status=diagnostics,
                    excluded_new_shaders=sorted(exclude))
        (staged / "BUILD_INFO.json").write_text(json.dumps(info, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        (staged / "README.md").write_text(
            "# Project Ouroboros — R4 local validation candidate\n\n"
            "Run PLAY_XC3_PERFORMANCE_R4.bat with your verified local XC3 Switch 2 Edition 3.0.0 dump. "
            "Edit config/inputs.cmd if the paths have moved. The executable expects the update ExeFS and "
            "the staged add-on content directory. The validation build uses its own save and log directory.\n\n"
            "PLAY_XC3_PERFORMANCE_R4_DIAGNOSTICS.bat enables hitch logging. Its optional quality selectors "
            "are taau, dlss, dlss-quality, fsr3 and bilinear. Reports and scope are in CURRENT_HANDOFF.md in "
            "the project checkout. BUILD_INFO.json records package identities, and SHA256SUMS.txt lists the "
            "original package files.\n\n"
            "The play profile targets 1920x1080 output with guest dynamic resolution and built-in TAAU. "
            "Frame generation is off. Use this package for local validation. Compatibility and performance "
            "acceptance remain open.\n",
            encoding="utf-8")
        files = sorted(p for p in staged.rglob("*") if p.is_file())
        (staged / "SHA256SUMS.txt").write_text(
            "".join(f"{sha256(p)}  {p.relative_to(staged).as_posix()}\n" for p in files), encoding="utf-8")
        staged.rename(dest)
    print(json.dumps(info, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "exe", "validator", "dest"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--add", type=Path, action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    args = parser.parse_args()
    stage(args.base, args.exe, args.add, args.validator, args.dest, set(args.exclude))


if __name__ == "__main__":
    main()
