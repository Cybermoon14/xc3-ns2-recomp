"""Regenerate verified XC3 modules using their proposed guest bases and explicit module IDs."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from preflight import BASES, plan


def tool_commit(path, git="git"):
    stamp = Path(path) / ".ouroboros-pinned-commit.json"
    if stamp.is_file():
        meta = json.loads(stamp.read_text(encoding="utf-8"))
        files = meta.get("files") or {}
        if not files or not meta.get("commit"):
            raise ValueError("invalid pinned nxrecomp verification manifest")
        for rel, expected in files.items():
            target = Path(path) / rel
            if not target.is_file() or hash_file(target) != expected:
                raise ValueError(f"pinned nxrecomp file modified or missing: {rel}")
        return str(meta["commit"])
    common = [str(git), "-C", str(path)]
    result = subprocess.run(common + ["rev-parse", "HEAD"], check=True, capture_output=True)
    diff = subprocess.run(common + ["status", "--porcelain", "--untracked-files=no", "--", "."],
                          check=True, capture_output=True)
    diff_text = (diff.stdout or b"").decode("utf-8", errors="replace").strip()
    if diff_text:
        raise ValueError("the pinned nxrecomp tracked files were modified")
    return (result.stdout or b"").decode("utf-8", errors="replace").strip()


def hash_file(path):
    with path.open("rb") as stream:
        from hashlib import file_digest
        return file_digest(stream, "sha256").hexdigest()


def lifter_command(backend, *args):
    bootstrap = Path(__file__).resolve().with_name("nxrecomp_bootstrap.py")
    return [sys.executable, "-I", "-B", "-X", "utf8", str(bootstrap), str(backend.resolve()), *args]


def generate(root, entry, exefs, backend, workers):
    name = entry["name"]
    destination = root / f"{name}-lift"
    manifest = destination / "generated-files.json"
    commit = tool_commit(backend)

    def _valid_cached():
        if not manifest.is_file():
            return False, "missing generated-files.json"
        try:
            raw = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return False, f"corrupt generated-files.json: {exc}"
        if isinstance(raw, dict) and "files" in raw and isinstance(raw["files"], dict):
            if raw.get("module_sha256") != entry["sha256"]:
                return False, "module ExeFS SHA-256 changed"
            if raw.get("nxrecomp_commit") != commit:
                return False, "nxrecomp lifter revision changed"
            cached = raw["files"]
        else:
            cached = raw
        existing = {path.name for path in destination.glob("*.cpp")}
        if existing != {filename for filename in cached if filename.endswith(".cpp")}:
            return False, "generated C++ file set differs"
        if not all((destination / fname).is_file() and hash_file(destination / fname) == digest for fname, digest in cached.items()):
            return False, "generated file digest mismatch"
        return True, "ok"

    if destination.exists():
        ok, reason = _valid_cached()
        if ok:
            print(f"cache hit: {destination}", flush=True)
            return
        print(f"regenerating {destination}: {reason}", flush=True)

    shards = {"main": 64, "rtld": 2}.get(name, 16)
    with tempfile.TemporaryDirectory(dir=root, prefix=f".{name}-") as scratch:
        output = Path(scratch) / "out"
        with (Path(scratch) / "lift.log").open("w", encoding="utf-8") as stream:
            command = lifter_command(backend, "lift", str(exefs / name), str(output),
                                     "--name", name, "--base", hex(entry["base"]),
                                     "--index", str(entry["index"]), "--kind", "nso",
                                     "--jobs", str(workers), "--shards", str(shards))
            result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT)
        log = (Path(scratch) / "lift.log").read_text(encoding="utf-8", errors="replace")
        print(log, end="", flush=True)
        result.check_returncode()
        files = sorted(output.glob("*.cpp")) + [output / "funcs.h"]
        if not (output / f"module_{name}.cpp").is_file() or len(files) < 3:
            raise ValueError(f"incomplete generated module: {name}")
        manifest_payload = {
            "module": name,
            "module_sha256": entry["sha256"],
            "nxrecomp_commit": commit,
            "files": {path.name: hash_file(path) for path in files},
        }
        (output / "generated-files.json").write_text(
            json.dumps(manifest_payload, indent=2) + "\n", encoding="utf-8")
        (output / "lift.log").write_text(log, encoding="utf-8")
        stale = None
        if destination.exists():
            stale = root / f".stale-{name}-{os.getpid()}-{uuid.uuid4().hex}"
            destination.rename(stale)
        try:
            for attempt in range(6):
                try:
                    output.rename(destination)
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.25 * (attempt + 1))
        except Exception:
            if stale is not None and stale.exists() and not destination.exists():
                stale.rename(destination)
            raise
        finally:
            if stale is not None and stale.exists():
                shutil.rmtree(stale, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("exefs", "manifest", "nxrecomp", "out"):
        parser.add_argument(f"--{flag}", required=True, type=Path)
    parser.add_argument("--modules", nargs="+", choices=tuple(BASES), default=list(BASES))
    parser.add_argument("--jobs", type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    profile = plan(args.exefs, args.manifest)
    profile["nxrecomp_commit"] = tool_commit(args.nxrecomp)
    profile["generator_sha256"] = hash_file(Path(__file__))
    encoded = json.dumps(profile, sort_keys=True, indent=2) + "\n"
    key = sha256(encoded.encode()).hexdigest()[:16]
    root = args.out / key
    root.mkdir(parents=True, exist_ok=True)
    (root / "profile.json").write_text(encoded, encoding="utf-8")
    print(f"profile: {root}", flush=True)
    for entry in profile["modules"]:
        if entry["name"] in args.modules:
            generate(root, entry, args.exefs, args.nxrecomp, args.jobs)


if __name__ == "__main__":
    main()
