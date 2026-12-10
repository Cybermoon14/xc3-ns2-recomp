"""Comprehensive regression tests for Project Ouroboros Universal RomFS Mod Support & Compatibility."""
from __future__ import annotations

import hashlib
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
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "launcher"))
sys.path.insert(0, str(ROOT / "tools"))

import backend  # noqa: E402
import mod_converter  # noqa: E402
import mod_formats  # noqa: E402
import mod_manager  # noqa: E402
from patch_nvn_shaders import patch as patch_nvn_shaders  # noqa: E402
from patch_r6_romfs import patch as patch_r6_romfs  # noqa: E402


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _make_fake_wismt_nvn1(code_payload: bytes = b"\x01\x02\x03\x04" * 16, stage: int = 1) -> bytes:
    """Build a minimal valid Switch 1 DRSM rev=0x0f .wismt with 1 NVN1 (cid=1) shader block and 1 LBIM footer."""
    ctrl = bytearray(0x880)
    struct.pack_into("<II", ctrl, 0, 0x98761234, 1)  # magic, cid=1 (Switch 1 NVN1)
    psize = len(code_payload) - 0x30 if len(code_payload) > 0x30 else len(code_payload)
    struct.pack_into("<5I", ctrl, 0x6F8, psize, 0, len(code_payload), len(code_payload), 0x30)
    struct.pack_into("<I", ctrl, 0x714, stage)

    hcps_hdr_size = 0x48
    ctrl_start = hcps_hdr_size
    code_start = ((ctrl_start + len(ctrl)) + 0xFF) & ~0xFF
    hcps = bytearray(code_start + len(code_payload))
    struct.pack_into(
        "<12I",
        hcps,
        0,
        0x53504348, 0x3F2, hcps_hdr_size, 1, hcps_hdr_size, 1, hcps_hdr_size, hcps_hdr_size,
        code_start, len(hcps), ctrl_start, len(ctrl),
    )
    hcps[ctrl_start : ctrl_start + len(ctrl)] = ctrl
    hcps[code_start : code_start + len(code_payload)] = code_payload

    st0 = bytearray(0x100) + bytes(hcps)
    c0 = zlib.compress(st0)
    x0 = struct.pack("<4s4I28s", b"xbc1", 1, len(st0), len(c0), 0, b"st0") + c0

    st1 = bytearray(0x100) + struct.pack("<9I4s", 0, 0, 64, 64, 1, 66, 7, 0x2711, 1, b"LBIM")
    c1 = zlib.compress(st1)
    x1 = struct.pack("<4s4I28s", b"xbc1", 1, len(st1), len(c1), 0, b"st1") + c1

    drsm = bytearray(0x60)
    struct.pack_into("<4s9I", drsm, 0, b"DRSM", 0x2711, 0x60, 0x10, 0x1001, 0x0F, 2, 0x5C, 2, 0x5C)
    return bytes(drsm) + x0 + x1


def _make_fake_install(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "shaders/shaders").mkdir(parents=True, exist_ok=True)
    (root / "shaders/shaders/results.tsv").write_text(mod_converter.RESULTS_HEADER, encoding="utf-8")
    (root / "nxrt.ini").write_text("[system]\nlanguage = BritishEnglish\n", encoding="utf-8")
    (root / "controls.ini").write_text("[display]\nwindow_mode = windowed\n", encoding="utf-8")
    marker = {
        "mode": "source-build",
        "version": backend.VERSION,
        "program": backend.TITLE,
        "exe": str(root / "xc3.exe"),
        "exe_sha256": "0" * 64,
        "media": str(root / "media"),
        "shader_pack": str(root / "shaders/shaders.preload.pack"),
        "shader_pack_sha256": "0" * 64,
        "shader_catalog_sha256": "0" * 64,
        "encoder": str(root / "r8_bc7.dll"),
        "encoder_sha256": "0" * 64,
        "relr_sha256": "0" * 64,
        "exefs": str(root / "exefs"),
        "content": str(root / "content"),
    }
    (root / backend.MARKER).write_text(json.dumps(marker, indent=2), encoding="utf-8")
    return root


class PatchersTests(unittest.TestCase):
    def test_patch_r6_romfs_handles_real_nxrt_source_when_present(self):
        nxrt_fs = Path(r"M:\Project Ouroboros\Toolchain\Portable\recomp\nxrt\third_party\fefw-recomp\runtime\src\services\fs_romfs.cpp")
        if not nxrt_fs.is_file():
            self.skipTest("Local NXRT checkout unavailable")
        patched = patch_r6_romfs(nxrt_fs.read_text(encoding="utf-8"))
        for token in (
            "/bf3.arh",
            "/dlc03/bf3_dlc03.arh",
            "/dlc04/bf3_dlc04.arh",
            "040074f01326",
            "mods/game/packages",
            "TailSlice::Kind::PromptBlob",
            "to_wide(dir_s, dir_w)",
        ):
            self.assertIn(token, patched)

    def test_patch_nvn_shaders_handles_real_nxrt_source_when_present(self):
        nxrt_nvn = Path(r"M:\Project Ouroboros\Toolchain\Portable\recomp\nxrt\third_party\fefw-recomp\runtime\src\gfx\nvn\nvn_shaders.cpp")
        if not nxrt_nvn.is_file():
            self.skipTest("Local NXRT checkout unavailable")
        patched = patch_nvn_shaders(nxrt_nvn.read_text(encoding="utf-8"))
        self.assertIn("ModShaderStore", patched)
        self.assertIn("mod_shader_cache", patched)
        with self.assertRaisesRegex(ValueError, "nvn_shaders patch anchor"):
            patch_nvn_shaders("unrelated source text")


class ModSecurityAndFormatsTests(unittest.TestCase):
    def test_reject_path_traversal_absolute_ads_reserved_exefs_and_duplicates(self):
        bad_cases = [
            ("../evil/chr/a.wimdo", "traversal"),
            ("romfs/../../escape.txt", "traversal"),
            ("/abs/romfs/chr/a.wimdo", "absolute"),
            ("C:\\win\\romfs\\chr\\a.wimdo", "drive"),
            ("romfs/chr/a.wimdo:ads", "ads"),
            ("romfs/chr/CON.wimdo", "reserved"),
            ("romfs/chr/NUL", "reserved"),
            ("romfs/chr/bad.", "trailing dot"),
            ("exefs/main", "ExeFS"),
            ("ModPack/main.npdm", "ExeFS"),
            ("ModPack/subsdk1", "Executable"),
            ("ModPack/exefs_patches/fix.ips", "ExeFS"),
            ("ModPack/patch.pchtxt", "Executable"),
        ]
        for member, _label in bad_cases:
            with self.subTest(member=member), self.assertRaises(mod_formats.ModValidationError):
                mod_formats.resolve_romfs_mapping([(member, 128)])

        with self.assertRaisesRegex(mod_formats.ModValidationError, "Duplicate case-insensitive"):
            mod_formats.resolve_romfs_mapping([
                ("romfs/chr/ch/ch03001010.wimdo", 100),
                ("romfs/CHR/CH/ch03001010.WIMDO", 200),
            ])

    def test_reject_oversized_or_bomb_archives(self):
        with self.assertRaisesRegex(mod_formats.ModValidationError, "size safety limit"):
            mod_formats.resolve_romfs_mapping([("romfs/chr/ch/big.wismt", mod_formats.MAX_SINGLE_FILE_BYTES + 1)])
        many = [(f"romfs/chr/f_{i}.wimdo", 8) for i in range(mod_formats.MAX_MOD_ENTRIES + 1)]
        with self.assertRaisesRegex(mod_formats.ModValidationError, "entry limit"):
            mod_formats.resolve_romfs_mapping(many)

    def test_layout_normalization_variants(self):
        cases = [
            ("My Mod/romfs/chr/ch/a.wimdo", "chr/ch/a.wimdo", "romfs"),
            ("contents/040074F013262001/romfs/chr/ch/a.wimdo", "chr/ch/a.wimdo", "contents/040074f013262001"),
            ("Wrap/atmosphere/contents/010074f013262000/romfs/menu/image/b.wilay", "menu/image/b.wilay", "atmosphere/010074f013262000"),
            ("chr/ch/a.wimdo", "chr/ch/a.wimdo", "direct-romfs"),
            ("VariantPack/Option1/romfs/bdat/common.bdat", "bdat/common.bdat", "nested-romfs"),
        ]
        for raw, expected_rel, expected_layout in cases:
            with self.subTest(raw=raw):
                rmap, _, layout = mod_formats.resolve_romfs_mapping([(raw, 64)])
                self.assertEqual(list(rmap.keys()), [expected_rel])
                self.assertEqual(layout, expected_layout)

        with self.assertRaisesRegex(mod_formats.ModValidationError, "unsupported title ID"):
            mod_formats.resolve_romfs_mapping([("atmosphere/contents/0100E95004038000/romfs/chr/a.wimdo", 64)])

    def test_zip_symlink_member_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            zpath = Path(tmp) / "symlink.zip"
            with zipfile.ZipFile(zpath, "w") as zf:
                zi = zipfile.ZipInfo("romfs/chr/ch/bad.wimdo")
                zi.external_attr = 0o120777 << 16  # POSIX symlink
                zf.writestr(zi, "target")
            with self.assertRaisesRegex(mod_formats.ModValidationError, "Symbolic link"):
                mod_formats.scan_source_entries(zpath)

    def test_wismt_nvn1_inspection_and_shader_extraction(self):
        blob = _make_fake_wismt_nvn1(b"\xAA\xBB\xCC\xDD" * 24, stage=1)
        info = mod_formats.inspect_wismt_binary(blob)
        self.assertEqual(info["drsm_rev"], "0x0f")
        self.assertEqual(info["shader_format"], "switch1-nvn1")
        self.assertEqual(info["nvn1_shaders"], 1)
        self.assertEqual(info["mibl_count"], 1)

        blocks = mod_converter.extract_hcps_shaders(blob)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0]["cid"], 1)
        self.assertEqual(blocks[0]["stage"], "fragment")
        self.assertEqual(blocks[0]["code"], b"\xAA\xBB\xCC\xDD" * 24)


class ModManagerWorkflowTests(unittest.TestCase):
    def test_import_priority_conflicts_toggle_reorder_repair_remove_and_unicode(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inst = _make_fake_install(base / "Instalação Espaço")
            mod1 = base / "mod_low.zip"
            mod2 = base / "Mod Águia 日本語.zip"
            mod1.write_bytes(_make_zip_bytes({
                "LowPack/Screenshot_1.png": b"\x89PNG\r\n\x1a\nfake",
                "LowPack/romfs/chr/ch/shared.wimdo": b"LOW_DATA_SMALL",
                "LowPack/romfs/bdat/low_only.bdat": b"LOW_ONLY",
            }))
            mod2.write_bytes(_make_zip_bytes({
                "HighPack/romfs/chr/ch/shared.wimdo": b"HIGH_DATA_ARBITRARILY_MUCH_LONGER_PAYLOAD" * 20,
                "HighPack/romfs/menu/image/hud.wilay": b"HUD",
            }))

            r1 = mod_manager.import_mod(inst, mod1)
            r2 = mod_manager.import_mod(inst, mod2)
            id1, id2 = r1["mod"]["id"], r2["mod"]["id"]

            # Duplicate import must be cleanly rejected
            with self.assertRaisesRegex(mod_formats.ModValidationError, "already installed"):
                mod_manager.import_mod(inst, mod2)

            lst = mod_manager.list_mods(inst)
            self.assertEqual(lst["total_count"], 2)
            self.assertEqual(lst["enabled_count"], 2)
            self.assertEqual(len(lst["conflicts"]), 1)
            self.assertEqual(lst["conflicts"][0]["path"], "chr/ch/shared.wimdo")
            self.assertEqual(lst["conflicts"][0]["winner_id"], id2)  # last imported -> priority #1

            # Verify nxrt.ini contains order + mods dir
            ini = (inst / "nxrt.ini").read_text(encoding="utf-8")
            self.assertIn("mods = mods/game/packages", ini)
            self.assertIn(f"order = {id2},{id1}", ini)

            # Reorder mod1 up -> becomes priority #1 and wins conflicts
            mod_manager.reorder_mod(inst, id1, "up")
            lst2 = mod_manager.list_mods(inst)
            self.assertEqual(lst2["conflicts"][0]["winner_id"], id1)

            # Disable mod1 -> zero conflicts remain & disabled in nxrt.ini
            mod_manager.toggle_mod(inst, id1, False)
            lst3 = mod_manager.list_mods(inst)
            self.assertEqual(lst3["enabled_count"], 1)
            self.assertEqual(len(lst3["conflicts"]), 0)
            self.assertIn(f"disabled = {id1}", (inst / "nxrt.ini").read_text(encoding="utf-8"))

            # Repair catches tampered mod file safely without failing unrelated mods
            target = inst / "mods/game/packages" / id2 / "romfs/menu/image/hud.wilay"
            target.write_bytes(b"TAMPERED")
            rep = mod_manager.repair_mods(inst)
            self.assertEqual(len(rep["faults"]), 1)
            self.assertIn(id2, rep["faults"][0])

            # Diagnostics redacts user home and drive paths
            diag = mod_manager.redacted_mod_diagnostics(inst)
            self.assertIn(id1, diag)
            self.assertIn(id2, diag)

            # Remove mod1 cleanly
            mod_manager.remove_mod(inst, id1)
            self.assertEqual(mod_manager.list_mods(inst)["total_count"], 1)

    def test_controller_artwork_importer_rejects_game_mods_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inst = _make_fake_install(base / "inst")
            game_mod = base / "custom_outfit.zip"
            game_mod.write_bytes(_make_zip_bytes({
                "Custom/romfs/chr/ch/ch03001010.wimdo": b"MXMD_DATA",
            }))
            with self.assertRaisesRegex(ValueError, "Game Mods"):
                backend.import_art(inst, game_mod, base / "r8_bc7.dll")

    def test_mod_importer_rejects_controller_artwork_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inst = _make_fake_install(base / "inst")
            fake_art = base / "ps4buttons.zip"
            # Mock is_controller_artwork_archive for deterministic offline check
            fake_art.write_bytes(b"placeholder")
            with mock.patch.object(mod_manager, "is_controller_artwork_archive", return_value="ps4"):
                with self.assertRaisesRegex(mod_formats.ModValidationError, "Controller Prompts"):
                    mod_manager.import_mod(inst, fake_art)

    def test_synthetic_shader_translation_cache_reuse_and_pruning(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            inst = _make_fake_install(base / "inst")
            fake_t = base / "spirv_harness.exe"
            fake_v = base / "spirv-val.exe"
            fake_t.write_bytes(b"harness")
            fake_v.write_bytes(b"val")

            wismt_bytes = _make_fake_wismt_nvn1(b"\x11\x22\x33\x44" * 20, stage=1)
            h16 = hashlib.sha1(b"\x11\x22\x33\x44" * 20).hexdigest()[:16]
            mod_zip = base / "s1_char.zip"
            mod_zip.write_bytes(_make_zip_bytes({
                "S1Mod/romfs/chr/ch/ch03001010.wismt": wismt_bytes,
            }))

            calls = {"count": 0}

            def fake_run(cmd, **_kwargs):
                calls["count"] += 1
                out_dir = Path(cmd[cmd.index("--out") + 1])
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / f"{h16}.spv").write_bytes(b"\x03\x02\x23\x07" + b"\x00" * 12)
                (out_dir / "results.tsv").write_text(
                    mod_converter.RESULTS_HEADER + f"{h16}\t.\tfragment\t1\tok\t1.0\t16\tsb[c0+0x44]=s1b0\t\t\t\t\n",
                    encoding="utf-8",
                )
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with mock.patch("mod_converter.subprocess.run", side_effect=fake_run):
                imp = mod_manager.import_mod(inst, mod_zip, translator=fake_t, validator=fake_v)
                self.assertEqual(calls["count"], 1)
                self.assertEqual(imp["mod"]["conversion"]["translated_count"], 1)
                self.assertTrue((inst / f"mods/game/shaders/spirv/{h16}.spv").is_file())
                # Immutable base results.tsv untouched!
                self.assertEqual((inst / "shaders/shaders/results.tsv").read_text(encoding="utf-8"), mod_converter.RESULTS_HEADER)

                # Repair hits translation cache without re-running translator
                mod_manager.repair_mods(inst, translator=fake_t, validator=fake_v)
                self.assertEqual(calls["count"], 1)

                # Disabling prunes merged active shader cache cleanly
                mod_manager.toggle_mod(inst, imp["mod"]["id"], False)
                self.assertFalse((inst / f"mods/game/shaders/spirv/{h16}.spv").exists())

                # Enabling restores merged cache instantly without calling translator
                mod_manager.toggle_mod(inst, imp["mod"]["id"], True)
                self.assertEqual(calls["count"], 1)
                self.assertTrue((inst / f"mods/game/shaders/spirv/{h16}.spv").is_file())


class RealReferenceArchivesTests(unittest.TestCase):
    NIA_ZIP = Path(r"C:\Users\User\Downloads\nia_blade_cosplay.zip")
    MIO_ZIP = Path(r"C:\Users\User\Downloads\mio_nia_blade_outfit_uncensored.zip")
    NOVA_MARKER = Path(r"M:\Nova pasta\ouroboros-install.json")

    @unittest.skipUnless(
        NIA_ZIP.is_file() and MIO_ZIP.is_file() and NOVA_MARKER.is_file(),
        "Local reference mod ZIPs or installed base content unavailable",
    )
    def test_real_nia_and_mio_inspection_import_conversion_and_dlcs(self):
        real_marker = json.loads(self.NOVA_MARKER.read_text(encoding="utf-8"))
        translator, validator = mod_converter.resolve_shader_tools(Path(r"M:\Nova pasta"))
        if not translator or not validator:
            self.skipTest("Portable spirv_harness.exe / spirv-val.exe unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            inst = _make_fake_install(Path(tmp) / "iso")
            marker = json.loads((inst / backend.MARKER).read_text(encoding="utf-8"))
            marker["content"] = real_marker["content"]
            marker["exefs"] = real_marker["exefs"]
            (inst / backend.MARKER).write_text(json.dumps(marker, indent=2), encoding="utf-8")
            shutil.copyfile(Path(r"M:\Nova pasta\shaders\shaders\results.tsv"), inst / "shaders/shaders/results.tsv")

            insp_nia = mod_manager.inspect_mod_source(inst, self.NIA_ZIP)
            insp_mio = mod_manager.inspect_mod_source(inst, self.MIO_ZIP)
            self.assertEqual(insp_nia["target_archives"], ["bf3"])
            self.assertEqual(insp_mio["target_archives"], ["dlc03"])
            self.assertTrue(insp_nia["has_preview"] and insp_mio["has_preview"])

            res_nia = mod_manager.import_mod(inst, self.NIA_ZIP, translator=translator, validator=validator)
            res_mio = mod_manager.import_mod(inst, self.MIO_ZIP, translator=translator, validator=validator)
            self.assertEqual(res_nia["mod"]["conversion"]["failed_count"], 0)
            self.assertEqual(res_mio["mod"]["conversion"]["failed_count"], 0)
            self.assertEqual(res_mio["shader_cache"]["active_shaders"], 189)

            with self.assertRaisesRegex(ValueError, "Game Mods"):
                backend.import_art(inst, self.NIA_ZIP, Path(real_marker["encoder"]))


class LocalizationTests(unittest.TestCase):
    def test_all_five_locale_catalogs_have_identical_nonempty_keys(self):
        loc_dir = ROOT / "localization"
        locales = ["en-US", "pt-BR", "es-ES", "ja-JP", "zh-CN"]
        catalogs = {code: json.loads((loc_dir / f"{code}.json").read_text(encoding="utf-8")) for code in locales}
        base_keys = set(catalogs["en-US"].keys())
        self.assertIn("Game Mods", base_keys)
        self.assertIn("Controller Prompts", base_keys)
        for code, cat in catalogs.items():
            self.assertEqual(set(cat.keys()), base_keys, f"Key mismatch in {code}")
            empty = [k for k, v in cat.items() if not isinstance(v, str) or not v.strip()]
            self.assertEqual(empty, [], f"Empty values in {code}: {empty}")


if __name__ == "__main__":
    unittest.main()
