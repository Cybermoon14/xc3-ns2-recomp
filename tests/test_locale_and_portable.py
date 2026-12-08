"""Targeted Windows locale compatibility and portable toolchain regression tests."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))
sys.path.insert(0, str(ROOT / "tools"))

import backend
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
        self.assertIn("Unsupported Python Version", cs)
        self.assertIn("Missing Python", cs)
        self.assertIn("traceback (most recent call last)", cs)
        self.assertNotIn('if (lower.Contains("python"))', cs)


if __name__ == "__main__":
    unittest.main()
