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


def _shim_source_bytes(source_root: Path) -> bytes:
    shim_src = source_root / "tools" / "nasm_unicode_shim.cpp"
    if shim_src.is_file():
        return shim_src.read_bytes()
    return EMBEDDED_SHIM_SOURCE.encode("utf-8")


def _build_or_reuse_shim(work_root: Path, tools: dict[str, Path], env: dict[str, str], source_root: Path) -> Path:
    shim_bytes = _shim_source_bytes(source_root)
    shim_exe = work_root / "nasm_shim.exe"
    stamp_file = work_root / "nasm_shim.stamp.json"
    clang_cl = tools["ClangCl"]
    lld_link = tools.get("LldLink", clang_cl.with_name("lld-link.exe"))
    expected = {
        "src_sha256": hashlib.sha256(shim_bytes).hexdigest(),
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
    stage_cpp.write_bytes(shim_bytes)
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


EMBEDDED_SHIM_SOURCE = '// Native Win32 UTF-16LE Unicode-safe NASM shim for Project Ouroboros (Issue #9 / BUG-007).\n// Allows legacy ANSI NASM 2.16.x on Windows to assemble dav1d x86-64 files cleanly when\n// source, include, launcher, or build output paths contain non-ASCII Unicode characters\n// (such as U+2013 EN DASH) or spaces/long paths, while preserving full x86-64 AVX2/AVX-512/SSE\n// assembly optimizations and Ninja depfile tracking.\n#ifndef UNICODE\n#define UNICODE\n#endif\n#ifndef _UNICODE\n#define _UNICODE\n#endif\n#define WIN32_LEAN_AND_MEAN\n#include <windows.h>\n\n#include <cstdio>\n#include <cstdlib>\n#include <cstring>\n#include <string>\n#include <utility>\n#include <vector>\n\nnamespace {\n\nstd::wstring utf8_to_wide(const std::string& s) {\n    if (s.empty()) return L"";\n    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);\n    if (n <= 0) return L"";\n    std::wstring out(static_cast<size_t>(n), L\'\\0\');\n    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), n);\n    return out;\n}\n\nstd::string wide_to_utf8(const std::wstring& w) {\n    if (w.empty()) return "";\n    int n = WideCharToMultiByte(CP_UTF8, 0, w.data(), static_cast<int>(w.size()), nullptr, 0, nullptr, nullptr);\n    if (n <= 0) return "";\n    std::string out(static_cast<size_t>(n), \'\\0\');\n    WideCharToMultiByte(CP_UTF8, 0, w.data(), static_cast<int>(w.size()), out.data(), n, nullptr, nullptr);\n    return out;\n}\n\nbool is_pure_ascii_short(const std::wstring& s, size_t max_len = 180) {\n    if (s.size() > max_len) return false;\n    for (wchar_t ch : s) {\n        if (ch < 32 || ch >= 127) return false;\n    }\n    return true;\n}\n\nstd::wstring normalize_slashes(std::wstring s, wchar_t sep = L\'\\\\\') {\n    for (auto& ch : s) {\n        if (ch == L\'/\' || ch == L\'\\\\\') ch = sep;\n    }\n    while (s.size() > 3 && s.back() == sep) s.pop_back();\n    return s;\n}\n\nstd::wstring lowercase_ascii_fold(const std::wstring& s) {\n    std::wstring out = normalize_slashes(s, L\'\\\\\');\n    if (!out.empty()) {\n        CharLowerBuffW(out.data(), static_cast<DWORD>(out.size()));\n    }\n    return out;\n}\n\nstd::wstring win_long_path(const std::wstring& raw) {\n    std::wstring p = normalize_slashes(raw, L\'\\\\\');\n    if (p.rfind(L"\\\\\\\\?\\\\", 0) == 0) return p;\n    if (p.size() < 240) return p;\n    if (p.rfind(L"\\\\\\\\", 0) == 0) return L"\\\\\\\\?\\\\UNC\\\\" + p.substr(2);\n    if (p.size() >= 2 && p[1] == L\':\') return L"\\\\\\\\?\\\\" + p;\n    return p;\n}\n\nbool ensure_parent_dirs(const std::wstring& file_path) {\n    std::wstring p = normalize_slashes(file_path, L\'\\\\\');\n    size_t pos = p.find_last_of(L\'\\\\\');\n    if (pos == std::wstring::npos || pos <= 2) return true;\n    std::wstring dir = p.substr(0, pos);\n    for (size_t i = 3; i <= dir.size(); ++i) {\n        if (i == dir.size() || dir[i] == L\'\\\\\') {\n            std::wstring sub = dir.substr(0, i);\n            if (sub.size() >= 2 && sub.back() == L\':\') continue;\n            std::wstring lp = win_long_path(sub);\n            if (!CreateDirectoryW(lp.c_str(), nullptr)) {\n                DWORD err = GetLastError();\n                if (err != ERROR_ALREADY_EXISTS) return false;\n            }\n        }\n    }\n    return true;\n}\n\nbool remove_dir_recursive(const std::wstring& dir) {\n    std::wstring lp = win_long_path(dir);\n    WIN32_FIND_DATAW fd{};\n    HANDLE h = FindFirstFileW((lp + L"\\\\*").c_str(), &fd);\n    if (h != INVALID_HANDLE_VALUE) {\n        do {\n            if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;\n            std::wstring child = dir + L"\\\\" + fd.cFileName;\n            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {\n                if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) {\n                    remove_dir_recursive(child);\n                } else {\n                    RemoveDirectoryW(win_long_path(child).c_str());\n                }\n            } else {\n                SetFileAttributesW(win_long_path(child).c_str(), FILE_ATTRIBUTE_NORMAL);\n                DeleteFileW(win_long_path(child).c_str());\n            }\n        } while (FindNextFileW(h, &fd));\n        FindClose(h);\n    }\n    return RemoveDirectoryW(lp.c_str()) != 0;\n}\n\nbool copy_asm_tree(const std::wstring& src_dir, const std::wstring& dst_dir) {\n    if (!CreateDirectoryW(win_long_path(dst_dir).c_str(), nullptr)) {\n        if (GetLastError() != ERROR_ALREADY_EXISTS) return false;\n    }\n    WIN32_FIND_DATAW fd{};\n    HANDLE h = FindFirstFileW((win_long_path(src_dir) + L"\\\\*").c_str(), &fd);\n    if (h == INVALID_HANDLE_VALUE) return false;\n    bool ok = true;\n    do {\n        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;\n        std::wstring s_child = src_dir + L"\\\\" + fd.cFileName;\n        std::wstring d_child = dst_dir + L"\\\\" + fd.cFileName;\n        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {\n            if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) {\n                if (!copy_asm_tree(s_child, d_child)) ok = false;\n            }\n        } else {\n            std::wstring name = fd.cFileName;\n            std::wstring low = lowercase_ascii_fold(name);\n            if (low.size() >= 4 && (low.ends_with(L".asm") || low.ends_with(L".inc") || low.ends_with(L".mac"))) {\n                if (!CopyFileW(win_long_path(s_child).c_str(), win_long_path(d_child).c_str(), FALSE)) {\n                    ok = false;\n                }\n            }\n        }\n    } while (FindNextFileW(h, &fd));\n    FindClose(h);\n    return ok;\n}\n\nbool read_file_bytes(const std::wstring& path, std::string& out) {\n    HANDLE h = CreateFileW(win_long_path(path).c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,\n                           OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);\n    if (h == INVALID_HANDLE_VALUE) return false;\n    LARGE_INTEGER sz{};\n    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || sz.QuadPart > 64 * 1024 * 1024) {\n        CloseHandle(h);\n        return false;\n    }\n    out.resize(static_cast<size_t>(sz.QuadPart));\n    DWORD total = 0;\n    while (total < out.size()) {\n        DWORD chunk = 0;\n        if (!ReadFile(h, out.data() + total, static_cast<DWORD>(out.size() - total), &chunk, nullptr) || chunk == 0) {\n            CloseHandle(h);\n            return false;\n        }\n        total += chunk;\n    }\n    CloseHandle(h);\n    return true;\n}\n\nbool write_file_atomic(const std::wstring& dest_path, const char* data, size_t size) {\n    if (!ensure_parent_dirs(dest_path)) return false;\n    std::wstring tmp = dest_path + L".tmp." + std::to_wstring(GetCurrentProcessId());\n    HANDLE h = CreateFileW(win_long_path(tmp).c_str(), GENERIC_WRITE, 0, nullptr,\n                           CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);\n    if (h == INVALID_HANDLE_VALUE) return false;\n    size_t written_total = 0;\n    while (written_total < size) {\n        DWORD chunk = 0;\n        DWORD to_write = static_cast<DWORD>(size - written_total);\n        if (!WriteFile(h, data + written_total, to_write, &chunk, nullptr)) {\n            CloseHandle(h);\n            DeleteFileW(win_long_path(tmp).c_str());\n            return false;\n        }\n        written_total += chunk;\n    }\n    CloseHandle(h);\n    if (!MoveFileExW(win_long_path(tmp).c_str(), win_long_path(dest_path).c_str(),\n                     MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {\n        DeleteFileW(win_long_path(tmp).c_str());\n        return false;\n    }\n    return true;\n}\n\nbool copy_file_atomic(const std::wstring& src_path, const std::wstring& dest_path) {\n    if (!ensure_parent_dirs(dest_path)) return false;\n    std::wstring tmp = dest_path + L".tmp." + std::to_wstring(GetCurrentProcessId());\n    if (!CopyFileW(win_long_path(src_path).c_str(), win_long_path(tmp).c_str(), FALSE)) {\n        return false;\n    }\n    if (!MoveFileExW(win_long_path(tmp).c_str(), win_long_path(dest_path).c_str(),\n                     MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {\n        DeleteFileW(win_long_path(tmp).c_str());\n        return false;\n    }\n    return true;\n}\n\nstd::wstring quote_arg(const std::wstring& arg) {\n    if (arg.empty()) return L"\\"\\"";\n    if (arg.find_first_of(L" \\t\\n\\v\\"") == std::wstring::npos) return arg;\n    std::wstring out = L"\\"";\n    size_t bs = 0;\n    for (wchar_t ch : arg) {\n        if (ch == L\'\\\\\') {\n            ++bs;\n        } else if (ch == L\'"\') {\n            out.append(bs * 2 + 1, L\'\\\\\');\n            out.push_back(L\'"\');\n            bs = 0;\n        } else {\n            out.append(bs, L\'\\\\\');\n            out.push_back(ch);\n            bs = 0;\n        }\n    }\n    out.append(bs * 2, L\'\\\\\');\n    out.push_back(L\'"\');\n    return out;\n}\n\nint run_process_w(const std::wstring& exe, const std::vector<std::wstring>& args, const std::wstring& cwd) {\n    std::wstring cmd = quote_arg(exe);\n    for (const auto& a : args) {\n        cmd.push_back(L\' \');\n        cmd += quote_arg(a);\n    }\n    STARTUPINFOW si{};\n    si.cb = sizeof(si);\n    PROCESS_INFORMATION pi{};\n    std::vector<wchar_t> mutable_cmd(cmd.begin(), cmd.end());\n    mutable_cmd.push_back(L\'\\0\');\n    BOOL ok = CreateProcessW(\n        exe.c_str(),\n        mutable_cmd.data(),\n        nullptr,\n        nullptr,\n        TRUE,\n        0,\n        nullptr,\n        cwd.empty() ? nullptr : cwd.c_str(),\n        &si,\n        &pi\n    );\n    if (!ok) {\n        std::fwprintf(stderr, L"nasm_unicode_shim: failed to launch NASM (Win32 error %lu)\\n", GetLastError());\n        return 1;\n    }\n    WaitForSingleObject(pi.hProcess, INFINITE);\n    DWORD exit_code = 1;\n    GetExitCodeProcess(pi.hProcess, &exit_code);\n    CloseHandle(pi.hThread);\n    CloseHandle(pi.hProcess);\n    return static_cast<int>(exit_code);\n}\n\nstd::string escape_depfile_path(const std::string& p) {\n    std::string out;\n    out.reserve(p.size() + 8);\n    for (char c : p) {\n        if (c == \' \') {\n            out += "\\\\ ";\n        } else if (c == \'$\') {\n            out += "$$";\n        } else {\n            out.push_back(c);\n        }\n    }\n    return out;\n}\n\nvoid replace_all(std::string& text, const std::string& from, const std::string& to) {\n    if (from.empty()) return;\n    size_t pos = 0;\n    while ((pos = text.find(from, pos)) != std::string::npos) {\n        text.replace(pos, from.size(), to);\n        pos += to.size();\n    }\n}\n\nstruct ShimConfig {\n    std::wstring real_nasm;\n    std::wstring work_root;\n    // (ascii_staged_dir, original_unicode_dir)\n    std::vector<std::pair<std::wstring, std::wstring>> dir_maps;\n};\n\nbool load_config(const std::wstring& exe_path, ShimConfig& cfg) {\n    size_t slash = exe_path.find_last_of(L"\\\\/");\n    std::wstring dir = (slash == std::wstring::npos) ? L"." : exe_path.substr(0, slash);\n    std::wstring cfg_path = dir + L"\\\\nasm_shim.cfg";\n    std::string raw;\n    if (!read_file_bytes(cfg_path, raw)) return false;\n    size_t start = 0;\n    while (start < raw.size()) {\n        size_t end = raw.find(\'\\n\', start);\n        if (end == std::string::npos) end = raw.size();\n        std::string line = raw.substr(start, end - start);\n        if (!line.empty() && line.back() == \'\\r\') line.pop_back();\n        start = end + 1;\n        if (line.rfind("nasm=", 0) == 0) {\n            cfg.real_nasm = utf8_to_wide(line.substr(5));\n        } else if (line.rfind("work=", 0) == 0) {\n            cfg.work_root = utf8_to_wide(line.substr(5));\n        } else if (line.rfind("map=", 0) == 0) {\n            std::string body = line.substr(4);\n            size_t bar = body.find(\'|\');\n            if (bar != std::string::npos) {\n                cfg.dir_maps.emplace_back(utf8_to_wide(body.substr(0, bar)), utf8_to_wide(body.substr(bar + 1)));\n            }\n        }\n    }\n    return !cfg.real_nasm.empty() && !cfg.work_root.empty();\n}\n\nbool validate_x64_coff(const std::wstring& obj_path) {\n    std::string bytes;\n    if (!read_file_bytes(obj_path, bytes)) return false;\n    if (bytes.size() < 20) return false;\n    unsigned char b0 = static_cast<unsigned char>(bytes[0]);\n    unsigned char b1 = static_cast<unsigned char>(bytes[1]);\n    return (b0 == 0x64 && b1 == 0x86);\n}\n\n}  // namespace\n\nint wmain(int argc, wchar_t** argv) {\n    wchar_t self_buf[32768];\n    DWORD self_len = GetModuleFileNameW(nullptr, self_buf, 32768);\n    if (self_len == 0 || self_len >= 32768) {\n        std::fwprintf(stderr, L"nasm_unicode_shim: unable to determine shim path\\n");\n        return 1;\n    }\n    ShimConfig cfg;\n    if (!load_config(std::wstring(self_buf, self_len), cfg)) {\n        std::fwprintf(stderr, L"nasm_unicode_shim: missing or invalid nasm_shim.cfg\\n");\n        return 1;\n    }\n\n    // Simple passthrough for -v / --version / -h / --help\n    if (argc == 2 && (wcscmp(argv[1], L"-v") == 0 || wcscmp(argv[1], L"--version") == 0 ||\n                      wcscmp(argv[1], L"-h") == 0 || wcscmp(argv[1], L"--help") == 0)) {\n        return run_process_w(cfg.real_nasm, {argv[1]}, L"");\n    }\n\n    // Create unique per-invocation ASCII-safe scratch dir for concurrent Ninja safety.\n    std::wstring job_dir = normalize_slashes(cfg.work_root, L\'\\\\\') + L"\\\\job_" +\n                           std::to_wstring(GetCurrentProcessId()) + L"_" +\n                           std::to_wstring(GetTickCount64());\n    if (!ensure_parent_dirs(job_dir + L"\\\\sentinel")) {\n        std::fwprintf(stderr, L"nasm_unicode_shim: failed to create ASCII-safe job directory\\n");\n        return 1;\n    }\n\n    std::vector<std::wstring> nasm_args;\n    std::wstring real_out_obj;\n    std::wstring real_dep_file;\n    std::wstring real_mq_target;\n    std::wstring real_input_asm;\n    std::wstring staged_out_obj = job_dir + L"\\\\out.obj";\n    std::wstring staged_dep_file = job_dir + L"\\\\out.d";\n    std::wstring staged_input_asm;\n    std::vector<std::pair<std::wstring, std::wstring>> active_inc_maps = cfg.dir_maps;\n    int inc_counter = 0;\n\n    auto resolve_include_dir = [&](const std::wstring& raw_dir) -> std::wstring {\n        if (is_pure_ascii_short(raw_dir)) return raw_dir;\n        std::wstring folded = lowercase_ascii_fold(raw_dir);\n        for (const auto& kv : active_inc_maps) {\n            if (lowercase_ascii_fold(kv.second) == folded) {\n                return kv.first + L"\\\\";\n            }\n        }\n        std::wstring staged_inc = job_dir + L"\\\\inc_" + std::to_wstring(inc_counter++);\n        if (!copy_asm_tree(raw_dir, staged_inc)) {\n            return L"";\n        }\n        active_inc_maps.emplace_back(staged_inc, normalize_slashes(raw_dir, L\'\\\\\'));\n        return staged_inc + L"\\\\";\n    };\n\n    for (int i = 1; i < argc; ++i) {\n        std::wstring a = argv[i];\n        if (a == L"-o" && i + 1 < argc) {\n            real_out_obj = argv[++i];\n            nasm_args.push_back(L"-o");\n            nasm_args.push_back(staged_out_obj);\n        } else if ((a == L"-MF" || a == L"-MD") && i + 1 < argc) {\n            real_dep_file = argv[++i];\n            nasm_args.push_back(a);\n            nasm_args.push_back(staged_dep_file);\n        } else if (a == L"-MQ" && i + 1 < argc) {\n            real_mq_target = argv[++i];\n            nasm_args.push_back(L"-MQ");\n            nasm_args.push_back(L"__OUROBOROS_DEP_TARGET__");\n        } else if (a == L"-I" && i + 1 < argc) {\n            std::wstring inc = argv[++i];\n            std::wstring mapped = resolve_include_dir(inc);\n            if (mapped.empty()) {\n                std::fwprintf(stderr, L"nasm_unicode_shim: unable to stage include directory\\n");\n                remove_dir_recursive(job_dir);\n                return 1;\n            }\n            nasm_args.push_back(L"-I");\n            nasm_args.push_back(mapped);\n        } else if (a.size() > 2 && a.rfind(L"-I", 0) == 0) {\n            std::wstring inc = a.substr(2);\n            std::wstring mapped = resolve_include_dir(inc);\n            if (mapped.empty()) {\n                std::fwprintf(stderr, L"nasm_unicode_shim: unable to stage include directory\\n");\n                remove_dir_recursive(job_dir);\n                return 1;\n            }\n            nasm_args.push_back(L"-I" + mapped);\n        } else if (a == L"-f" || a == L"-D" || a == L"-U" || a == L"-P" || a == L"-p" || a == L"-MT") {\n            nasm_args.push_back(a);\n            if (i + 1 < argc) nasm_args.push_back(argv[++i]);\n        } else if (!a.empty() && a[0] != L\'-\' && real_input_asm.empty()) {\n            real_input_asm = a;\n            if (is_pure_ascii_short(a)) {\n                staged_input_asm = a;\n            } else {\n                size_t slash = a.find_last_of(L"\\\\/");\n                std::wstring base = (slash == std::wstring::npos) ? L"in.asm" : a.substr(slash + 1);\n                if (!is_pure_ascii_short(base, 80)) base = L"in.asm";\n                staged_input_asm = job_dir + L"\\\\" + base;\n                if (!CopyFileW(win_long_path(a).c_str(), win_long_path(staged_input_asm).c_str(), FALSE)) {\n                    std::fwprintf(stderr, L"nasm_unicode_shim: unable to stage input assembly file\\n");\n                    remove_dir_recursive(job_dir);\n                    return 1;\n                }\n            }\n            nasm_args.push_back(staged_input_asm);\n        } else {\n            nasm_args.push_back(a);\n        }\n    }\n\n    int rc = run_process_w(cfg.real_nasm, nasm_args, job_dir);\n    if (rc != 0) {\n        remove_dir_recursive(job_dir);\n        return rc;\n    }\n\n    if (!real_out_obj.empty()) {\n        if (!validate_x64_coff(staged_out_obj)) {\n            std::fwprintf(stderr, L"nasm_unicode_shim: NASM exited 0 but did not produce a valid x86-64 COFF object\\n");\n            remove_dir_recursive(job_dir);\n            return 1;\n        }\n        if (!copy_file_atomic(staged_out_obj, real_out_obj)) {\n            std::fwprintf(stderr, L"nasm_unicode_shim: unable to publish assembled object to target path (Win32 error %lu)\\n", GetLastError());\n            remove_dir_recursive(job_dir);\n            return 1;\n        }\n    }\n\n    if (!real_dep_file.empty()) {\n        std::string dep_text;\n        if (read_file_bytes(staged_dep_file, dep_text)) {\n            if (!real_mq_target.empty()) {\n                std::string mq_utf8 = escape_depfile_path(wide_to_utf8(normalize_slashes(real_mq_target, L\'/\')));\n                replace_all(dep_text, "__OUROBOROS_DEP_TARGET__", mq_utf8);\n            }\n            if (!staged_input_asm.empty() && staged_input_asm != real_input_asm) {\n                std::string real_in_u8 = escape_depfile_path(wide_to_utf8(normalize_slashes(real_input_asm, L\'/\')));\n                replace_all(dep_text, wide_to_utf8(normalize_slashes(staged_input_asm, L\'\\\\\')), real_in_u8);\n                replace_all(dep_text, wide_to_utf8(normalize_slashes(staged_input_asm, L\'/\')), real_in_u8);\n            }\n            for (const auto& kv : active_inc_maps) {\n                std::string real_dir_u8 = escape_depfile_path(wide_to_utf8(normalize_slashes(kv.second, L\'/\')));\n                replace_all(dep_text, wide_to_utf8(normalize_slashes(kv.first, L\'\\\\\')), real_dir_u8);\n                replace_all(dep_text, wide_to_utf8(normalize_slashes(kv.first, L\'/\')), real_dir_u8);\n            }\n            if (!write_file_atomic(real_dep_file, dep_text.data(), dep_text.size())) {\n                std::fwprintf(stderr, L"nasm_unicode_shim: unable to publish depfile (Win32 error %lu)\\n", GetLastError());\n                remove_dir_recursive(job_dir);\n                return 1;\n            }\n        }\n    }\n\n    remove_dir_recursive(job_dir);\n    return 0;\n}\n'
