"""Author an unsigned launcher replacement manifest and a compact incremental ZIP."""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import stat
import zipfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qol_update as U

# Deterministic UTC ZIP timestamp policy (Issue #11 / BUG-008):
# ZIP DOS timestamps carry no timezone offset, so local build-machine wall clocks can extract
# in the future on users' PCs and cause CMake/Ninja infinite manifest regeneration loops.
# Default to a fixed safe historical timestamp (2025-01-01 00:00:00) unless SOURCE_DATE_EPOCH
# is explicitly provided and safely in the past.
DEFAULT_ZIP_DATE_TIME = (2025, 1, 1, 0, 0, 0)


def deterministic_zip_time() -> tuple[int, int, int, int, int, int]:
    raw = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if not raw:
        return DEFAULT_ZIP_DATE_TIME
    try:
        epoch = int(raw)
    except ValueError:
        return DEFAULT_ZIP_DATE_TIME
    now_safe = int(datetime.datetime.now(datetime.timezone.utc).timestamp()) - 86400
    epoch = max(315532800, min(epoch, now_safe, 4102444799))
    dt = datetime.datetime.fromtimestamp(epoch, tz=datetime.timezone.utc)
    # ZIP DOS timestamps have 2-second granularity.
    return (dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second & ~1)


def write_deterministic_zip_entry(bundle: zipfile.ZipFile, arcname: str, data: bytes,
                                  date_time: tuple[int, int, int, int, int, int],
                                  st_mode: int | None = None) -> None:
    info = zipfile.ZipInfo(filename=arcname, date_time=date_time)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.create_system = 3
    if st_mode is not None:
        info.external_attr = (stat.S_IFREG | stat.S_IMODE(st_mode)) << 16
    else:
        info.external_attr = (stat.S_IFREG | 0o644) << 16
    bundle.writestr(info, data)

# The released portable CMake included a public Visual Studio Store test certificate.
CMAKE_STORE_TEMPLATE = (
    "toolchain/cmake/share/cmake-3.31/Templates/Windows/Windows_TemporaryKey.pfx",
    2560,
    "a957fb8c8a3e3e7b1b8d2c58e97e02759b61cd7cbecca409c0763c8d6d9691f4",
)


def unsupported_removals(old, new):
    return {old[key][0] for key in old.keys() - new.keys() if old[key] != CMAKE_STORE_TEMPLATE}


def index(archive):
    indexed = U.zip_index(archive)
    checksums = {}
    for key, info in indexed.items():
        with archive.open(info) as stream:
            checksum = hashlib.file_digest(stream, "sha256").hexdigest()
        checksums[key] = (info.filename, info.file_size, checksum)
    return checksums


def author(old, full, incremental, output, expected_old):
    old = U.canonical(old)
    full = U.canonical(full)
    incremental = U.canonical(incremental)
    output = U.canonical(output)
    if U.digest(old) != expected_old:
        raise ValueError("Published baseline checksum differs")
    with zipfile.ZipFile(old) as baseline, zipfile.ZipFile(full) as candidate:
        base_info = U.parse(baseline.read("BUILD_INFO.json"))
        release_info = U.parse(candidate.read("BUILD_INFO.json"))
        old_files, new_files = index(baseline), index(candidate)
        changed = []
        unsupported = unsupported_removals(old_files, new_files)
        for key, (name, size, sha) in new_files.items():
            prior = old_files.get(key)
            if prior and prior[2] == sha and prior[0] == name:
                continue
            if not U.managed(name) or (prior and prior[0] != name):
                unsupported.add(name)
            else:
                changed.append({"path": name, "size": size, "sha256": sha, "previous": prior[2] if prior else None})
        if unsupported:
            raise ValueError("Changes outside the launcher-only policy: " + ", ".join(sorted(unsupported)[:30]))
        zip_time = deterministic_zip_time()
        with zipfile.ZipFile(incremental, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as delta:
            for item in sorted(changed, key=lambda row: row["path"]):
                write_deterministic_zip_entry(delta, item["path"], candidate.read(item["path"]), zip_time)
    def asset(path, kind):
        return {"name": path.name, "kind": kind, "from": ["v" + base_info["launcher_version"]],
                "size": path.stat().st_size, "sha256": U.digest(path), "files": changed}
    data = {"schema": 1, "version": "v" + release_info["launcher_version"], "platform": "windows-x64",
            "source_commit": release_info["source_commit"], "min_updater": "0.1.2-preview",
            "compatibility": {"scope": "launcher", "migrations": [], "invalidates": [], "rollback": "copy-before-replace"},
            "assets": [asset(incremental, "incremental"), asset(full, "full")]}
    raw = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    U.manifest(raw, data["version"])
    with output.open("xb") as stream:
        stream.write(raw)
    print(json.dumps({"version": data["version"], "changed": len(changed), "incremental_bytes": incremental.stat().st_size,
                      "full_bytes": full.stat().st_size, "signed": False}))


def author_runtime(old, full, output, expected_old):
    """Author a signed-ready runtime-migration manifest (full ZIP only, no launcher-only delta)."""
    old = U.canonical(old)
    full = U.canonical(full)
    output = U.canonical(output)
    if U.digest(old) != expected_old:
        raise ValueError("Published baseline checksum differs")
    with zipfile.ZipFile(old) as baseline, zipfile.ZipFile(full) as candidate:
        base_info = U.parse(baseline.read("BUILD_INFO.json"))
        release_info = U.parse(candidate.read("BUILD_INFO.json"))
        if U.version_key(base_info["launcher_version"]) >= U.version_key(release_info["launcher_version"]):
            raise ValueError("Target release version must be newer than the baseline")
    runtime_ver = release_info.get("runtime_version") or release_info["launcher_version"]
    data = {
        "schema": 1,
        "version": "v" + release_info["launcher_version"],
        "platform": "windows-x64",
        "source_commit": release_info["source_commit"],
        "min_updater": release_info["launcher_version"],
        "compatibility": {
            "scope": "launcher+runtime",
            "migrations": [f"runtime-rebuild-v{runtime_ver}", f"config-merge-v{runtime_ver}"],
            "invalidates": ["native-runtime"],
            "rollback": "backup-and-restore",
        },
        "assets": [
            {
                "name": full.name,
                "kind": "full",
                "from": ["v" + base_info["launcher_version"]],
                "size": full.stat().st_size,
                "sha256": U.digest(full),
                "files": [],
            }
        ],
    }
    raw = (json.dumps(data, indent=2) + "\n").encode("utf-8")
    U.manifest(raw, data["version"])
    with output.open("xb") as stream:
        stream.write(raw)
    print(json.dumps({
        "version": data["version"],
        "scope": "launcher+runtime",
        "full_bytes": full.stat().st_size,
        "signed": False,
    }))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("full", type=Path)
    parser.add_argument("incremental", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--baseline-sha", required=True)
    parser.add_argument("--scope", choices=("launcher", "runtime"), default="launcher")
    args = parser.parse_args()
    if args.scope == "runtime":
        author_runtime(args.old, args.full, args.manifest, args.baseline_sha)
    else:
        author(args.old, args.full, args.incremental, args.manifest, args.baseline_sha)
