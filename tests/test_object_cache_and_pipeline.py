"""Failure-injection and synthetic end-to-end integration tests for the Ouroboros build pipeline."""
from __future__ import annotations

import ctypes
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "scripts"))

import backend
import build_inputs
import build_lifted_r3 as builder
import clean_install
import lift_profile

MODULE_SHARD_COUNTS = {
    "main-lift": 64,
    "sdk-lift": 16,
    "subsdk0-lift": 16,
    "subsdk1-lift": 16,
    "subsdk2-lift": 16,
    "subsdk3-lift": 23,
    "rtld-lift": 2,
}


def valid_x64_coff_bytes(payload: bytes = b"\xc3\x90\x90\x90") -> bytes:
    """Build a minimal structurally valid x86-64 COFF object (1 .text section + 1 symbol)."""
    sec_name = b".text\x00\x00\x00"
    header_size = 20 + 40
    raw_ptr = header_size
    sym_ptr = raw_ptr + len(payload)
    file_hdr = struct.pack("<HHIIIHH", 0x8664, 1, 0, sym_ptr, 1, 0, 0)
    sec_hdr = struct.pack(
        "<8sIIIIIIHHI",
        sec_name,
        0,
        0,
        len(payload),
        raw_ptr,
        0,
        0,
        0,
        0,
        0x60500020,
    )
    symbol = struct.pack("<8sIHHBB", b"synthfn\x00", 0, 1, 0x20, 2, 0)
    strtab = struct.pack("<I", 4)
    return file_hdr + sec_hdr + payload + symbol + strtab


def build_synthetic_nso(path: Path) -> None:
    """Create a minimal valid Switch NSO0 executable (ARM64 `mov w0, #42; ret`) for real nxrecomp lifting."""
    text = bytearray(0x100)
    # b +0x20 (skip MOD0 pointer slot at +4), MOD0 offset=0x200
    struct.pack_into("<II", text, 0, 0x14000008, 0x200)
    # mov w0, #42 ; ret at offset 0x20
    struct.pack_into("<II", text, 0x20, 0x52800540, 0xD65F03C0)

    symtab_rel = 0
    strtab_rel = 48  # 2 * 24-byte Elf64_Sym
    strtab = b"\x00synth_fn\x00"
    eh_rel = 0x60
    ro = bytearray(eh_rel + 16)
    # Sym 1: global FUNC synth_fn at vaddr=0x20, size=8
    struct.pack_into("<IBBHQQ", ro, 24, 1, (1 << 4) | 2, 0, 1, 0x20, 8)
    # Minimal .eh_frame_hdr at vaddr=0x160: version=1, ptr=0x1b, count=0x03, table=0x3b, count=0
    ro[eh_rel:eh_rel + 12] = b"\x01\x1b\x03\x3b" + struct.pack("<iI", 8, 0)

    data = bytearray(0x100)
    # MOD0 at vaddr=0x200 -> dyn_off=+0x20 (0x220), bss_s=0x300, bss_e=0x310, eh_s=-0xA0 (0x160), eh_e=-0x9C (0x164)
    struct.pack_into("<4siiiiii", data, 0, b"MOD0", 0x20, 0x100, 0x110, -0xA0, -0x9C, 0)
    # .dynamic at offset 0x20 (vaddr 0x220)
    dyn_entries = [
        (5, 0x100 + strtab_rel),   # DT_STRTAB
        (6, 0x100 + symtab_rel),   # DT_SYMTAB
        (10, len(strtab)),         # DT_STRSZ
        (0, 0),                    # DT_NULL
    ]
    for idx, (tag, val) in enumerate(dyn_entries):
        struct.pack_into("<qQ", data, 0x20 + idx * 16, tag, val)

    hdr = bytearray(0x100)
    hdr[0:4] = b"NSO0"
    off_t = 0x100
    off_r = off_t + len(text)
    off_d = off_r + len(ro)
    struct.pack_into("<III", hdr, 0x10, off_t, 0x0, len(text))
    struct.pack_into("<III", hdr, 0x20, off_r, 0x100, len(ro))
    struct.pack_into("<III", hdr, 0x30, off_d, 0x200, len(data))
    struct.pack_into("<I", hdr, 0x3C, 0x10)
    hdr[0x40:0x60] = b"\xab" * 32
    struct.pack_into("<III", hdr, 0x60, len(text), len(ro), len(data))
    hdr[0xA0:0xC0] = hashlib.sha256(text).digest()
    hdr[0xC0:0xE0] = hashlib.sha256(ro).digest()
    hdr[0xE0:0x100] = hashlib.sha256(data).digest()
    path.write_bytes(bytes(hdr) + bytes(text) + bytes(ro) + bytes(data))


def create_153_shards(lift_root: Path) -> Path:
    for mod, count in MODULE_SHARD_COUNTS.items():
        mdir = lift_root / mod
        mdir.mkdir(parents=True, exist_ok=True)
        (mdir / "funcs.h").write_text("#pragma once\nint shared_decl();\n", encoding="utf-8")
        for i in range(count):
            (mdir / f"c_{i:03d}.cpp").write_text(
                f'#include "funcs.h"\nint fn_{mod.replace("-", "_")}_{i}() {{ return {i}; }}\n',
                encoding="utf-8",
            )
    return lift_root


def write_mock_compiler(root: Path, calls_dir: Path, state_file: Path, *, py_exe: str | None = None) -> Path:
    calls_dir.mkdir(parents=True, exist_ok=True)
    py = py_exe or sys.executable
    script = root / "mock_clang_cl.py"
    script.write_text(f'''import hashlib, json, pathlib, struct, sys, uuid

def coff(payload):
    hdr_sz = 60
    f = struct.pack("<HHIIIHH", 0x8664, 1, 0, hdr_sz + len(payload), 1, 0, 0)
    s = struct.pack("<8sIIIIIIHHI", b".text\\x00\\x00\\x00", 0, 0, len(payload), hdr_sz, 0, 0, 0, 0, 0x60500020)
    sym = struct.pack("<8sIHHBB", b"fn\\x00\\x00\\x00\\x00\\x00\\x00", 0, 1, 0x20, 2, 0)
    return f + s + payload + sym + struct.pack("<I", 4)

state = json.loads(pathlib.Path({str(state_file)!r}).read_text(encoding="utf-8"))
if "--version" in sys.argv:
    print(state.get("version", "clang version 19.1.7 (mock)"))
    sys.exit(0)

fo = [a[3:] for a in sys.argv if a.startswith("/Fo")][0]
src = pathlib.Path(sys.argv[-1])
rel = f"{{src.parent.name}}/{{src.name}}"
(pathlib.Path({str(calls_dir)!r}) / f"{{uuid.uuid4().hex}}.call").write_text(rel + "\\n", encoding="utf-8")

mode = state.get("modes", {{}}).get(rel, state.get("default", "ok"))
if mode == "fail_no_output":
    sys.stderr.write(f"error: fatal error on {{rel}} (simulated without output) UNIQUE_DIAG_MARKER_XYZ\\n")
    sys.exit(1)
if mode == "fail_partial":
    pathlib.Path(fo).write_bytes(b"PARTIAL_INCOMPLETE_NONEMPTY")
    sys.stderr.write(f"error: simulated crash mid-write on {{rel}}\\n")
    sys.exit(1)
if mode == "crash_signal":
    pathlib.Path(fo).write_bytes(b"CRASHED_TMP")
    sys.stderr.write("LLVM ERROR: simulated access violation (-1073741819)\\n")
    sys.exit(-1073741819)
if mode == "bad_coff":
    pathlib.Path(fo).write_bytes(b"NOT_A_VALID_COFF_OBJECT")
    sys.exit(0)
if mode == "empty_zero_exit":
    pathlib.Path(fo).write_bytes(b"")
    sys.exit(0)

digest_b = hashlib.sha256(src.read_bytes()).digest()
pathlib.Path(fo).write_bytes(coff(digest_b + state.get("salt", "").encode("utf-8")))
''', encoding="utf-8")
    cmd = root / "mock_clang_cl.cmd"
    cmd.write_text(f'@echo off\r\n"{py}" -B "{script}" %*\r\n', encoding="utf-8")
    return cmd


def inproc_mock_run(calls: list[str], state: dict, lock: threading.Lock):
    """Fast deterministic in-process mock for subprocess.run during non-IPC failure-injection tests."""
    real_run = subprocess.run

    def _run(cmd, *args, **kwargs):
        if isinstance(cmd, (list, tuple)) and cmd and "mock_clang" in str(cmd[0]).lower():
            if "--version" in cmd:
                return subprocess.CompletedProcess(cmd, 0, f"{state.get('version', 'clang version 19.1.7')}\n", "")
            fo = [str(a)[3:] for a in cmd if str(a).startswith("/Fo")][0]
            src = Path(cmd[-1])
            rel = f"{src.parent.name}/{src.name}"
            with lock:
                calls.append(rel)
            mode = state.get("modes", {}).get(rel, state.get("default", "ok"))
            if mode == "fail_no_output":
                return subprocess.CompletedProcess(cmd, 1, b"", f"error: fatal error on {rel} UNIQUE_DIAG_MARKER_XYZ\n".encode())
            if mode == "fail_partial":
                Path(fo).write_bytes(b"PARTIAL_INCOMPLETE_NONEMPTY")
                return subprocess.CompletedProcess(cmd, 1, b"", f"error: crash mid-write on {rel}\n".encode())
            if mode == "crash_signal":
                Path(fo).write_bytes(b"CRASHED_TMP")
                return subprocess.CompletedProcess(cmd, -1073741819, b"", b"LLVM ERROR: simulated access violation (-1073741819)\n")
            if mode == "bad_coff":
                Path(fo).write_bytes(b"NOT_A_VALID_COFF_OBJECT")
                return subprocess.CompletedProcess(cmd, 0, b"", b"")
            if mode == "empty_zero_exit":
                Path(fo).write_bytes(b"")
                return subprocess.CompletedProcess(cmd, 0, b"", b"")
            digest_b = hashlib.sha256(src.read_bytes()).digest()
            Path(fo).write_bytes(valid_x64_coff_bytes(digest_b + state.get("salt", "").encode("utf-8")))
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        return real_run(cmd, *args, **kwargs)

    return _run


class ObjectCacheFailureInjectionTests(unittest.TestCase):
    """Comprehensive failure-injection tests covering Section 10 requirements."""

    def _run_builder(self, root: Path, mock_cc: Path, inc: Path, lift: Path, out: Path, *extra: str):
        cmd = [
            sys.executable, "-B", str(ROOT / "scripts/build_lifted_r3.py"),
            "--clang-cl", str(mock_cc),
            "--recomp-include", str(inc),
            "--lift-root", str(lift),
            "--out", str(out),
            "--jobs", "2",
            "--all",
            "--opt", "/O1",
            "--march", "x86-64-v3",
            "--lifter-revision", "80620fe41f735471f03b67b99972a6233fe43557",
            *extra,
        ]
        return subprocess.run(cmd, capture_output=True, text=True, check=False)

    def _run_inproc(self, calls: list[str], state: dict, mock_cc: Path, inc: Path, lift: Path, out: Path,
                    opt: str = "/O1", march: str = "x86-64-v3", *extra: str) -> int:
        lock = threading.Lock()
        old_argv = sys.argv
        try:
            sys.argv = [
                "build_lifted_r3.py", "--clang-cl", str(mock_cc), "--recomp-include", str(inc),
                "--lift-root", str(lift), "--out", str(out), "--jobs", "2", "--all",
                "--opt", opt, "--march", march,
                "--lifter-revision", "80620fe41f735471f03b67b99972a6233fe43557", *extra,
            ]
            with mock.patch.object(builder.subprocess, "run", side_effect=inproc_mock_run(calls, state, lock)):
                return builder.main()
        finally:
            sys.argv = old_argv

    def _setup_fixture(self, td: str):
        root = Path(td)
        lift = create_153_shards(root / "lift")
        inc = root / "inc"
        inc.mkdir()
        (inc / "runtime.h").write_text("#pragma once\n#define NX 1\n", encoding="utf-8")
        out = root / "objects"
        calls = root / "calls_dir"
        state = root / "mock_state.json"
        state.write_text(json.dumps({"modes": {}, "version": "clang version 19.1.7"}), encoding="utf-8")
        mock_cc = write_mock_compiler(root, calls, state)
        return root, lift, inc, out, calls, state, mock_cc

    def test_01_seven_object_partial_failure_repro_and_recovery(self):
        seven_bad = {
            "main-lift/c_000.cpp": "fail_partial",
            "main-lift/c_001.cpp": "fail_partial",
            "main-lift/c_002.cpp": "fail_partial",
            "sdk-lift/c_000.cpp": "fail_partial",
            "subsdk0-lift/c_000.cpp": "fail_partial",
            "subsdk1-lift/c_000.cpp": "fail_partial",
            "rtld-lift/c_000.cpp": "fail_partial",
        }
        with tempfile.TemporaryDirectory() as td:
            root, lift, inc, out, calls, state, mock_cc = self._setup_fixture(td)
            state.write_text(json.dumps({"modes": seven_bad, "version": "clang version 19.1.7"}), encoding="utf-8")

            r1 = self._run_builder(root, mock_cc, inc, lift, out)
            self.assertNotEqual(r1.returncode, 0)
            self.assertEqual(len(list(calls.glob("*.call"))), 153)
            self.assertFalse((out / "build_manifest.json").exists())
            for rel in seven_bad:
                mod, cpp = rel.split("/")
                self.assertFalse((out / mod / f"{cpp}.obj").exists(), f"partial failed output leaked to {rel}")
                self.assertFalse((out / mod / f"{cpp}.obj.receipt.json").exists())
                self.assertTrue((out / "logs" / f"{mod}_{Path(cpp).stem}.log").is_file())
            failures = json.loads((out / "build_failures.json").read_text(encoding="utf-8"))
            self.assertEqual(failures["failed_count"], 7)

            # Re-run WITHOUT fixing failures: must retry all 7 and MUST NOT return 0!
            for f in calls.glob("*.call"):
                f.unlink()
            r_retry_fail = self._run_builder(root, mock_cc, inc, lift, out)
            self.assertNotEqual(r_retry_fail.returncode, 0)
            self.assertEqual(len(list(calls.glob("*.call"))), 7)
            self.assertFalse((out / "build_manifest.json").exists())

            # Fix the 7 failures and resume: compiles ONLY those 7 and succeeds with 153/153 verified.
            for f in calls.glob("*.call"):
                f.unlink()
            state.write_text(json.dumps({"modes": {}, "version": "clang version 19.1.7"}), encoding="utf-8")
            r2 = self._run_builder(root, mock_cc, inc, lift, out)
            self.assertEqual(r2.returncode, 0, msg=r2.stdout + r2.stderr)
            self.assertEqual(len(list(calls.glob("*.call"))), 7)
            bm = json.loads((out / "build_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(bm["verified_objects"], 153)
            self.assertEqual(bm["reused_shards"], 146)
            self.assertEqual(bm["compiled_shards"], 7)

    def test_02_nonzero_without_output_and_untruncated_diagnostics(self):
        with tempfile.TemporaryDirectory() as td:
            root, lift, inc, out, _, _, mock_cc = self._setup_fixture(td)
            calls: list[str] = []
            state = {"modes": {"main-lift/c_005.cpp": "fail_no_output"}, "version": "clang version 19.1.7"}
            rc = self._run_inproc(calls, state, mock_cc, inc, lift, out)
            self.assertNotEqual(rc, 0)
            log_file = out / "logs/main-lift_c_005.log"
            self.assertTrue(log_file.is_file())
            txt = log_file.read_text(encoding="utf-8")
            self.assertIn("UNIQUE_DIAG_MARKER_XYZ", txt)
            self.assertIn("Command:", txt)
            self.assertIn("Working Directory:", txt)
            self.assertIn("Exit Code: 1", txt)
            self.assertIn("Free Disk Space:", txt)

    def test_03_crash_bad_coff_and_zero_byte_outputs_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root, lift, inc, out, _, _, mock_cc = self._setup_fixture(td)
            modes = {
                "main-lift/c_000.cpp": "crash_signal",
                "sdk-lift/c_000.cpp": "bad_coff",
                "rtld-lift/c_000.cpp": "empty_zero_exit",
            }
            calls: list[str] = []
            rc = self._run_inproc(calls, {"modes": modes, "version": "clang version 19.1.7"}, mock_cc, inc, lift, out)
            self.assertNotEqual(rc, 0)
            for rel in modes:
                mod, cpp = rel.split("/")
                self.assertFalse((out / mod / f"{cpp}.obj").exists())
            self.assertFalse((out / "build_manifest.json").exists())

    def test_04_truncation_corruption_and_unreceipted_object_invalidated(self):
        with tempfile.TemporaryDirectory() as td:
            root, lift, inc, out, _, _, mock_cc = self._setup_fixture(td)
            calls: list[str] = []
            state = {"modes": {}, "version": "clang version 19.1.7"}
            self.assertEqual(self._run_inproc(calls, state, mock_cc, inc, lift, out), 0)

            (out / "main-lift/c_003.cpp.obj").write_bytes(b"\x64\x86\x01")
            target = out / "sdk-lift/c_001.cpp.obj"
            raw = bytearray(target.read_bytes())
            raw[62] ^= 0xFF
            target.write_bytes(bytes(raw))
            (out / "rtld-lift/c_000.cpp.obj.receipt.json").unlink()

            calls.clear()
            self.assertEqual(self._run_inproc(calls, state, mock_cc, inc, lift, out), 0)
            self.assertEqual(set(calls), {"main-lift/c_003.cpp", "sdk-lift/c_001.cpp", "rtld-lift/c_000.cpp"})

    def test_05_compiler_version_flags_source_and_header_invalidation(self):
        with tempfile.TemporaryDirectory() as td:
            root, lift, inc, out, _, _, mock_cc = self._setup_fixture(td)
            calls: list[str] = []
            state = {"modes": {}, "version": "clang version 19.1.7"}
            self.assertEqual(self._run_inproc(calls, state, mock_cc, inc, lift, out), 0)

            calls.clear()
            (lift / "subsdk2-lift/c_004.cpp").write_text("int changed() { return 999; }\n", encoding="utf-8")
            self.assertEqual(self._run_inproc(calls, state, mock_cc, inc, lift, out), 0)
            self.assertEqual(calls, ["subsdk2-lift/c_004.cpp"])

            calls.clear()
            (lift / "sdk-lift/funcs.h").write_text("#pragma once\nint sdk_new();\n", encoding="utf-8")
            self.assertEqual(self._run_inproc(calls, state, mock_cc, inc, lift, out), 0)
            self.assertEqual(len(calls), 16)
            self.assertTrue(all(line.startswith("sdk-lift/") for line in calls))

            calls.clear()
            (inc / "runtime.h").write_text("#pragma once\n#define NX 2\n", encoding="utf-8")
            self.assertEqual(self._run_inproc(calls, state, mock_cc, inc, lift, out), 0)
            self.assertEqual(len(calls), 153)

            calls.clear()
            self.assertEqual(self._run_inproc(calls, state, mock_cc, inc, lift, out, "/O2", "cometlake"), 0)
            self.assertEqual(len(calls), 153)

            calls.clear()
            state["version"] = "clang version 20.0.0"
            self.assertEqual(self._run_inproc(calls, state, mock_cc, inc, lift, out, "/O2", "cometlake"), 0)
            self.assertEqual(len(calls), 153)

    def test_06_profile_migration_and_checkpoint_resume_without_crash(self):
        with tempfile.TemporaryDirectory() as td:
            root, lift, inc, out, calls, state, mock_cc = self._setup_fixture(td)
            cpu = root / "cpu"
            cpu_gen = create_153_shards(cpu / "generated")
            exefs = root / "exefs"
            exefs.mkdir()
            mods = []
            for idx, (m, _) in enumerate(MODULE_SHARD_COUNTS.items()):
                name = m.replace("-lift", "")
                p = exefs / name
                p.write_bytes(f"mod-{name}".encode())
                h = hashlib.sha256(p.read_bytes()).hexdigest()
                mods.append({"name": name, "index": idx, "base": 0x10000000 + idx * 0x1000000, "sha256": h})
                gdir = cpu_gen / m
                files = sorted(gdir.glob("*.cpp")) + [gdir / "funcs.h"]
                manifest = {
                    "module": name,
                    "module_sha256": h,
                    "nxrecomp_commit": build_inputs.LIFTER,
                    "files": {f.name: lift_profile.hash_file(f) for f in files},
                }
                (gdir / "generated-files.json").write_text(json.dumps(manifest), encoding="utf-8")

            old_profile = {
                "modules": mods,
                "nxrecomp_commit": build_inputs.LIFTER,
                "generator_sha256": "0" * 64,  # simulates launcher update changing generator hash
            }
            (cpu / "profile.json").write_text(json.dumps(old_profile), encoding="utf-8")
            calls_list: list[str] = []
            self.assertEqual(self._run_inproc(calls_list, {"modes": {}, "version": "clang version 19.1.7"}, mock_cc, inc, cpu_gen, cpu / "objects"), 0)

            fake_backend = root / "fake_backend"
            (fake_backend / "nxrecomp").mkdir(parents=True)
            (fake_backend / "nxrecomp/__main__.py").write_text("", encoding="utf-8")
            (fake_backend / "include").mkdir()
            (fake_backend / "include/h.h").write_text("//", encoding="utf-8")
            calls_list.clear()
            lock = threading.Lock()
            state_map = {"modes": {}, "version": "clang version 19.1.7"}
            with mock.patch.object(build_inputs, "plan", return_value={"modules": mods}), \
                 mock.patch.object(build_inputs, "tool_commit", return_value=build_inputs.LIFTER), \
                 mock.patch.object(lift_profile, "tool_commit", return_value=build_inputs.LIFTER), \
                 mock.patch.object(builder.subprocess, "run", side_effect=inproc_mock_run(calls_list, state_map, lock)):
                def _run_build_inputs_inproc(cmd, check=True, **kwargs):
                    if isinstance(cmd, (list, tuple)) and any("build_lifted_r3.py" in str(c) for c in cmd):
                        return subprocess.CompletedProcess(cmd, self._run_inproc(calls_list, state_map, mock_cc, inc, cpu_gen, cpu / "objects"), b"", b"")
                    return subprocess.run(cmd, check=check, **kwargs)
                with mock.patch.object(build_inputs.subprocess, "run", side_effect=_run_build_inputs_inproc):
                    build_inputs.build(exefs, fake_backend, cpu, mock_cc, 2)
            self.assertEqual(calls_list, [])
            updated = json.loads((cpu / "profile.json").read_text(encoding="utf-8"))
            self.assertNotEqual(updated["generator_sha256"], "0" * 64)

    def test_07_unicode_and_spaced_paths_plus_insufficient_storage_and_low_mem(self):
        with tempfile.TemporaryDirectory(prefix="xc3 Ação 日本語 ") as td:
            root, lift, inc, out, _, _, mock_cc = self._setup_fixture(td)
            calls_list: list[str] = []
            state_map = {"modes": {}, "version": "clang version 19.1.7"}
            with mock.patch.object(builder, "memory_status_gib", return_value=(16.0, 1.1)):
                self.assertEqual(self._run_inproc(calls_list, state_map, mock_cc, inc, lift, out), 0)

            # Insufficient storage when a shard needs compiling must abort cleanly BEFORE writing corrupt files
            (out / "rtld-lift/c_000.cpp.obj").unlink()
            (out / "rtld-lift/c_000.cpp.obj.receipt.json").unlink()
            fake_usage = shutil._ntuple_diskusage(10**11, 10**11 - 1024 * 1024, 1024 * 1024)
            with mock.patch.object(shutil, "disk_usage", return_value=fake_usage):
                with self.assertRaisesRegex(OSError, "Insufficient storage"):
                    self._run_inproc(calls_list, state_map, mock_cc, inc, lift, out)

    def test_08_concurrent_install_lock_and_isolated_toolchain_validation(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "dest"
            dest.mkdir()
            with clean_install.lock_directory(dest):
                with self.assertRaisesRegex(ValueError, "Another preparation is using this directory"):
                    with clean_install.lock_directory(dest):
                        pass

            # Verify Detect-HostTools rejects incomplete cached nso-reader & nxrt with clear reasons
            ps_script = str(ROOT / "launcher/provision_dependencies.ps1")
            deps = Path(td) / "deps"
            (deps / "nso-reader/recomp").mkdir(parents=True)
            (deps / "nso-reader/recomp/nso.py").write_text("# invalid no pin\n", encoding="utf-8")
            (deps / "nxrt/third_party/fefw-recomp/runtime").mkdir(parents=True)
            (deps / "nxrt/third_party/fefw-recomp/runtime/CMakeLists.txt").write_text("# unpinned\n", encoding="utf-8")
            cmd = f"""
$tokens = $null; $errs = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile('{ps_script.replace("'", "''")}', [ref]$tokens, [ref]$errs)
if ($errs.Count -gt 0) {{ throw "parse errors" }}
$RepoRoot = '{str(ROOT).replace("'", "''")}'
$BundledRoot = Join-Path '{str(Path(td)).replace("'", "''")}' 'no-bundled'
$PinnedNxrtCommit = '8f73e6044b2832d6418ec7a3a1552434c9d80c08'
$PinnedLifterCommit = '80620fe41f735471f03b67b99972a6233fe43557'
$PinnedNsoCommit = '3a3253024d68035a188cae7f6b7edd92df08d1c0'
$WinSdkDirVer = '10.0.26100.0'
foreach ($fn in $ast.EndBlock.Statements | Where-Object {{ $_ -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -in @('Find-Exe','Test-RequiredFiles','Test-RunnableTool','Test-PinnedRepoCheckout','Test-SdkLayout','Test-MsvcLayout','Find-MsvcRoot','Detect-HostTools') }}) {{
    . ([ScriptBlock]::Create($fn.Extent.Text))
}}
$res = Detect-HostTools -Root '{str(deps).replace("'", "''")}'
$res | ConvertTo-Json -Depth 4
"""
            ps_exe = shutil.which("pwsh") or shutil.which("powershell")
            r = subprocess.run([ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                               capture_output=True, text=True, timeout=25)
            self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)
            info = json.loads(r.stdout)
            self.assertFalse(info["nso_ready"])
            self.assertFalse(info["nxrt_ready"])
            rejs = " | ".join(info["rejections"])
            self.assertIn("cached nso-reader rejected", rejs)
            self.assertIn("cached nxrt rejected", rejs)

    def test_09_verify_toolchain_rejects_broken_or_missing_tools(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bad_cmd = root / "broken.cmd"
            bad_cmd.write_text("@echo off\r\nexit /b 9\r\n", encoding="utf-8")
            with self.assertRaises((ValueError, FileNotFoundError)):
                clean_install.read_toolchain(root / "nonexistent.json")
            # Build minimal synthetic descriptor where tools resolve, and confirm verify_toolchain rejects broken exe
            for d in ("lifter", "nxrt/third_party/fefw-recomp/runtime", "media/bin", "media/lib",
                      "media/include/libavcodec", "media/include/libavutil", "media/include/libswresample",
                      "media/include/vpx", "media/include/vorbis", "media/include/ogg",
                      "graphics", "nso", "vc_inc", "vc_lib", "vc_bin", "sdk_inc/um", "sdk_inc/shared",
                      "sdk_inc/ucrt", "sdk_lib/um/x64", "sdk_lib/ucrt/x64", "sdk_bin"):
                (root / d).mkdir(parents=True, exist_ok=True)
            (root / "nxrt/third_party/fefw-recomp/runtime/CMakeLists.txt").write_text("", encoding="utf-8")
            (root / "nso/nso.py").write_text("", encoding="utf-8")
            for f in ("vc_inc/vcruntime.h", "vc_inc/yvals_core.h", "vc_lib/libcmt.lib", "vc_lib/msvcprt.lib",
                      "sdk_inc/um/Windows.h", "sdk_inc/shared/winapifamily.h", "sdk_inc/ucrt/corecrt.h",
                      "sdk_lib/um/x64/kernel32.lib", "sdk_lib/ucrt/x64/ucrt.lib"):
                (root / f).write_text("", encoding="utf-8")
            for g in ("sdl3", "imgui", "vma", "zstd", "vulkan_headers", "volk"):
                (root / "graphics" / g).mkdir(exist_ok=True)
                (root / "graphics" / g / ".verified-archive").write_text("", encoding="utf-8")
            for m in (*backend.MEDIA,):
                (root / "media/bin" / m).write_bytes(b"")
            for lib in ("avcodec.lib", "avutil.lib", "swresample.lib", "vpx.lib", "vorbis.lib", "ogg.lib"):
                (root / "media/lib" / lib).write_bytes(b"")
            for inc in ("libavcodec/avcodec.h", "libavutil/avutil.h", "libswresample/swresample.h",
                        "vpx/vpx_codec.h", "vorbis/codec.h", "ogg/ogg.h"):
                (root / "media/include" / inc).write_text("", encoding="utf-8")
            for exe in ("vc_bin/link.exe", "sdk_bin/rc.exe", "sdk_bin/mt.exe",
                        "lld-link.exe", "llvm-lib.exe", "spirv_harness.exe", "spirv-val.exe",
                        "cmake.exe", "ninja.exe"):
                shutil.copyfile(bad_cmd, root / exe)
            # Pin manifests for Nxrt, Lifter, and NsoReader
            (root / "lifter/.ouroboros-pinned-commit.json").write_text(
                json.dumps({"commit": "80620fe41f735471f03b67b99972a6233fe43557", "files": {}}),
                encoding="utf-8",
            )
            (root / "nxrt/.ouroboros-pinned-commit.json").write_text(
                json.dumps({"commit": "8f73e6044b2832d6418ec7a3a1552434c9d80c08",
                            "files": {"third_party/fefw-recomp/runtime/CMakeLists.txt": clean_install.digest(root / "nxrt/third_party/fefw-recomp/runtime/CMakeLists.txt")}}),
                encoding="utf-8",
            )
            (root / "nso/.ouroboros-pinned-commit.json").write_text(
                json.dumps({"commit": "3a3253024d68035a188cae7f6b7edd92df08d1c0",
                            "files": {"nso.py": clean_install.digest(root / "nso/nso.py")}}),
                encoding="utf-8",
            )
            desc = {
                "paths": {
                    "Lifter": "lifter", "Nxrt": "nxrt", "Media": "media", "Graphics": "graphics",
                    "NsoReader": "nso", "VcInclude": "vc_inc", "VcLibrary": "vc_lib", "VcBin": "vc_bin",
                    "SdkInclude": "sdk_inc", "SdkLibrary": "sdk_lib", "SdkBin": "sdk_bin",
                    "ClangCl": "broken.cmd", "PowerShell": "broken.cmd",
                    "CMake": "cmake.exe", "Ninja": "ninja.exe",
                    "Translator": "spirv_harness.exe", "Validator": "spirv-val.exe",
                },
                "sha256": {
                    "ClangCl": clean_install.digest(root / "broken.cmd"),
                    "PowerShell": clean_install.digest(root / "broken.cmd"),
                    "CMake": clean_install.digest(root / "cmake.exe"),
                    "Ninja": clean_install.digest(root / "ninja.exe"),
                    "Translator": clean_install.digest(root / "spirv_harness.exe"),
                    "Validator": clean_install.digest(root / "spirv-val.exe"),
                },
            }
            desc_path = root / "toolchain.json"
            desc_path.write_text(json.dumps(desc), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Toolchain validation:"):
                clean_install.verify_toolchain(desc_path)


class PortablePipelineSyntheticIntegrationTest(unittest.TestCase):
    """Real end-to-end synthetic pipeline exercise (Section 9) with stripped host dev PATH."""

    @staticmethod
    def _find_packaged_and_sdk():
        pkg = Path(os.environ.get("OUROBOROS_TEST_PACKAGE", "")) if os.environ.get("OUROBOROS_TEST_PACKAGE") else ROOT
        tc = pkg / "toolchain" if (pkg / "toolchain/python/python.exe").is_file() else (ROOT / "local/portable-toolchain")
        if not (tc / "python/python.exe").is_file():
            return None
        ps_exe = shutil.which("pwsh") or shutil.which("powershell")
        deps_hint = os.environ.get("OUROBOROS_TEST_WINSDK_ROOT", str(ROOT / "local/test-winsdk-cache"))
        r = subprocess.run(
            [ps_exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(ROOT / "launcher/provision_dependencies.ps1"), "-DepsRoot", deps_hint, "-CheckOnly", "-Json"],
            capture_output=True, text=True, timeout=30,
        )
        if r.returncode != 0:
            return None
        info = json.loads(r.stdout)["detected"]
        if not (info.get("sdk_include") and info.get("sdk_library") and info.get("sdk_bin") and info.get("msvc_root")):
            return None
        return pkg, tc, info

    def test_end_to_end_synthetic_portable_pipeline_isolated_path(self):
        found = self._find_packaged_and_sdk()
        if found is None:
            self.skipTest("Portable toolchain or test Windows SDK/MSVC cache not staged locally")
        pkg, tc, info = found
        py = tc / "python/python.exe"
        llvm = tc / "llvm/bin"
        clang = llvm / "clang-cl.exe"
        lld = llvm / "lld-link.exe"
        cmake = tc / "cmake/bin/cmake.exe"
        ninja = tc / "ninja/ninja.exe"
        spirv_val = tc / "spirv-tools/bin/spirv-val.exe"
        glslang = tc / "spirv-tools/bin/glslangValidator.exe"
        harness = tc / "translator/spirv_harness.exe"
        lifter = tc / "recomp/lifter"
        nxrt = tc / "recomp/nxrt"
        media = tc / "media"

        sdk_inc = Path(info["sdk_include"])
        sdk_lib = Path(info["sdk_library"])
        sdk_bin = Path(info["sdk_bin"])
        msvc_root = Path(info["msvc_root"])
        rc_exe = sdk_bin / "rc.exe"

        # Strictly strip ALL host dev-tool directories from PATH; allow ONLY portable toolchain + System32!
        win_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        env = os.environ.copy()
        env["PATH"] = os.pathsep.join([
            str(py.parent), str(llvm), str(cmake.parent), str(ninja.parent),
            str(spirv_val.parent), str(media / "bin"), str(sdk_bin),
            str(win_root / "System32"), str(win_root),
        ])
        env["INCLUDE"] = os.pathsep.join([
            str(msvc_root / "include"), str(sdk_inc / "ucrt"), str(sdk_inc / "um"), str(sdk_inc / "shared"),
        ])
        env["LIB"] = os.pathsep.join([
            str(msvc_root / "lib/x64"), str(sdk_lib / "ucrt/x64"), str(sdk_lib / "um/x64"),
        ])

        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            # 1-3. Portable Python + nxrecomp_bootstrap + Real synthetic ARM64 NSO0 lifting
            nso_path = work / "synth_nso"
            build_synthetic_nso(nso_path)
            lifted_dir = work / "lifted"
            bootstrap = (pkg / "tools/nxrecomp_bootstrap.py") if (pkg / "tools/nxrecomp_bootstrap.py").is_file() else (ROOT / "tools/nxrecomp_bootstrap.py")
            subprocess.run([str(py), "-I", "-B", "-X", "utf8", str(bootstrap), str(lifter), "--preflight"],
                           env=env, check=True, capture_output=True)
            subprocess.run([str(py), "-I", "-B", "-X", "utf8", str(bootstrap), str(lifter), "lift",
                            str(nso_path), str(lifted_dir), "--name", "synth", "--base", "0x100000000",
                            "--index", "0", "--kind", "nso", "--jobs", "2", "--shards", "4"],
                           env=env, check=True, capture_output=True)

            cpps = sorted(lifted_dir.glob("*.cpp"))
            self.assertGreaterEqual(len(cpps), 2)

            # 4-6. Parallel C++ compilation via clang-cl + COFF validation + host harness + Windows .rc resource
            main_cpp = work / "main_host.cpp"
            main_cpp.write_text('#include <stdio.h>\nint main() { puts("OUROBOROS_SYNTH_OK"); return 0; }\n', encoding="utf-8")
            obj_dir = work / "obj"
            obj_dir.mkdir()
            compile_inputs = [*cpps, main_cpp]
            from concurrent.futures import ThreadPoolExecutor
            compiled_objs = []

            def _cc(src_p: Path) -> Path:
                out_o = obj_dir / f"{src_p.stem}.cpp.obj"
                args = [
                    str(clang), "/nologo", "/c", "/O1", "/w", "/EHs-c-", "/GR-", "/GS-",
                    "-std:c++20", "-MT", f"/I{lifter / 'include'}", f"/I{lifted_dir}",
                    f"/Fo{out_o}", str(src_p),
                ]
                subprocess.run(args, env=env, check=True, capture_output=True)
                ok_coff, reason = builder.validate_coff_x64(out_o)
                if not ok_coff:
                    raise AssertionError(f"Generated COFF invalid on {out_o}: {reason}")
                return out_o

            with ThreadPoolExecutor(max_workers=2) as pool:
                compiled_objs = list(pool.map(_cc, compile_inputs))
            self.assertEqual(len(compiled_objs), len(compile_inputs))

            # 7-8. Windows resource compilation (.rc -> .res) + linking with lld-link + running linked executable
            rc_src = work / "synth.rc"
            ico = (pkg / "assets/branding/ouroboros.ico") if (pkg / "assets/branding/ouroboros.ico").is_file() else (ROOT / "assets/branding/ouroboros.ico")
            rc_src.write_text(f'#include <winresrc.h>\n101 ICON "{ico.as_posix()}"\n', encoding="utf-8")
            res_out = work / "synth.res"
            subprocess.run([str(rc_exe), "/nologo", f"/fo{res_out}", str(rc_src)], env=env, check=True, capture_output=True)
            exe_out = work / "synth_test.exe"
            main_obj = [o for o in compiled_objs if o.name == "main_host.cpp.obj"][0]
            subprocess.run([str(lld), "/NOLOGO", "/SUBSYSTEM:CONSOLE", f"/OUT:{exe_out}",
                            str(main_obj), str(res_out), "libcmt.lib", "libcpmt.lib", "libvcruntime.lib",
                            "libucrt.lib", "kernel32.lib"],
                           env=env, check=True, capture_output=True)
            run_exe = subprocess.run([str(exe_out)], env=env, check=True, capture_output=True, text=True)
            self.assertIn("OUROBOROS_SYNTH_OK", run_exe.stdout)

            # 9. Generic runtime dependency loading check (NXRT header check via CMake/Ninja + Media DLL load)
            rt_cmake_dir = work / "rt_probe"
            rt_cmake_dir.mkdir()
            (rt_cmake_dir / "CMakeLists.txt").write_text(
                f'cmake_minimum_required(VERSION 3.25)\nset(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded")\n'
                f'project(rt_probe CXX)\n'
                f'add_executable(rt_probe probe.cpp)\n'
                f'target_include_directories(rt_probe PRIVATE "{(nxrt / "third_party/fefw-recomp/runtime/include").as_posix()}")\n',
                encoding="utf-8",
            )
            (rt_cmake_dir / "probe.cpp").write_text('#include "nxrt/log.h"\nint main() { return 0; }\n', encoding="utf-8")
            rt_build = work / "rt_build"
            subprocess.run([str(cmake), "-G", "Ninja", "-S", str(rt_cmake_dir), "-B", str(rt_build),
                            f"-DCMAKE_C_COMPILER={clang.as_posix()}", f"-DCMAKE_CXX_COMPILER={clang.as_posix()}"],
                           env=env, check=True, capture_output=True)
            subprocess.run([str(cmake), "--build", str(rt_build), "--parallel", "2"], env=env, check=True, capture_output=True)
            self.assertEqual(subprocess.run([str(rt_build / "rt_probe.exe")], env=env, check=True).returncode, 0)
            os.add_dll_directory(str(media / "bin"))
            dll_check = ctypes.WinDLL(str(media / "bin/avutil-61.dll"))
            self.assertIsNotNone(dll_check)

            # 10. Shader compilation/translation & SPIRV-Tools validation
            comp_glsl = work / "tiny.comp"
            comp_glsl.write_text("#version 450\nlayout(local_size_x=1) in;\nvoid main(){}\n", encoding="utf-8")
            spv_out = work / "tiny.spv"
            subprocess.run([str(glslang), "-V", "--target-env", "vulkan1.3", "-o", str(spv_out), str(comp_glsl)],
                           env=env, check=True, capture_output=True)
            subprocess.run([str(spirv_val), "--target-env", "vulkan1.3", str(spv_out)],
                           env=env, check=True, capture_output=True)
            tr_help = subprocess.run([str(harness), "--help"], env=env, capture_output=True, text=True)
            self.assertIn(tr_help.returncode, (0, 2))
            self.assertIn("usage: spirv_harness", tr_help.stdout + tr_help.stderr)


if __name__ == "__main__":
    unittest.main()
