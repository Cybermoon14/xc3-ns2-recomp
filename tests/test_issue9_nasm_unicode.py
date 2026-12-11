"""Focused regression tests for Issue #9 (BUG-007) NASM Unicode path compatibility."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))

import nasm_compat  # noqa: E402


class TestNasmUnicodeCompat(unittest.TestCase):
    def test_ascii_safe_path_classification(self):
        self.assertTrue(nasm_compat.is_ascii_safe_path(r"M:\Ouroboros\Game"))
        self.assertTrue(nasm_compat.is_ascii_safe_path(r"M:\Path With Spaces\Game"))
        self.assertFalse(nasm_compat.is_ascii_safe_path("M:\\Xenoblade Chronicles 3 \u2013 Nintendo Switch 2 Edition"))
        self.assertFalse(nasm_compat.is_ascii_safe_path("M:\\Instala\u00e7\u00e3o\\Game"))
        self.assertFalse(nasm_compat.is_ascii_safe_path("M:\\" + "a" * 200))

    def test_select_ascii_work_root_handles_unicode_dest(self):
        with tempfile.TemporaryDirectory() as tmp:
            unicode_dest = Path(tmp) / "Xenoblade Chronicles 3 \u2013 Nintendo Switch 2 Edition"
            unicode_dest.mkdir(parents=True, exist_ok=True)
            work = nasm_compat.select_ascii_work_root(unicode_dest)
            self.assertTrue(nasm_compat.is_ascii_safe_path(work, max_len=140))
            self.assertTrue(work.is_dir())
            # Clean up probe dir we created if it's outside tmp
            if not str(work).startswith(str(Path(tmp).resolve())):
                try:
                    work.rmdir()
                except OSError:
                    pass

    def test_installation_flow_nasm_error_categories_present(self):
        cs_text = (ROOT / "launcher" / "InstallationFlow.cs").read_text(encoding="utf-8")
        for category in (
            "NASM Compatibility Workspace Unavailable",
            "NASM Unavailable",
            "NASM Path Too Long",
            "NASM Output / Path Failure",
            "NASM Assembly Failure",
        ):
            self.assertIn(category, cs_text)

    def test_build_native_checks_nasm_cache_identity(self):
        ps_text = (ROOT / "launcher" / "build_native.ps1").read_text(encoding="utf-8")
        self.assertIn("NXRT_NASM:FILEPATH=", ps_text)
        self.assertIn("-ExpectedNasm", ps_text)

    def test_embedded_shim_matches_tools_cpp_source(self):
        disk = (ROOT / "tools" / "nasm_unicode_shim.cpp").read_text(encoding="utf-8")
        self.assertEqual(nasm_compat.EMBEDDED_SHIM_SOURCE, disk)


if __name__ == "__main__":
    unittest.main()
