"""Selective /O2 -march=cometlake and LLVM 19 PGO lifted shard builder for Performance Edition R3.

Compiles ETW-verified hot lifted .cpp shards with /O2 -march=cometlake (and optional PGO),
while hardlinking cold shards from the verified lifted-o1 baseline to protect I-cache footprint
and compile RAM on i5-10400 (16 GB RAM, --jobs 2 default).
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
LIFT_ROOT = ROOT / "local" / "lifted-sources"
DEFAULT_COLD_BASE = ROOT / "local" / "lifted-o1"
DEFAULT_RECOMP_INC = ROOT / "references" / "xc2-ns2-recomp" / "third_party" / "fefw-recomp" / "recomp" / "include"
MODULES = ["main-lift", "sdk-lift", "subsdk0-lift", "subsdk1-lift", "subsdk2-lift", "subsdk3-lift", "rtld-lift"]

# Top 25 ETW-hottest lifted shards from R3-CLEAN-PRODUCTION profile (etw_r3_analysis.json):
# Covers >90% of all lifted guest CPU across xc3 main, guest-83, guest-115, and guest-119.
DEFAULT_HOT_SHARDS = [
    "main-lift/c_063.cpp",
    "main-lift/c_053.cpp",
    "main-lift/c_048.cpp",
    "main-lift/c_052.cpp",
    "main-lift/c_062.cpp",
    "main-lift/c_050.cpp",
    "main-lift/c_054.cpp",
    "main-lift/c_061.cpp",
    "main-lift/c_056.cpp",
    "main-lift/c_057.cpp",
    "main-lift/c_000.cpp",
    "main-lift/c_049.cpp",
    "main-lift/c_060.cpp",
    "main-lift/c_059.cpp",
    "main-lift/c_001.cpp",
    "main-lift/c_051.cpp",
    "main-lift/c_055.cpp",
    "main-lift/c_058.cpp",
    "main-lift/c_002.cpp",
    "sdk-lift/c_002.cpp",
    "sdk-lift/c_012.cpp",
    "sdk-lift/c_014.cpp",
    "sdk-lift/c_010.cpp",
    "sdk-lift/c_000.cpp",
    "sdk-lift/c_001.cpp",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--clang-cl", required=True)
    ap.add_argument("--recomp-include", type=Path, default=DEFAULT_RECOMP_INC)
    ap.add_argument("--lift-root", type=Path, default=LIFT_ROOT)
    ap.add_argument("--cold-base", type=Path, default=DEFAULT_COLD_BASE)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--opt", default="/O2", choices=("/O1", "/O2"))
    ap.add_argument("--march", default="cometlake")
    ap.add_argument("--all", action="store_true", help="Compile all 153 shards instead of selective hot set")
    ap.add_argument("--pgo-gen", action="store_true", help="Instrument hot shards with -fprofile-instr-generate")
    ap.add_argument("--pgo-use", type=Path, help="Optimize hot shards with -fprofile-instr-use=<profdata>")
    args = ap.parse_args()

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    recomp_inc = str(args.recomp_include.resolve(strict=True))
    lift_root = args.lift_root.resolve(strict=True)
    cold_base = None if args.all else args.cold_base.resolve(strict=True)
    hot_set = set(DEFAULT_HOT_SHARDS)

    all_tasks: list[tuple[str, Path, Path, bool]] = []
    for mod in MODULES:
        mdir = lift_root / mod
        (out_dir / mod).mkdir(parents=True, exist_ok=True)
        for cpp in sorted(mdir.glob("*.cpp")):
            rel = f"{mod}/{cpp.name}"
            is_hot = args.all or (rel in hot_set)
            obj = out_dir / mod / (cpp.stem + ".cpp.obj")
            all_tasks.append((mod, cpp, obj, is_hot))

    if len(all_tasks) != 153:
        raise RuntimeError(f"Expected 153 lifted shards, found {len(all_tasks)}")

    # Link cold shards from verified lifted-o1 baseline
    linked_cold = 0
    to_compile: list[tuple[str, Path, Path]] = []
    for mod, cpp, obj, is_hot in all_tasks:
        if not is_hot:
            src_obj = cold_base / mod / obj.name
            if not src_obj.is_file():
                raise FileNotFoundError(f"Missing cold baseline object: {src_obj}")
            if obj.exists():
                obj.unlink()
            try:
                os.link(src_obj, obj)
            except OSError:
                shutil.copyfile(src_obj, obj)
            linked_cold += 1
        else:
            if not obj.is_file() or obj.stat().st_size == 0:
                to_compile.append((mod, cpp, obj))

    extra_flags: list[str] = []
    if args.march:
        extra_flags.append(f"/clang:-march={args.march}")
    if args.pgo_gen:
        extra_flags.append("/clang:-fprofile-instr-generate")
    if args.pgo_use:
        prof = str(args.pgo_use.resolve(strict=True))
        extra_flags.append(f"/clang:-fprofile-instr-use={prof}")
        extra_flags.append("-Wno-profile-instr-out-of-date")
        extra_flags.append("-Wno-profile-instr-unprofiled")

    print(
        f"[lifted-r3] total=153 cold_linked={linked_cold} hot_compiling={len(to_compile)} "
        f"opt={args.opt} march={args.march} jobs={args.jobs} extra={extra_flags}",
        flush=True,
    )

    t0 = time.monotonic()
    failed = []
    done = 0

    def compile_one(item: tuple[str, Path, Path]) -> tuple[str, str, int, float, str]:
        mod, cpp, obj = item
        s = time.monotonic()
        cmd = [
            args.clang_cl,
            "/nologo", "/c", args.opt, "/w",
            "/EHs-c-", "/GR-", "/GS-",
            "-std:c++20", "-MT",
            "-fno-strict-aliasing",
            "/clang:-ffp-contract=off",
            "-fno-math-errno",
            "-fno-threadsafe-statics",
            "-mcx16", "-mfma",
            "-DNX_INLINE_INDIRECT",
            *extra_flags,
            f"/I{recomp_inc}",
            f"/I{cpp.parent}",
            f"/Fo{obj}",
            str(cpp),
        ]
        r = subprocess.run(cmd, capture_output=True)
        out = (r.stdout or b"").decode("utf-8", errors="replace")
        err = (r.stderr or b"").decode("utf-8", errors="replace")
        return mod, cpp.name, r.returncode, time.monotonic() - s, (out + err).strip()

    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futs = [pool.submit(compile_one, t) for t in to_compile]
        for fut in as_completed(futs):
            mod, name, rc, dt, msg = fut.result()
            done += 1
            if rc != 0:
                failed.append((mod, name, rc, msg[:400]))
                print(f"[FAIL {done}/{len(to_compile)}] {mod}/{name} rc={rc} ({dt:.1f}s): {msg[:240]}", flush=True)
            else:
                print(f"[OK {done:2d}/{len(to_compile)}] {mod}/{name} ({dt:.1f}s, elapsed={time.monotonic()-t0:.0f}s)", flush=True)

    elapsed = time.monotonic() - t0
    if failed:
        print(f"[lifted-r3] FAILED {len(failed)} shards!", flush=True)
        return 1

    total_bytes = sum(o.stat().st_size for (_, _, o, _) in all_tasks)
    manifest = {
        "source_root": str(lift_root),
        "cold_base": str(cold_base) if cold_base else None,
        "out_dir": str(out_dir),
        "total_shards": 153,
        "hot_shards": sorted(hot_set) if not args.all else "ALL",
        "opt": args.opt,
        "march": args.march,
        "pgo_gen": args.pgo_gen,
        "pgo_use": str(args.pgo_use) if args.pgo_use else None,
        "jobs": args.jobs,
        "elapsed_seconds": round(elapsed, 2),
        "total_obj_bytes": total_bytes,
    }
    (out_dir / "build_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"[lifted-r3] ALL 153 OBJECTS READY in {elapsed:.1f}s! total_obj_bytes={total_bytes:,}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
