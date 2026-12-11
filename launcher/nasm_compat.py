"""NASM Unicode/long-path preflight and ASCII-safe shim provisioning (Issue #9 / BUG-007)."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


SAFE_ASCII_MAX_LEN = 180
PREFLIGHT_ASM = (
    "section .text\n"
    "global ouroboros_nasm_preflight\n"
    "ouroboros_nasm_preflight:\n"
    "    xor eax, eax\n"
    "    ret\n"
)


def is_ascii_safe_path(path: Path | str, max_len: int = SAFE_ASCII_MAX_LEN) -> bool:
    text = str(path)
    if not text or len(text) > max_len:
        return False
    return all(32 <= ord(ch) < 127 for ch in text)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _validate_x64_coff(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 20:
            return False
        with path.open("rb") as stream:
            header = stream.read(2)
        return header == b"\x64\x86"
    except OSError:
        return False


def _probe_writable_dir(candidate: Path) -> bool:
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        if candidate.is_symlink():
            return False
        probe = candidate / f".write-probe-{os.getpid()}"
        probe.write_bytes(b"ok")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def select_ascii_work_root(dest: Path) -> Path:
    """Select a short, user-writable, pure-ASCII workspace without admin privileges or 8.3 reliance."""
    dest_resolved = dest.resolve()
    dest_tag = hashlib.sha256(str(dest_resolved).casefold().encode("utf-8")).hexdigest()[:12]
    candidates: list[Path] = []
    if is_ascii_safe_path(dest_resolved, max_len=110):
        candidates.append(dest_resolved / ".tmp" / "nasm-compat")
    anchor = dest_resolved.anchor
    if anchor and is_ascii_safe_path(anchor, max_len=16):
        candidates.append(Path(anchor) / ".ouroboros-nasm" / dest_tag)
    if os.name == "nt":
        public_dir = os.environ.get("PUBLIC", r"C:\Users\Public")
        if public_dir and is_ascii_safe_path(public_dir, max_len=80):
            candidates.append(Path(public_dir) / ".ouroboros-nasm" / dest_tag)
    sys_tmp = Path(tempfile.gettempdir())
    if is_ascii_safe_path(sys_tmp, max_len=90):
        candidates.append(sys_tmp / ".ouroboros-nasm" / dest_tag)
    for cand in candidates:
        if is_ascii_safe_path(cand, max_len=130) and _probe_writable_dir(cand):
            return cand
    raise ValueError(
        "NASM compatibility workspace unavailable: could not create a writable ASCII-safe temporary "
        "directory on the installation drive or public temporary folder."
    )


def _sync_asm_tree(src: Path, dst: Path) -> int:
    """Copy dav1d .asm/.inc/.mac include files into an ASCII-safe directory, preserving relative layout."""
    count = 0
    if not src.is_dir():
        return 0
    for root, dirs, files in os.walk(src, followlinks=False):
        rel = Path(root).relative_to(src)
        for fname in files:
            low = fname.lower()
            if not low.endswith((".asm", ".inc", ".mac")):
                continue
            s_file = Path(root) / fname
            d_file = dst / rel / fname
            d_file.parent.mkdir(parents=True, exist_ok=True)
            if not d_file.is_file() or d_file.stat().st_size != s_file.stat().st_size:
                shutil.copyfile(s_file, d_file)
            count += 1
    return count


def _build_or_reuse_shim(work_root: Path, tools: dict[str, Path], env: dict[str, str], source_root: Path) -> Path:
    shim_src = source_root / "tools" / "nasm_unicode_shim.cpp"
    if not shim_src.is_file():
        raise ValueError(f"NASM compatibility shim source is missing: {shim_src}")
    shim_exe = work_root / "nasm_shim.exe"
    stamp_file = work_root / "nasm_shim.stamp.json"
    clang_cl = tools["ClangCl"]
    lld_link = tools.get("LldLink", clang_cl.with_name("lld-link.exe"))
    expected = {
        "src_sha256": _sha256_file(shim_src),
        "clang_sha256": _sha256_file(clang_cl),
        "lld_sha256": _sha256_file(lld_link),
    }
    if shim_exe.is_file() and stamp_file.is_file():
        try:
            if json.loads(stamp_file.read_text(encoding="utf-8")) == expected:
                return shim_exe
        except (OSError, ValueError):
            pass

    stage_cpp = work_root / "nasm_unicode_shim.cpp"
    shutil.copyfile(shim_src, stage_cpp)
    tmp_exe = work_root / f"nasm_shim.{os.getpid()}.tmp.exe"
    obj_path = work_root / f"nasm_shim.{os.getpid()}.obj"
    try:
        cmd = [
            str(clang_cl), "/nologo", "/std:c++20", "/O2", "/EHsc", "/MT",
            f"/Fo:{obj_path}", str(stage_cpp),
            "/link", f"/OUT:{tmp_exe}", "kernel32.lib", "user32.lib",
        ]
        # Prefer bundled lld-link via clang-cl flag so host link.exe is never needed.
        cmd.insert(5, f"/clang:--ld-path={lld_link}")
        res = subprocess.run(cmd, cwd=str(work_root), env=env, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=60)
        if res.returncode != 0 or not tmp_exe.is_file():
            detail = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
            raise ValueError(f"NASM compatibility shim compilation failed (exit {res.returncode}): {detail[:400]}")
        tmp_exe.replace(shim_exe)
        stamp_file.write_text(json.dumps(expected, indent=2), encoding="utf-8")
        return shim_exe
    finally:
        obj_path.unlink(missing_ok=True)
        tmp_exe.unlink(missing_ok=True)


def _stage_nasm_exe(work_root: Path, real_nasm: Path) -> Path:
    if is_ascii_safe_path(real_nasm):
        return real_nasm
    staged = work_root / "nasm.exe"
    expected_sha = _sha256_file(real_nasm)
    if staged.is_file() and _sha256_file(staged) == expected_sha:
        return staged
    tmp = work_root / f"nasm.{os.getpid()}.tmp.exe"
    try:
        shutil.copyfile(real_nasm, tmp)
        if _sha256_file(tmp) != expected_sha:
            raise ValueError("NASM binary changed while staging into compatibility workspace.")
        tmp.replace(staged)
        return staged
    finally:
        tmp.unlink(missing_ok=True)


def _run_nasm_probe(nasm_exe: Path, src_asm: Path, out_obj: Path, dep_file: Path,
                    include_dirs: list[Path], env: dict[str, str]) -> tuple[bool, int, str]:
    out_obj.parent.mkdir(parents=True, exist_ok=True)
    out_obj.unlink(missing_ok=True)
    dep_file.unlink(missing_ok=True)
    cmd = [str(nasm_exe), "-f", "win64"]
    for inc in include_dirs:
        cmd.extend(["-I", str(inc) + os.sep])
    cmd.extend(["-MQ", str(out_obj), "-MF", str(dep_file), str(src_asm), "-o", str(out_obj)])
    try:
        res = subprocess.run(cmd, env=env, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30)
    except OSError as exc:
        return False, -1, str(exc)
    output = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    ok = (res.returncode == 0 and _validate_x64_coff(out_obj))
    return ok, res.returncode, output


def prepare_effective_nasm(tools: dict[str, Path], env: dict[str, str], dest: Path,
                           logs: Path, source_root: Path) -> Path:
    """Verify NASM with the effective build paths; activate Unicode-safe shim automatically if needed."""
    logs.mkdir(parents=True, exist_ok=True)
    record_path = logs / "nasm-preflight.json"

    if "Nasm" not in tools or not Path(tools["Nasm"]).is_file():
        record = {"status": "failed", "category": "nasm_unavailable",
                  "error": "NASM executable is missing from the portable toolchain descriptor."}
        record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        raise ValueError("NASM preflight error: NASM executable is unavailable.")

    real_nasm = Path(tools["Nasm"]).resolve()
    ver_res = subprocess.run([str(real_nasm), "-v"], env=env, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=15)
    if ver_res.returncode != 0:
        err = ((ver_res.stdout or "") + "\n" + (ver_res.stderr or "")).strip()
        record = {"status": "failed", "category": "nasm_unavailable", "exit_code": ver_res.returncode, "error": err[:400]}
        record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        raise ValueError(f"NASM preflight error: NASM executable failed version check (exit {ver_res.returncode}): {err}")
    nasm_version = (ver_res.stdout or ver_res.stderr or "").strip().splitlines()[0]

    dav1d_root = tools["Nxrt"] / "third_party/fefw-recomp/runtime/third_party/dav1d"
    dav1d_src = dav1d_root / "src"
    dav1d_cfg = dav1d_root / "config"
    include_dirs = [d for d in (dav1d_src, dav1d_cfg) if d.is_dir()]

    probe_dir = dest / "link" / ".nasm-preflight"
    probe_dir.mkdir(parents=True, exist_ok=True)
    probe_asm = probe_dir / "preflight_probe.asm"
    probe_obj = probe_dir / "preflight_probe.obj"
    probe_dep = probe_dir / "preflight_probe.obj.d"
    probe_asm.write_text(PREFLIGHT_ASM, encoding="ascii")

    # Check if all effective paths are pure ASCII & within safe length AND direct NASM succeeds.
    effective_paths = [real_nasm, probe_asm, probe_obj, *include_dirs]
    all_ascii_safe = all(is_ascii_safe_path(p) for p in effective_paths)
    direct_ok, direct_rc, direct_out = _run_nasm_probe(real_nasm, probe_asm, probe_obj, probe_dep, include_dirs, env)

    if all_ascii_safe and direct_ok:
        shutil.rmtree(probe_dir, ignore_errors=True)
        record = {
            "status": "ok",
            "mode": "direct",
            "nasm_version": nasm_version,
            "all_paths_ascii_safe": True,
            "direct_exit_code": direct_rc,
        }
        record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        print(f"NASM preflight passed (direct, {nasm_version}).", flush=True)
        return real_nasm

    # Activate the ASCII-safe Win32 Unicode NASM compatibility shim.
    work_root = select_ascii_work_root(dest)
    staged_nasm = _stage_nasm_exe(work_root, real_nasm)
    shim_exe = _build_or_reuse_shim(work_root, tools, env, source_root)

    dir_maps: list[tuple[Path, Path]] = []
    for tag, inc_dir in (("dav1d_src", dav1d_src), ("dav1d_cfg", dav1d_cfg)):
        if inc_dir.is_dir() and not is_ascii_safe_path(inc_dir):
            staged_inc = work_root / tag
            _sync_asm_tree(inc_dir, staged_inc)
            dir_maps.append((staged_inc, inc_dir.resolve()))

    cfg_lines = [
        f"nasm={staged_nasm}",
        f"work={work_root / 'jobs'}",
    ]
    for staged_inc, orig_inc in dir_maps:
        cfg_lines.append(f"map={staged_inc}|{orig_inc}")
    (work_root / "nasm_shim.cfg").write_text("\n".join(cfg_lines) + "\n", encoding="utf-8", newline="\n")

    shim_ok, shim_rc, shim_out = _run_nasm_probe(shim_exe, probe_asm, probe_obj, probe_dep, include_dirs, env)
    shutil.rmtree(probe_dir, ignore_errors=True)
    if not shim_ok:
        record = {
            "status": "failed",
            "mode": "unicode-shim",
            "nasm_version": nasm_version,
            "all_paths_ascii_safe": all_ascii_safe,
            "direct_exit_code": direct_rc,
            "shim_exit_code": shim_rc,
            "error": shim_out[:400],
        }
        record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        raise ValueError(
            f"NASM preflight error (compatibility shim exit {shim_rc}): {shim_out or 'failed to produce valid x86-64 COFF object'}"
        )

    record = {
        "status": "ok",
        "mode": "unicode-shim",
        "nasm_version": nasm_version,
        "all_paths_ascii_safe": all_ascii_safe,
        "direct_exit_code": direct_rc,
        "shim_exit_code": shim_rc,
    }
    record_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(f"NASM preflight passed (Unicode compatibility shim active, {nasm_version}).", flush=True)
    return shim_exe
