"""Targeted Windows locale compatibility and portable toolchain regression tests."""
from __future__ import annotations

import ctypes
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))
sys.path.insert(0, str(ROOT / "tools"))

import backend
import clean_install
import win_process


class FakeKernel32:
    """Deterministic Toolhelp32 mock for process enumeration edge-case tests."""

    def __init__(self, entries=None, snap_fail=False, first_fail=False, next_fail_err=0):
        self.entries = list(entries or [])
        self.snap_fail = snap_fail
        self.first_fail = first_fail
        self.next_fail_err = next_fail_err
        self.index = 0
        self.closed = False

    def CreateToolhelp32Snapshot(self, flags, pid):
        if self.snap_fail:
            ctypes.set_last_error(5)  # ERROR_ACCESS_DENIED
            return win_process.INVALID_HANDLE_VALUE
        return 0x1234

    def Process32FirstW(self, handle, entry_ptr):
        if self.first_fail or not self.entries:
            ctypes.set_last_error(5 if self.first_fail else win_process.ERROR_NO_MORE_FILES)
            return 0
        entry_ptr._obj.szExeFile = self.entries[0]
        self.index = 1
        return 1

    def Process32NextW(self, handle, entry_ptr):
        if self.index < len(self.entries):
            entry_ptr._obj.szExeFile = self.entries[self.index]
            self.index += 1
            return 1
        ctypes.set_last_error(self.next_fail_err or win_process.ERROR_NO_MORE_FILES)
        return 0

    def CloseHandle(self, handle):
        self.closed = True
        return 1


class WindowsLocaleCompatibilityTests(unittest.TestCase):
    def test_01_actual_windows_os_enumeration_under_pythonutf8(self):
        """Actual OS test (pt-BR / active host locale) with PYTHONUTF8=1."""
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        code = (
            "import sys; sys.path.insert(0, r'" + str(ROOT / "launcher") + "'); "
            "import backend, win_process; "
            "names = win_process.enumerate_windows_process_names(); "
            "assert len(names) > 0; "
            "backend.check_idle(target='__definitely_not_running_xc3_test__.exe'); "
            "print('OS_ENUM_OK', len(names))"
        )
        r = subprocess.run([sys.executable, "-B", "-c", code], env=env, capture_output=True)
        out = win_process.decode_process_bytes(r.stdout)
        err = win_process.decode_process_bytes(r.stderr)
        self.assertEqual(r.returncode, 0, msg=f"stderr={err}")
        self.assertIn("OS_ENUM_OK", out)

    def test_02_english_and_multilingual_process_lists(self):
        self.assertFalse(win_process.is_process_running("xc3.exe", ["System", "explorer.exe", "python.exe"]))
        self.assertTrue(win_process.is_process_running("xc3.exe", ["System", "XC3.EXE", "explorer.exe"]))
        # Exact executable-name match only (no substring false positives)
        self.assertFalse(win_process.is_process_running("xc3.exe", ["xc3.exe.bak", "my_xc3.exe", "xc3-launcher.exe"]))

    def test_03_simulated_legacy_encodings_and_0x80_byte(self):
        samples = [
            # Exact pt-BR CP850 tasklist.exe byte sequence where byte 7 == 0x80 ('Ç')
            b"INFORMA\x80\xe5ES: nenhuma tarefa em execu\x87\xc6o correspondente aos crit\x82rios.\r\n",
            # Spanish CP1252
            b"Informaci\xf3n: no hay tareas en ejecuci\xf3n.\r\n",
            # Japanese Shift-JIS
            b"\x8f\xee\x95\xf1: \x83^\x83X\x83N\x82\xcd\x8e\xc0\x8ds\x82\xb3\x82\xea\x82\xc4\x82\xa2\x82\xdc\x82\xb9\x82\xf1\r\n",
            # Raw invalid UTF-8 bytes including 0x80, 0xFF, 0xFE
            b"prefix\x80\x81\xfe\xffsuffix\nline2",
        ]
        for raw in samples:
            decoded = win_process.decode_process_bytes(raw)
            self.assertIsInstance(decoded, str)
            lines = win_process.safe_splitlines(raw)
            self.assertGreaterEqual(len(lines), 1)

    def test_04_stdout_none_never_raises_attribute_error(self):
        self.assertEqual(win_process.decode_process_bytes(None), "")
        self.assertEqual(win_process.safe_splitlines(None), [])

    def test_05_unicode_process_names_via_toolhelp_mock(self):
        fake = FakeKernel32(["System", "Ação_Teste.exe", "日本語アプリ.exe", "xc3.exe"])
        names = win_process.enumerate_windows_process_names(kernel32=fake)
        self.assertTrue(fake.closed)
        self.assertIn("Ação_Teste.exe", names)
        self.assertIn("日本語アプリ.exe", names)
        self.assertTrue(win_process.is_process_running("XC3.EXE", kernel32=FakeKernel32(names)))
        self.assertTrue(win_process.is_process_running("ação_teste.exe", kernel32=FakeKernel32(names)))

    def test_06_game_running_blocks_and_game_closed_permits(self):
        with self.assertRaisesRegex(ValueError, "Close XC3 before changing game files"):
            backend.check_idle(enumerator=lambda: ["explorer.exe", "XC3.exe"])
        # Closed -> succeeds cleanly
        backend.check_idle(enumerator=lambda: ["explorer.exe", "xc3-launcher.exe"])

    def test_07_process_enumeration_failure_blocks_safely(self):
        with self.assertRaises(win_process.ProcessEnumerationError):
            win_process.enumerate_windows_process_names(kernel32=FakeKernel32(snap_fail=True))
        fake_first = FakeKernel32(["explorer.exe"], first_fail=True)
        with self.assertRaises(win_process.ProcessEnumerationError):
            win_process.enumerate_windows_process_names(kernel32=fake_first)
        self.assertTrue(fake_first.closed)
        fake_next = FakeKernel32(["explorer.exe"], next_fail_err=5)
        with self.assertRaises(win_process.ProcessEnumerationError):
            win_process.enumerate_windows_process_names(kernel32=fake_next)
        self.assertTrue(fake_next.closed)
        # Ensure check_idle propagates ProcessEnumerationError (never assumes closed!)
        def failing_enum():
            return win_process.enumerate_windows_process_names(kernel32=FakeKernel32(snap_fail=True))
        with self.assertRaises(win_process.ProcessEnumerationError):
            backend.check_idle(enumerator=failing_enum)

    def test_08_unicode_and_spaced_paths_with_backend_cli(self):
        with tempfile.TemporaryDirectory(prefix="Ouroboros Ação 日本語 ") as td:
            bad_input = Path(td) / "Nova pasta" / "não_existe.nup"
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            r = subprocess.run(
                [sys.executable, "-B", str(ROOT / "launcher/backend.py"), "validate", str(bad_input)],
                env=env, capture_output=True
            )
            self.assertNotEqual(r.returncode, 0)
            err = win_process.decode_process_bytes(r.stderr)
            self.assertNotIn("UnicodeDecodeError", err)
            self.assertNotIn("AttributeError", err)

    def test_09_no_tasklist_dependency_in_backend(self):
        src = (ROOT / "launcher/backend.py").read_text(encoding="utf-8")
        self.assertNotIn("tasklist.exe", src.lower())
        self.assertIn("is_process_running", src)

    def test_10_error_classifier_does_not_misblame_python_on_traceback(self):
        cs = (ROOT / "launcher/InstallationFlow.cs").read_text(encoding="utf-8")
        self.assertIn("Process Enumeration Failure", cs)
        self.assertIn("Encoding / Decoding Error", cs)
        self.assertIn("Dependency Download Error", cs)
        self.assertIn("Toolchain Validation Error", cs)
        self.assertIn("Unsupported Python Version", cs)
        self.assertIn("Missing Python", cs)
        self.assertIn("traceback (most recent call last)", cs)
        self.assertNotIn('if (lower.Contains("python"))', cs)


class ProvisioningAndPortablePythonTests(unittest.TestCase):
    @staticmethod
    def _ps_exe():
        return os.path.join(
            os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
        )

    @classmethod
    def _run_download_checked(cls, urls, dest, sha256="", sha512=""):
        ps_script = str(ROOT / "launcher/provision_dependencies.ps1")
        # Load only Download-Checked / Test-DownloadHash without running script body
        runner = f"""
$ErrorActionPreference = 'Stop'
$tokens = $null; $errs = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile('{ps_script.replace("'", "''")}', [ref]$tokens, [ref]$errs)
foreach ($fn in $ast.EndBlock.Statements | Where-Object {{ $_ -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -in @('Test-DownloadHash','Download-Checked') }}) {{
    . ([ScriptBlock]::Create($fn.Extent.Text))
}}
Download-Checked -Url @({', '.join("'" + u + "'" for u in urls)}) -Dest '{str(dest).replace("'", "''")}' -ExpectedSha256 '{sha256}' -ExpectedSha512Base64 '{sha512}'
"""
        return subprocess.run(
            [cls._ps_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", runner],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25
        )

    def test_11_download_checked_handles_http_404_empty_response_and_invalid_manifest(self):
        payload = b"verified-official-sdk-payload"
        payload_sha = hashlib.sha256(payload).hexdigest()

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/valid.nupkg":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                elif self.path == "/empty":
                    self.send_response(204)
                    self.end_headers()
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *args):
                pass

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                # 1. HTTP 404 reports name, URL, HTTP 404, and NEVER crashes with null-valued expression
                r404 = self._run_download_checked(
                    [f"http://127.0.0.1:{port}/missing.nupkg.sha512"],
                    root / "missing.nupkg", sha256=payload_sha
                )
                self.assertNotEqual(r404.returncode, 0)
                combined = r404.stdout + r404.stderr
                self.assertIn("HTTP 404", combined)
                self.assertIn("missing.nupkg", combined)
                self.assertNotIn("null-valued expression", combined)

                # 2. Invalid/empty manifest fails immediately before touching network
                r_bad_man = self._run_download_checked(
                    [f"http://127.0.0.1:{port}/valid.nupkg"],
                    root / "bad.nupkg", sha256="not-a-valid-sha"
                )
                self.assertNotEqual(r_bad_man.returncode, 0)
                self.assertIn("Invalid dependency manifest", r_bad_man.stdout + r_bad_man.stderr)

                # 3. Empty/204 HTTP response fails checksum verification cleanly (never succeeds)
                r_empty = self._run_download_checked(
                    [f"http://127.0.0.1:{port}/empty"],
                    root / "empty.nupkg", sha256=payload_sha
                )
                self.assertNotEqual(r_empty.returncode, 0)
                self.assertFalse((root / "empty.nupkg").exists())

                # 4. Unavailable connection (port 1 / closed) does not crash with null-valued expression
                r_down = self._run_download_checked(
                    ["http://127.0.0.1:9/unreachable.nupkg"],
                    root / "down.nupkg", sha256=payload_sha
                )
                self.assertNotEqual(r_down.returncode, 0)
                self.assertNotIn("null-valued expression", r_down.stdout + r_down.stderr)

                # 5. Primary 404 falls back to valid secondary official URL & passes SHA-256!
                r_ok = self._run_download_checked(
                    [f"http://127.0.0.1:{port}/missing.nupkg", f"http://127.0.0.1:{port}/valid.nupkg"],
                    root / "good.nupkg", sha256=payload_sha
                )
                self.assertEqual(r_ok.returncode, 0, msg=r_ok.stdout + r_ok.stderr)
                self.assertEqual((root / "good.nupkg").read_bytes(), payload)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_12_nuget_winsdk_script_has_no_404_sha512_sidecar_probe(self):
        ps = (ROOT / "launcher/provision_dependencies.ps1").read_text(encoding="utf-8")
        self.assertNotIn(".sha512", ps)
        self.assertIn("globalcdn.nuget.org/packages/", ps)
        self.assertIn("microsoft.windows.sdk.cpp", ps)
        self.assertIn("microsoft.windows.sdk.cpp.x64", ps)

    def test_13_msvc_and_sdk_layout_validators_reject_incomplete_dirs(self):
        ps_script = str(ROOT / "launcher/provision_dependencies.ps1")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sdk_inc = root / "sdk_inc"
            sdk_lib = root / "sdk_lib"
            sdk_bin = root / "sdk_bin"
            msvc = root / "msvc"
            for d in (sdk_inc / "um", sdk_inc / "shared", sdk_inc / "ucrt",
                      sdk_lib / "um/x64", sdk_lib / "ucrt/x64", sdk_bin,
                      msvc / "include", msvc / "lib/x64", msvc / "bin/Hostx64/x64"):
                d.mkdir(parents=True, exist_ok=True)
            # Only create partial files (directory exists, incomplete!)
            (sdk_inc / "um/Windows.h").write_text("", encoding="utf-8")
            (msvc / "include/vcruntime.h").write_text("", encoding="utf-8")
            cmd = f"""
$tokens = $null; $errs = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile('{ps_script.replace("'", "''")}', [ref]$tokens, [ref]$errs)
foreach ($fn in $ast.EndBlock.Statements | Where-Object {{ $_ -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -in @('Test-RequiredFiles','Test-SdkLayout','Test-MsvcLayout') }}) {{
    . ([ScriptBlock]::Create($fn.Extent.Text))
}}
if (Test-SdkLayout '{sdk_inc}' '{sdk_lib}' '{sdk_bin}') {{ exit 10 }}
if (Test-MsvcLayout '{msvc}') {{ exit 11 }}
Write-Output 'PARTIAL_LAYOUT_REJECTED_OK'
"""
            r = subprocess.run([self._ps_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                               capture_output=True, text=True, timeout=15)
            self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)
            self.assertIn("PARTIAL_LAYOUT_REJECTED_OK", r.stdout)

    def test_14_python_preflight_blocks_missing_module_or_wrong_lifter(self):
        with tempfile.TemporaryDirectory() as td:
            bad_lifter = Path(td) / "bad_lifter"
            (bad_lifter / "nxrecomp").mkdir(parents=True)
            r = subprocess.run(
                [sys.executable, "-I", "-B", str(ROOT / "tools/nxrecomp_bootstrap.py"), str(bad_lifter), "--preflight"],
                capture_output=True, text=True, check=False
            )
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("Python dependency preflight", r.stderr)

            # Empty directory fails verify_python_toolchain clearly
            with self.assertRaisesRegex(ValueError, "Python dependency preflight"):
                clean_install.verify_python_toolchain({"Lifter": bad_lifter})

    def test_15_pipeline_cli_scripts_run_under_isolated_python(self):
        cli_scripts = [
            "launcher/backend.py", "launcher/build_inputs.py", "launcher/build_shaders.py",
            "tools/m4_relocations.py", "tools/shader_parity.py", "tools/extract_xc3_shader_containers.py",
            "tools/translate_r4_incremental.py", "tools/prepare_controller_prompts.py",
            "tools/stage_m4_content.py", "tools/preflight.py", "tools/audit_xc3_corpus.py",
            "tools/audit_xc3_media.py", "tools/lift_sdk_extra_entries.py", "tools/make_ui_catalog.py",
            "scripts/build_lifted_r3.py",
        ]
        for rel in cli_scripts:
            r = subprocess.run([sys.executable, "-I", "-B", str(ROOT / rel), "--help"],
                               capture_output=True, text=True, timeout=15)
            self.assertEqual(r.returncode, 0, msg=f"{rel} failed under -I -B:\n{r.stderr}")

    def test_16_cmake_cache_refresh_only_for_mismatched_source_or_toolchain(self):
        ps_script = str(ROOT / "launcher/build_native.ps1")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_old = root / "old_launcher/runtime/windows_native"
            src_new = root / "new_launcher/runtime/windows_native"
            src_old.mkdir(parents=True)
            src_new.mkdir(parents=True)
            b_same = root / "build_same"
            b_moved = root / "build_moved"
            b_old_tools = root / "build_old_tools"
            for b, cached_src in ((b_same, src_new), (b_moved, src_old), (b_old_tools, src_new)):
                (b / "CMakeFiles").mkdir(parents=True)
                (b / "CMakeFiles/rules.ninja").write_text("rules", encoding="utf-8")
                (b / "nxrt.lib").write_text("lib", encoding="utf-8")
                (b / ".ouroboros-native-toolchain").write_text(
                    "old" if b == b_old_tools else "current", encoding="ascii"
                )
                (b / "CMakeCache.txt").write_text(
                    f"CMAKE_HOME_DIRECTORY:INTERNAL={cached_src.as_posix()}\n",
                    encoding="utf-8",
                )
            cmd = f"""
$tokens = $null; $errs = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile('{ps_script.replace("'", "''")}', [ref]$tokens, [ref]$errs)
if ($errs.Count -gt 0) {{ throw "PS parse errors: $($errs | Out-String)" }}
foreach ($fn in $ast.EndBlock.Statements | Where-Object {{ $_ -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $_.Name -eq 'Get-FreshCMakeArgument' }}) {{
    . ([ScriptBlock]::Create($fn.Extent.Text))
}}
$ToolchainIdentity = 'current'
$same = @(Get-FreshCMakeArgument -BuildDir '{str(b_same).replace("'", "''")}' -SourceDir '{str(src_new).replace("'", "''")}')
$moved = @(Get-FreshCMakeArgument -BuildDir '{str(b_moved).replace("'", "''")}' -SourceDir '{str(src_new).replace("'", "''")}')
$oldTools = @(Get-FreshCMakeArgument -BuildDir '{str(b_old_tools).replace("'", "''")}' -SourceDir '{str(src_new).replace("'", "''")}')
if ($same.Count -ne 0 -or ($moved -join ' ') -ne '--fresh' -or ($oldTools -join ' ') -ne '--fresh') {{ exit 1 }}
"""
            r = subprocess.run([self._ps_exe(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", cmd],
                               capture_output=True, text=True, timeout=15)
            self.assertEqual(r.returncode, 0, msg=r.stdout + r.stderr)
            self.assertTrue((b_same / "CMakeCache.txt").is_file())
            self.assertTrue((b_same / "CMakeFiles/rules.ninja").is_file())
            self.assertTrue((b_moved / "CMakeCache.txt").is_file())
            self.assertTrue((b_moved / "CMakeFiles").is_dir())
            self.assertTrue((b_moved / "nxrt.lib").is_file())

    def test_17_shader_batch_totals_and_parallel_job_bounds(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import translate_r4_incremental as tri

        orig = os.environ.get("OUROBOROS_SHADER_JOBS")
        try:
            os.environ.pop("OUROBOROS_SHADER_JOBS", None)
            self.assertGreaterEqual(tri.safe_shader_jobs(), 2)
            self.assertLessEqual(tri.safe_shader_jobs(), 8)
            os.environ["OUROBOROS_SHADER_JOBS"] = "4"
            self.assertEqual(tri.safe_shader_jobs(), 4)
        finally:
            if orig is None:
                os.environ.pop("OUROBOROS_SHADER_JOBS", None)
            else:
                os.environ["OUROBOROS_SHADER_JOBS"] = orig

        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src"
            src.mkdir()
            rows = {}
            cols = ["code_sha1_16", "code_file", "ctrl_file"]
            for i in range(3):
                code = f"shader-code-{i}".encode()
                import hashlib
                key = hashlib.sha1(code).hexdigest()[:16]
                (src / f"code_{key}.bin").write_bytes(code)
                (src / f"ctrl_{key}.bin").write_bytes(b"ctrl")
                rows[key] = {"code_sha1_16": key, "code_file": f"code_{key}.bin", "ctrl_file": f"ctrl_{key}.bin"}
            total, it = tri._plan_with_total(src, rows, cols, {"t": "1"}, (Path(td) / "out",))
            items = list(it)
            self.assertEqual(total, 1)
            self.assertEqual(len(items), 1)
            self.assertEqual(len(items[0][0]), 3)

    def test_18_clean_install_parallel_jobs_bounds(self):
        with unittest.mock.patch.object(clean_install, "host_memory_gib", return_value=(8.0, 6.0)):
            self.assertEqual(clean_install.safe_compile_jobs(), 1)
            self.assertEqual(clean_install.safe_native_jobs(), 2)
        with unittest.mock.patch.object(clean_install, "host_memory_gib", return_value=(15.9, 8.0)):
            self.assertEqual(clean_install.safe_compile_jobs(), 2)
            self.assertGreaterEqual(clean_install.safe_native_jobs(), 4)
            self.assertLessEqual(clean_install.safe_native_jobs(), 6)
        with unittest.mock.patch.object(clean_install, "host_memory_gib", return_value=(15.9, 1.5)):
            self.assertEqual(clean_install.safe_compile_jobs(), 1)
        with unittest.mock.patch.object(clean_install, "host_memory_gib", return_value=(32.0, 24.0)):
            self.assertGreaterEqual(clean_install.safe_compile_jobs(), 2)
            self.assertLessEqual(clean_install.safe_compile_jobs(), 4)


if __name__ == "__main__":
    unittest.main()
