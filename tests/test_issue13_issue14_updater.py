"""Focused regression tests for Issue #13 (BUG-011 updater hand-off/elevation) and Issue #14 (BUG-012 root_owner)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))

import qol_transaction as T  # noqa: E402
import qol_update as U  # noqa: E402


def _make_launcher_root(base: Path) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    (base / T.EXE).write_bytes(b"MZ_FAKE_LAUNCHER")
    (base / "BUILD_INFO.json").write_text(json.dumps({"launcher_version": "0.2.3-preview"}), encoding="utf-8")
    return base


class TestIssue14DirectoryOwnership(unittest.TestCase):
    def test_clean_and_legacy_save_roots_allowed_and_saves_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_launcher_root(Path(tmp) / "launcher")
            # 1. Clean launcher directory
            c_root, legacy = T.inspect_launcher_root(root)
            self.assertEqual(c_root, U.canonical(root))
            self.assertEqual(legacy, [])

            # 2. Stale save/ directory only
            save_file = root / "save" / "bf3game01.sav"
            save_file.parent.mkdir(parents=True)
            save_file.write_bytes(b"LEGACY_SAVE_BYTES_123")
            _, legacy = T.inspect_launcher_root(root)
            self.assertEqual(legacy, ["save"])
            self.assertEqual(save_file.read_bytes(), b"LEGACY_SAVE_BYTES_123")

            # 3. Both save/ and save_backups/
            bkp_file = root / "save_backups" / "backup.zip"
            bkp_file.parent.mkdir(parents=True)
            bkp_file.write_bytes(b"BACKUP_BYTES")
            _, legacy = T.inspect_launcher_root(root)
            self.assertEqual(legacy, ["save", "save_backups"])
            self.assertEqual(save_file.read_bytes(), b"LEGACY_SAVE_BYTES_123")
            self.assertEqual(bkp_file.read_bytes(), b"BACKUP_BYTES")

    def test_mixed_or_incomplete_game_install_still_blocked_with_detail(self):
        for offender, is_dir in (
            ("ouroboros-install.json", False),
            ("source-install.json", False),
            ("checkpoints.json", False),
            ("game-input", True),
            ("cpu", True),
            ("romfs", True),
            ("shaders", True),
            ("link", True),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                root = _make_launcher_root(Path(tmp) / "mixed")
                p = root / offender
                if is_dir:
                    p.mkdir()
                else:
                    p.write_text("{}", encoding="utf-8")
                with self.assertRaises(U.UpdateError) as ctx:
                    T.inspect_launcher_root(root)
                self.assertEqual(ctx.exception.code, "unsafe_destination")
                self.assertIn(offender, ctx.exception.detail)

    def test_different_base_reports_offending_relative_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_launcher_root(Path(tmp) / "launcher")
            target = root / "launcher" / "backend.py"
            target.parent.mkdir(parents=True)
            target.write_text("# user edited\n", encoding="utf-8")
            asset = {
                "files": [{
                    "path": "launcher/backend.py",
                    "size": 10,
                    "sha256": "a" * 64,
                    "previous": "b" * 64,
                }]
            }
            with self.assertRaises(U.UpdateError) as ctx:
                T.operations(root, asset)
            self.assertEqual(ctx.exception.code, "different_base")
            self.assertEqual(ctx.exception.detail, "launcher/backend.py")


class TestIssue13HelperAndElevation(unittest.TestCase):
    def test_helper_logger_and_readiness_signal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_launcher_root(Path(tmp) / "launcher")
            journal = T.Journal(root, create=True)
            journal.set(T.STAGED, token="tok123", tag="v0.2.4-preview")
            log = T.HelperLogger(journal.directory)
            log.write("test helper event")
            T.signal_helper_ready(journal, parent_pid=4242)
            self.assertIn("test helper event", (journal.directory / T.HELPER_LOG).read_text(encoding="utf-8"))
            ready = json.loads((journal.directory / T.READY_FILE).read_text(encoding="utf-8"))
            self.assertEqual(ready["token"], "tok123")
            self.assertEqual(ready["parent_pid"], 4242)
            self.assertEqual(ready["helper_pid"], os.getpid())

    def test_winerror_740_triggers_shellexecute_and_uac_cancel_is_classified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_launcher_root(Path(tmp) / "launcher")
            journal = T.Journal(root, create=True)
            err740 = OSError(740, "The requested operation requires elevation")
            err740.winerror = 740
            with mock.patch.object(subprocess, "Popen", side_effect=err740):
                with mock.patch.object(T, "_shell_execute_elevated",
                                       side_effect=U.UpdateError("uac_cancelled", "Administrator approval was cancelled")) as se:
                    with self.assertRaises(U.UpdateError) as ctx:
                        T.start_launcher(journal, ("--update-confirm", "tok"))
                    self.assertEqual(ctx.exception.code, "uac_cancelled")
                    se.assert_called_once()


if __name__ == "__main__":
    unittest.main()
