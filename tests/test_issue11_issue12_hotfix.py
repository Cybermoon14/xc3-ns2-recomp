"""Focused regression tests for Issue #11 (BUG-008 timestamps) and Issue #12 (BUG-009 runtime versioning)."""
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))

import backend  # noqa: E402
import clean_install  # noqa: E402
import package_qol  # noqa: E402


class TestIssue11Timestamps(unittest.TestCase):
    def test_deterministic_zip_entry_uses_safe_utc_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "test.zip"
            ztime = package_qol.deterministic_zip_time()
            self.assertEqual(ztime, (2025, 1, 1, 0, 0, 0))
            with zipfile.ZipFile(zpath, "w") as zf:
                package_qol.write_deterministic_zip_entry(zf, "runtime/CMakeLists.txt", b"cmake_minimum_required(VERSION 3.25)\n", ztime)
            with zipfile.ZipFile(zpath, "r") as zf:
                info = zf.getinfo("runtime/CMakeLists.txt")
                self.assertEqual(info.date_time, (2025, 1, 1, 0, 0, 0))
                self.assertEqual(info.extra, b"")

    def test_normalize_future_build_timestamps_only_touches_future_managed_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            managed = root / "runtime"
            saves = root / "save"
            bld = root / "link" / "native"
            managed.mkdir(parents=True)
            saves.mkdir(parents=True)
            bld.mkdir(parents=True)

            future_file = managed / "CMakeLists.txt"
            normal_file = managed / "normal.cpp"
            save_file = saves / "bf3game01.sav"
            stale_ninja = bld / "build.ninja"

            future_file.write_text("future", encoding="utf-8")
            normal_file.write_text("normal", encoding="utf-8")
            save_file.write_bytes(b"save")
            stale_ninja.write_text("dirty", encoding="utf-8")

            now = time.time()
            os.utime(future_file, (now + 7200, now + 7200))
            os.utime(normal_file, (now - 1000, now - 1000))
            os.utime(save_file, (now + 7200, now + 7200))

            fixed = clean_install.normalize_future_build_timestamps([managed], build_dirs=[bld])
            self.assertEqual(fixed, 1)
            self.assertLessEqual(future_file.stat().st_mtime, time.time())
            self.assertAlmostEqual(normal_file.stat().st_mtime, now - 1000, delta=2.0)
            self.assertGreater(save_file.stat().st_mtime, now + 7000)  # saves untouched
            self.assertFalse(stale_ninja.exists())  # stale build.ninja cleared

            # Second pass is a no-op (incremental builds preserved)
            self.assertEqual(clean_install.normalize_future_build_timestamps([managed], build_dirs=[bld]), 0)


class TestIssue12RuntimeVersioning(unittest.TestCase):
    def test_valid_v021_runtime_requires_no_upgrade(self):
        marker = {
            "mode": "source-build",
            "runtime_version": backend.RUNTIME_VERSION,
            "runtime_profile": backend.COMPATIBLE_RUNTIME_PROFILE,
        }
        state, ver, upgrade, repair_meta = backend.classify_runtime_version(marker, integrity_ok=True)
        self.assertEqual((state, ver, upgrade, repair_meta), ("compatible", backend.RUNTIME_VERSION, False, False))

    def test_v020_and_misstamped_v021_or_v022_p3_runtimes_require_upgrade(self):
        v020_marker = {"mode": "source-build", "runtime_version": "0.2.0-preview", "runtime_profile": "p3-selective-o2"}
        self.assertEqual(
            backend.classify_runtime_version(v020_marker, integrity_ok=True),
            ("upgrade_required", "0.2.0-preview", True, False),
        )
        for tag in ("0.2.1-preview", "0.2.2-preview"):
            marker = {"mode": "source-build", "runtime_version": tag, "runtime_profile": "p3-selective-o2"}
            state, ver, upgrade, repair_meta = backend.classify_runtime_version(marker, integrity_ok=True)
            self.assertEqual((state, ver, upgrade, repair_meta), ("upgrade_required", "0.2.0-preview", True, False))

    def test_legacy_v01x_runtime_requires_upgrade(self):
        marker = {"mode": "source-build", "version": "3.0.0"}
        state, ver, upgrade, repair_meta = backend.classify_runtime_version(marker, integrity_ok=True)
        self.assertEqual((state, ver, upgrade, repair_meta), ("upgrade_required", "legacy-v0.1.x", True, False))

    def test_corrupt_or_missing_artifacts_require_repair_not_compatible(self):
        marker = {
            "mode": "source-build",
            "runtime_version": backend.RUNTIME_VERSION,
            "runtime_profile": backend.COMPATIBLE_RUNTIME_PROFILE,
        }
        state, ver, upgrade, repair_meta = backend.classify_runtime_version(marker, integrity_ok=False)
        self.assertEqual((state, ver, upgrade, repair_meta), ("repair_required", backend.RUNTIME_VERSION, False, False))

    def test_csharp_uses_current_runtime_version_not_launcher_version(self):
        flow = (ROOT / "launcher" / "InstallationFlow.cs").read_text(encoding="utf-8")
        self.assertIn("CurrentRuntimeVersion()", flow)
        self.assertIn("CurrentRuntimeProfile()", flow)
        self.assertNotIn("string.Equals(marker.Runtime_Version, CurrentPackageVersion()", flow)

    def test_merge_nxrt_config_applies_issue16_defaults_and_preserves_user_prefs(self):
        with tempfile.TemporaryDirectory() as tmp:
            ini = Path(tmp) / "nxrt.ini"
            ini.write_text(
                "[system]\nlanguage = Japanese\n\n[dlss]\nupscaler = dlss\n\n[nvn]\ngpl_cold = 1\ngpl_async = 1\n\n[gfx]\nvma_tex_pool = 1\n",
                encoding="utf-8",
            )
            summary = clean_install.merge_nxrt_config(ini)
            merged = ini.read_text(encoding="utf-8")
            self.assertIn("language = Japanese", merged)
            self.assertIn("upscaler = dlss", merged)
            self.assertIn("gpl_cold = 0", merged)
            self.assertIn("gpl_async = 0", merged)
            self.assertIn("guard_buffer_ranges = 1", merged)
            self.assertIn("fault_address_bindings = 0", merged)
            self.assertTrue(any("gpl_async" in item for item in summary["updated"]))
            self.assertTrue(any("guard_buffer_ranges" in item for item in summary["added"]))


if __name__ == "__main__":
    unittest.main()
