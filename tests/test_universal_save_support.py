"""Comprehensive regression tests for Project Ouroboros Universal Save Compatibility & Migration."""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))

import backend  # noqa: E402
import maintenance  # noqa: E402
import save_manager  # noqa: E402


def _make_fake_game_save(version: int = 9, size: int = 0x1C7000, seed: int = 0x42) -> bytes:
    buf = bytearray(size)
    struct.pack_into("<IIII", buf, 0, save_manager.GAME_SAVE_MAGIC, version, 0x1234, seed)
    buf[0x20:0x40] = bytes([seed & 0xFF]) * 0x20
    return bytes(buf)


def _make_fake_system_save(seed: int = 1) -> bytes:
    buf = bytearray(0x8A0)
    struct.pack_into("<III", buf, 0, save_manager.SYSTEM_SAVE_MAGIC, 2, 13)
    buf[0x1C] = seed & 0xFF
    return bytes(buf)


def _make_fake_tmb(fill: int = 0x11) -> bytes:
    return bytes([fill]) * save_manager.THUMBNAIL_BYTES


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _make_fake_install(root: Path, *, custom_uid: str | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    ini_text = "[system]\nlanguage = BritishEnglish\n"
    if custom_uid:
        ini_text += f"\n[account]\nuid = {custom_uid}\n"
    (root / "nxrt.ini").write_text(ini_text, encoding="utf-8")
    (root / "controls.ini").write_text("[display]\nwindow_mode = windowed\n", encoding="utf-8")
    (root / backend.MARKER).write_text(
        json.dumps({"mode": "source-build", "version": backend.VERSION, "program": backend.TITLE}),
        encoding="utf-8",
    )
    return root


class SaveFormatAndSecurityTests(unittest.TestCase):
    def test_validates_game_system_and_thumbnail_headers(self):
        v4 = save_manager.inspect_save_binary("bf3game00a.sav", _make_fake_game_save(4, 0x192000))
        self.assertEqual(v4["version"], 4)
        self.assertEqual(v4["migration"], "native_v3_0_0_migrates")

        v9 = save_manager.inspect_save_binary("bf3game01.sav", _make_fake_game_save(9, 0x1C7000))
        self.assertEqual(v9["version"], 9)
        self.assertEqual(v9["migration"], "native_v3_0_0_migrates")

        v11 = save_manager.inspect_save_binary("bf3game02.sav", _make_fake_game_save(11, 0x1C8000))
        self.assertEqual(v11["version"], 11)
        self.assertEqual(v11["migration"], "native_current")

        sys_info = save_manager.inspect_save_binary("bf3system00.sav", _make_fake_system_save())
        self.assertEqual(sys_info["kind"], "system")
        self.assertEqual(sys_info["version"], 2)

        tmb = save_manager.inspect_save_binary("bf3game00a.tmb", _make_fake_tmb())
        self.assertEqual(tmb["kind"], "thumbnail")

    def test_rejects_corrupted_empty_truncated_and_executable_saves(self):
        bad_payloads = [
            ("bf3game00a.sav", b""),
            ("bf3game00a.sav", b"MZ\x90\x00" + b"\x00" * 512),
            ("bf3game00a.sav", b"\x7fELF" + b"\x00" * 512),
            ("bf3game00a.sav", b"\x01\x02\x03\x04" * 8),
            ("bf3game00a.sav", struct.pack("<II", 0xDEADBEEF, 9) + b"\x01" * 256),
            ("bf3game00a.sav", struct.pack("<II", save_manager.GAME_SAVE_MAGIC, 9) + b"\x01" * 512),  # truncated v9
            ("bf3system00.sav", struct.pack("<III", 0x11223344, 2, 13) + b"\x00" * 200),
            ("bf3game00a.tmb", b"\x00" * 100),  # wrong thumbnail size
        ]
        for fname, data in bad_payloads:
            with self.subTest(fname=fname, size=len(data)), self.assertRaises(save_manager.SaveValidationError):
                save_manager.inspect_save_binary(fname, data, strict=True)

    def test_rejects_untrusted_archive_traversal_symlinks_ads_and_executables(self):
        bad_paths = [
            "../bf3game00a.sav",
            "save/../../escape.sav",
            "/abs/bf3game00a.sav",
            "C:\\save\\bf3game00a.sav",
            "bf3game00a.sav:ads",
            "CON.sav",
            "bad./bf3game00a.sav",
        ]
        for raw in bad_paths:
            with self.subTest(raw=raw), self.assertRaises(save_manager.SaveValidationError):
                save_manager.split_untrusted_path(raw)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sym_zip = base / "sym.zip"
            with zipfile.ZipFile(sym_zip, "w") as zf:
                zi = zipfile.ZipInfo("bf3game00a.sav")
                zi.external_attr = 0o120777 << 16
                zf.writestr(zi, "target")
            with self.assertRaisesRegex(save_manager.SaveValidationError, "Symbolic link"):
                save_manager.inspect_save_source(None, sym_zip)

            exe_zip = base / "exe.zip"
            exe_zip.write_bytes(_make_zip_bytes({"bf3game00a.sav": _make_fake_game_save(), "payload.exe": b"MZ"}))
            with self.assertRaisesRegex(save_manager.SaveValidationError, "Executable payload"):
                save_manager.inspect_save_source(None, exe_zip)

            bad_zip = base / "broken.zip"
            bad_zip.write_bytes(b"NOT_A_ZIP")
            with self.assertRaisesRegex(save_manager.SaveValidationError, "Corrupted ZIP"):
                save_manager.inspect_save_source(None, bad_zip)


class SaveLayoutAndMigrationWorkflowTests(unittest.TestCase):
    def test_flat_nested_empty_account_and_foreign_account_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inst = _make_fake_install(base / "Instalação Espaço 日本語")
            v4_data = _make_fake_game_save(4, 0x192000, seed=0x11)
            v9_data = _make_fake_game_save(9, 0x1C7000, seed=0x22)
            sys_data = _make_fake_system_save()
            tmb_data = _make_fake_tmb(0x33)

            # 1) Flat directory + autosave
            flat = base / "flat_dir"
            flat.mkdir()
            (flat / "bf3game00a.sav").write_bytes(v4_data)
            (flat / "bf3game00a.tmb").write_bytes(tmb_data)
            (flat / "bf3system00.sav").write_bytes(sys_data)
            insp_flat = save_manager.inspect_save_source(inst, flat)
            self.assertEqual(insp_flat["roots"][0]["layout"], "flat")
            self.assertTrue(insp_flat["roots"][0]["has_autosave"])
            self.assertTrue(insp_flat["roots"][0]["has_system"])

            res1 = save_manager.import_saves(inst, flat)
            acct_dir = inst / "save" / "account" / save_manager.DEFAULT_RUNTIME_UID
            self.assertEqual(res1["target_uid"], save_manager.DEFAULT_RUNTIME_UID)
            self.assertTrue(res1["meta_ready"])
            self.assertEqual((acct_dir / "bf3game00a.sav").read_bytes(), v4_data)
            self.assertEqual((acct_dir / "bf3game00a.tmb").read_bytes(), tmb_data)
            self.assertEqual((acct_dir / "bf3system00.sav").read_bytes(), sys_data)

            # 2) Nested ZIP + foreign account UID mapping + backup creation
            foreign_uid = "a1b2c3d4e5f607089988776655443322"
            nested_zip = base / "emu_export.zip"
            nested_zip.write_bytes(_make_zip_bytes({
                f"Wrapper/nand/user/save/0000000000000000/{foreign_uid}/040074F013262001/bf3game00a.sav": v9_data,
                f"Wrapper/nand/user/save/0000000000000000/{foreign_uid}/040074F013262001/bf3game01.sav": v9_data,
            }))
            res2 = save_manager.import_saves(inst, nested_zip)
            self.assertEqual(res2["source_uid"], foreign_uid)
            self.assertEqual(res2["target_uid"], save_manager.DEFAULT_RUNTIME_UID)
            self.assertIsNotNone(res2["backup"])
            self.assertEqual((Path(res2["backup"]) / "account" / save_manager.DEFAULT_RUNTIME_UID / "bf3game00a.sav").read_bytes(), v4_data)
            self.assertEqual((acct_dir / "bf3game00a.sav").read_bytes(), v9_data)
            self.assertEqual((acct_dir / "bf3game01.sav").read_bytes(), v9_data)

            # 3) Empty account directory with saves in root
            empty_acct = base / "save_root_case"
            (empty_acct / "account" / save_manager.DEFAULT_RUNTIME_UID).mkdir(parents=True)
            (empty_acct / "bf3game02.sav").write_bytes(v4_data)
            insp_empty = save_manager.inspect_save_source(inst, empty_acct)
            self.assertEqual(len(insp_empty["roots"]), 1)
            self.assertEqual(insp_empty["roots"][0]["layout"], "root-with-empty-account")
            save_manager.import_saves(inst, empty_acct)
            self.assertEqual((acct_dir / "bf3game02.sav").read_bytes(), v4_data)

    def test_multiple_save_roots_and_custom_ini_account(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            custom_uid = "00112233445566778899aabbccddeeff"
            inst = _make_fake_install(base / "inst", custom_uid=custom_uid)
            multi = base / "multi_profiles"
            p1 = multi / "account" / ("a" * 32)
            p2 = multi / "account" / ("b" * 32)
            p1.mkdir(parents=True)
            p2.mkdir(parents=True)
            d1 = _make_fake_game_save(4, 0x192000, seed=0x10)
            d2 = _make_fake_game_save(9, 0x1C7000, seed=0x20)
            (p1 / "bf3game01.sav").write_bytes(d1)
            (p2 / "bf3game01.sav").write_bytes(d2)

            insp = save_manager.inspect_save_source(inst, multi)
            self.assertTrue(insp["multiple_roots"])
            self.assertEqual(len(insp["roots"]), 2)
            self.assertEqual(insp["runtime"]["active_uid"], custom_uid)

            pick_second = insp["roots"][1]["root_id"]
            res = save_manager.import_saves(inst, multi, root_id=pick_second)
            self.assertEqual(res["target_uid"], custom_uid)
            self.assertEqual((inst / "save" / "account" / custom_uid / "bf3game01.sav").read_bytes(), d2)

    def test_rollback_on_mid_import_failure_and_interrupted_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inst = _make_fake_install(base / "inst")
            acct_dir = inst / "save" / "account" / save_manager.DEFAULT_RUNTIME_UID
            acct_dir.mkdir(parents=True)
            orig = _make_fake_game_save(4, 0x192000, seed=0x55)
            (acct_dir / "bf3game01.sav").write_bytes(orig)

            incoming = base / "incoming"
            incoming.mkdir()
            new_v9 = _make_fake_game_save(9, 0x1C7000, seed=0x77)
            (incoming / "bf3game01.sav").write_bytes(new_v9)
            (incoming / "bf3game02.sav").write_bytes(new_v9)

            real_replace = Path.replace

            def failing_replace(self_path, dst_path):
                if self_path.name == "bf3game02.sav" and ".staging-" in str(self_path):
                    raise OSError("Simulated disk write failure mid-commit")
                return real_replace(self_path, dst_path)

            with mock.patch.object(Path, "replace", failing_replace):
                with self.assertRaises(OSError):
                    save_manager.import_saves(inst, incoming)

            # Original slot 1 must remain intact, newly created slot 2 must not exist
            self.assertEqual((acct_dir / "bf3game01.sav").read_bytes(), orig)
            self.assertFalse((acct_dir / "bf3game02.sav").exists())

            # Interrupted CLI check via backend cancellation file
            cancel_sig = base / "cancel.flag"
            cancel_sig.write_text("cancel", encoding="utf-8")
            with mock.patch.object(backend, "cancellation", cancel_sig):
                with self.assertRaises(InterruptedError):
                    backend.check_cancel()

    def test_privacy_redaction_strips_paths_homes_and_account_uids(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inst = _make_fake_install(base / "inst")
            uid = "11223344556677889900aabbccddeeff"
            sample_dir = inst / "save" / "account" / uid
            sample_dir.mkdir(parents=True)
            (inst / "save" / "account" / f"{uid}.meta").write_bytes(save_manager.build_nxrt_meta_bytes(uid))
            (sample_dir / "bf3game00a.sav").write_bytes(_make_fake_game_save(9, 0x1C7000))
            (inst / "save" / "bf3game01.sav").write_bytes(_make_fake_game_save(4, 0x192000))
            raw = (
                f"C:\\Users\\Alice\\AppData\\Local\\save\\account\\{uid}\\bf3game00a.sav\n"
                f"account/{uid}.work.12345 uid={uid}\n"
                + save_manager.redacted_save_diagnostics(inst)
            )
            cleaned = maintenance.redact(raw)
            self.assertNotIn("Alice", cleaned)
            self.assertNotIn(uid, cleaned)
            self.assertIn("<account-uid>", cleaned)
            self.assertIn("bf3game00a.sav", cleaned)
            self.assertIn("bf3game01.sav", cleaned)


class RealReferenceSaveArchivesTests(unittest.TestCase):
    ZIP_SAVE = Path(r"C:\Users\User\Downloads\100% XBC3 Save (V1.3.0 03-10-23).zip")
    RAR_SAVE = Path(r"M:\Project Ouroboros\Builds\mod-support-candidate\sandbox\save.rar")

    @unittest.skipUnless(ZIP_SAVE.is_file(), "Reference v1.3.0 ZIP save not available locally")
    def test_real_v130_zip_inspect_and_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            inst = _make_fake_install(Path(tmp) / "inst")
            insp = save_manager.inspect_save_source(inst, self.ZIP_SAVE)
            self.assertEqual(insp["source_kind"], "zip")
            self.assertFalse(insp["multiple_roots"])
            r0 = insp["roots"][0]
            self.assertEqual(r0["sav_count"], 5)
            self.assertTrue(r0["has_autosave"])
            self.assertTrue(r0["has_system"])
            self.assertEqual(r0["versions"], [9])

            res = save_manager.import_saves(inst, self.ZIP_SAVE)
            self.assertEqual(res["files"], 11)
            acct = inst / "save" / "account" / save_manager.DEFAULT_RUNTIME_UID
            self.assertTrue((acct / "bf3game00a.sav").is_file())
            self.assertTrue((acct / "bf3game04.sav").is_file())
            self.assertTrue((acct / "bf3system00.sav").is_file())
            self.assertTrue((acc := acct.parent / f"{save_manager.DEFAULT_RUNTIME_UID}.meta").is_file())
            self.assertIn("size=20971520", acc.read_text(encoding="utf-8"))

    @unittest.skipUnless(RAR_SAVE.is_file(), "Reference save.rar not available locally")
    def test_real_save_rar_inspect_and_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            inst = _make_fake_install(Path(tmp) / "inst")
            insp = save_manager.inspect_save_source(inst, self.RAR_SAVE)
            self.assertEqual(insp["source_kind"], "rar")
            self.assertFalse(insp["multiple_roots"])
            r0 = insp["roots"][0]
            self.assertEqual(r0["layout"], "root-with-empty-account")
            self.assertEqual(r0["sav_count"], 3)
            self.assertTrue(r0["has_autosave"])
            self.assertTrue(r0["has_system"])
            self.assertEqual(r0["versions"], [4])

            res = save_manager.import_saves(inst, self.RAR_SAVE)
            self.assertEqual(res["files"], 7)
            acct = inst / "save" / "account" / save_manager.DEFAULT_RUNTIME_UID
            self.assertTrue((acct / "bf3game00a.sav").is_file())
            self.assertTrue((acct / "bf3game02.sav").is_file())
            self.assertTrue((acct / "bf3system00.sav").is_file())


if __name__ == "__main__":
    unittest.main()
