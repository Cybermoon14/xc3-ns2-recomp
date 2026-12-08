"""Run diverse LLVM 19 PGO training session (title, menu, Movie 1, exploration, camera, combat)
on builds/r3-pgo-gen/xc3.exe, trigger clean __llvm_profile_write_file() via PGO_FLUSH,
and merge .profraw into builds/r3-pgo.profdata.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_LLVM_PROFDATA = Path(shutil.which("llvm-profdata") or "llvm-profdata")


def write_probe(run_dir: Path, seq: int, action: str, hold_ms: int = 350) -> None:
    (run_dir / "input-probe.txt").write_text(f"{seq} {action} {hold_ms}\n", encoding="ascii")


def read_log(log_path: Path) -> str:
    return log_path.read_text(encoding="utf-8", errors="ignore") if log_path.is_file() else ""


def in_loading_after_title(log_text: str) -> bool:
    cmds = [int(m.group(1)) for m in re.finditer(r"nvn\.gprof:.*?(\d+) cmds/f", log_text)]
    return any(c > 2000 for c in cmds) and cmds[-1] < 800


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("exe", "exefs", "content", "shader-cache", "relr"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("pipeline-seed", "run-dir", "profdata", "llvm-profdata", "media"):
        parser.add_argument("--" + name, type=Path)
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    exefs = args.exefs.resolve(strict=True)
    content = args.content.resolve(strict=True)
    shader_cache = args.shader_cache.resolve(strict=True)
    pipeline_seed = args.pipeline_seed.resolve() if args.pipeline_seed else None
    relr_src = args.relr.resolve(strict=True)
    run_dir = args.run_dir or ROOT / "logs" / f"pgo-train-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    run_dir = run_dir.resolve()
    run_dir.mkdir(parents=True)
    shutil.copyfile(relr_src, run_dir / "relr.tsv")
    if pipeline_seed is not None:
        for name in ("pipeline_cache.bin", "pipeline_keys.bin"):
            if (pipeline_seed / name).is_file():
                shutil.copyfile(pipeline_seed / name, run_dir / name)

    ini = (
        "[am]\nresolution=1920x1080\n"
        "[upscale]\nrender_quality=native\n"
        "[nvn]\ngob_switch1=1\nfront_face_mode=0\nmirror_capture=auto\n"
        "mirror_gfx_storage_writeback=0\ntex_preupload=1\n"
        "[gfx]\nvma_tex_pool=1\nframes_in_flight=2\n"
        "[dlss]\nupscaler=taau\nframe_gen=off\n"
        "[media]\nhwdec=1\nhwdec_backend=auto\n"
        "[ouroboros]\nheartbeat_seconds=10\n"
        "[fs]\ntrace_reads=0\nsave_backups=0\n"
        "[diag]\nwatchdog_seconds=45\n"
        "[log]\nlevel=info\n"
    )
    (run_dir / "first_boot.ini").write_text(ini, encoding="ascii")

    profraw = run_dir / "xc3_pgo.profraw"
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("NXRT_", "XC2_", "XC3_"))}
    if args.media:
        env["PATH"] = str(args.media.resolve(strict=True)) + os.pathsep + env.get("PATH", "")
    env["LLVM_PROFILE_FILE"] = str(profraw)
    env["NXRT_SYSTEM_LANGUAGE"] = "BritishEnglish"
    env["NXRT_NVN_SHADER_CACHE"] = str(shader_cache)
    env["XC3_WINDOWED"] = "1"
    env["XC3_INPUT_PROBE"] = "1"
    env["NXRT_GFX_WINDOW_WIDTH"] = "1920"
    env["NXRT_GFX_WINDOW_HEIGHT"] = "1080"

    print(f"[pgo-train] run_dir={run_dir} profraw={profraw}", flush=True)
    log_path = run_dir / "boot.log"
    with (run_dir / "stdout.txt").open("wb") as out_f, (run_dir / "stderr.txt").open("wb") as err_f:
        proc = subprocess.Popen(
            [str(exe), str(exefs), str(content)],
            cwd=run_dir,
            env=env,
            stdout=out_f,
            stderr=err_f,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        seq = 0
        # 1. Wait for title screen (train title rendering)
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline and proc.poll() is None:
            cmds = [int(m.group(1)) for m in re.finditer(r"nvn\.gprof:.*?(\d+) cmds/f", read_log(log_path))]
            if len([c for c in cmds if c > 2000]) >= 2:
                break
            time.sleep(0.5)
        if proc.poll() is not None:
            print(f"[pgo-train] exited early at title rc={proc.returncode}", flush=True)
            return 1

        # 2. Navigate Title -> New Game -> Normal -> Confirm
        time.sleep(3.0)
        for step in range(1, 20):
            if proc.poll() is not None:
                break
            txt = read_log(log_path)
            if "vcodec: VP9 decoder 1 created" in txt or in_loading_after_title(txt):
                print(f"[pgo-train] entered New Game at step {step}", flush=True)
                break
            seq += 1
            write_probe(run_dir, seq, "A", 350)
            time.sleep(3.5)

        # 3. Train Movie 1 playback for 18s then skip to Everblight Plain
        t0 = time.monotonic()
        while time.monotonic() - t0 < 150 and proc.poll() is None:
            if "vcodec: decoder 1: first picture" in read_log(log_path):
                break
            time.sleep(0.5)
        if proc.poll() is None and "vcodec: decoder 1: first picture" in read_log(log_path):
            time.sleep(18.0)
            for _ in range(2):
                if "vcodec: decoder 1 finalized" in read_log(log_path) or proc.poll() is not None:
                    break
                seq += 1
                write_probe(run_dir, seq, "A", 200)
                time.sleep(0.9)
                seq += 1
                write_probe(run_dir, seq, "X", 4500)
                time.sleep(8.0)

        # 4. Train Everblight Plain: exploration, camera pans, strafing, combat, menu toggle
        if proc.poll() is None:
            print("[pgo-train] waiting 16s for Everblight Plain...", flush=True)
            time.sleep(16.0)
            actions = [
                ("CAMERA", 600, 1.8),
                ("A", 350, 2.0),
                ("B", 350, 2.0),
                ("WALK", 2600, 4.0),
                ("CAMERA", 2600, 4.0),
                ("WALK_LEFT", 2200, 3.5),
                ("CAMERA_LEFT", 2600, 4.0),
                ("WALK_RIGHT", 2200, 3.5),
                ("WALK_BACK", 2000, 3.5),
                ("CAMERA_UP", 1500, 2.5),
                ("CAMERA_DOWN", 1500, 2.5),
                ("X", 300, 2.5),
                ("B", 300, 2.5),
                ("WALK", 2500, 5.0),
                ("CAMERA", 2500, 5.0),
            ]
            for act, hold, wait in actions:
                if proc.poll() is not None:
                    break
                seq += 1
                write_probe(run_dir, seq, act, hold)
                time.sleep(wait)

            # 5. Flush LLVM PGO raw profile cleanly before terminating
            seq += 1
            write_probe(run_dir, seq, "PGO_FLUSH", 200)
            print("[pgo-train] requested PGO_FLUSH; waiting for profile write...", flush=True)
            for _ in range(30):
                if "LLVM PGO profile flushed" in read_log(log_path):
                    break
                time.sleep(0.5)
            time.sleep(1.5)
            proc.terminate()
        proc.wait(timeout=20)

    if not profraw.is_file() or profraw.stat().st_size == 0:
        print(f"[pgo-train] ERROR: profraw missing or empty at {profraw}", flush=True)
        return 1
    print(f"[pgo-train] profraw written: {profraw.stat().st_size:,} bytes", flush=True)

    profdata = (args.profdata or ROOT / "builds/r3-pgo.profdata").resolve()
    cmd = [str(args.llvm_profdata or DEFAULT_LLVM_PROFDATA), "merge", "-output", str(profdata), str(profraw)]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        out = (r.stdout or b"").decode("utf-8", errors="replace")
        err = (r.stderr or b"").decode("utf-8", errors="replace")
        print(f"[pgo-train] llvm-profdata merge failed: {out} {err}", flush=True)
        return 1
    print(f"[pgo-train] merged profdata: {profdata} ({profdata.stat().st_size:,} bytes)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
