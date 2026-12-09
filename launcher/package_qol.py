"""Author an unsigned launcher replacement manifest and a compact incremental ZIP."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zipfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import qol_update as U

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
        with zipfile.ZipFile(incremental, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as delta:
            for item in sorted(changed, key=lambda row: row["path"]):
                delta.writestr(item["path"], candidate.read(item["path"]))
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for param in ("old", "full", "incremental", "manifest"):
        parser.add_argument(param, type=Path)
    parser.add_argument("--baseline-sha", required=True)
    args = parser.parse_args()
    author(args.old, args.full, args.incremental, args.manifest, args.baseline_sha)
