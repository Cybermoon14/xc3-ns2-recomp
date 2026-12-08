"""Regression checks for source-only shader and module identities."""

import configparser
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "launcher"))
from clean_install import restore_source_file, shader_cache_path
from extract_xc3_shader_containers import CONTROL_TAG, read_walk
from extract_xc3_shaders import MANIFEST_COLUMNS
from preflight import BASES, generate_manifest, plan
from shader_parity import ShaderIdentity, reference, required_reference, reconcile, spirv_stages


class StandaloneR8Tests(unittest.TestCase):
    def test_same_candidate_count_does_not_establish_key_parity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            code, control = b"discovered module", b"control"
            key = hashlib.sha1(code).hexdigest()[:16]
            (root / f"code_{key}.bin").write_bytes(code)
            (root / f"ctrl_{key}.bin").write_bytes(control)
            (root / "manifest.tsv").write_text(MANIFEST_COLUMNS +
                f"id\tvertex\t0\t0\t0\t0\t0\t0\t0\t0\t{key}\tcode_{key}.bin\tctrl_{key}.bin\n", encoding="utf-8")
            wanted = "a" * 16
            proof = ShaderIdentity("vertex", hashlib.sha256(code).hexdigest(), hashlib.sha256(control).hexdigest())
            result = reconcile(root, {wanted: proof})
            self.assertEqual((result["required"], result["extracted"]), (1, 1))
            self.assertEqual(result["missing"], [wanted])
            self.assertEqual(result["unexpected"], [key])
            self.assertEqual(reconcile(root, {key: proof})["matched"], 1)
            (root / f"ctrl_{key}.bin").write_bytes(b"changed control")
            self.assertEqual(reconcile(root, {key: proof})["mismatched"], [key])

    def test_extended_hcps_control_keeps_both_selector_members(self):
        data = bytearray(0x600)
        for offset, extent, size in ((0, 0xD8, 0x100), (0xD8, 0x108, 0x200)):
            data[offset:offset + len(CONTROL_TAG)] = CONTROL_TAG
            struct.pack_into("<6I", data, offset + 0x30, extent, 0, size, 0, size, size)
            struct.pack_into("<H", data, offset + 0x56, 1)
        loaded = read_walk(data, 0, 0x1E0, 0x300, 0x300, "HCPS/SLCT", 0)
        self.assertEqual([block.code_at for block in loaded], [0x300, 0x400])
        self.assertEqual([len(block.control) for block in loaded], [0xD8, 0xD8])
        struct.pack_into("<I", data, 0xD8 + 0x30, 0x110)
        self.assertIsNone(read_walk(data, 0, 0x1E0, 0x300, 0x300, "HCPS/SLCT", 0))

    def test_spirv_entry_point_matches_execution_model(self):
        with tempfile.TemporaryDirectory() as directory:
            shader = Path(directory) / "entry.spv"
            shader.write_bytes(struct.pack("<9I", 0x07230203, 0x00010300, 0, 1, 0, (4 << 16) | 15, 4, 1, 0))
            self.assertEqual(spirv_stages(shader), {"fragment"})
            shader.write_bytes(shader.read_bytes()[:-4])
            with self.assertRaisesRegex(ValueError, "instruction extent"):
                spirv_stages(shader)

    def test_local_module_manifest_uses_verified_nso_extents(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hashes = {}
            for index, name in enumerate(BASES, 1):
                nso = bytearray(0x100)
                nso[:4] = b"NSO0"
                nso[0x40] = index
                struct.pack_into("<3I", nso, 0x10, 0x100, 0, 0x1000)
                struct.pack_into("<3I", nso, 0x20, 0x100, 0x1000, 0x1000)
                struct.pack_into("<3I", nso, 0x30, 0x100, 0x2000, 0x1000)
                struct.pack_into("<I", nso, 0x3C, 0x123)
                (root / name).write_bytes(nso)
                hashes[name] = hashlib.sha256(nso).hexdigest()
            npdm = bytearray(0x100)
            npdm[:4] = b"META"
            struct.pack_into("<II", npdm, 0x70, 0x80, 0x20)
            npdm[0x80:0x84] = b"ACI0"
            struct.pack_into("<Q", npdm, 0x90, 0x040074F013262001)
            (root / "main.npdm").write_bytes(npdm)
            hashes["main.npdm"] = hashlib.sha256(npdm).hexdigest()
            manifest = root / "modules.csv"
            generate_manifest(root, hashes, manifest)
            profile = plan(root, manifest)
            self.assertEqual(len(profile["modules"]), 7)
            self.assertTrue(all(module["end"] - module["base"] == 0x4000 for module in profile["modules"]))

    def test_runtime_repair_targets_the_validated_pack_and_uses_audited_relocations(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            pack = root / "shaders/shaders.preload.pack"
            self.assertEqual(str(shader_cache_path(pack)) + ".preload.pack", str(pack))
            manifest = {"shader_pack": str(pack), "relr_sha256": hashlib.sha256(b"audit").hexdigest()}
            self.assertTrue(restore_source_file(root, "nxrt.ini", manifest))
            settings = configparser.ConfigParser()
            settings.read(root / "nxrt.ini", encoding="utf-8")
            self.assertEqual(settings["nvn"]["shader_cache"], str(shader_cache_path(pack)))
            self.assertEqual(settings["upscale"]["render_quality"], "native")
            self.assertEqual(settings["dlss"]["upscaler"], "taau")
            self.assertFalse(restore_source_file(root, "nxrt.ini", manifest))
            (root / "audit").mkdir()
            (root / "audit/relr.tsv").write_bytes(b"changed")
            self.assertFalse(restore_source_file(root, "relr.tsv", manifest))
            (root / "audit/relr.tsv").write_bytes(b"audit")
            self.assertTrue(restore_source_file(root, "relr.tsv", manifest))
            self.assertEqual((root / "relr.tsv").read_bytes(), b"audit")

    def test_fresh_and_repaired_controls_use_full_f10_overlay(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = {"shader_pack": str(root / "shaders.preload.pack")}
            self.assertTrue(restore_source_file(root, "controls.ini", manifest))
            settings = configparser.ConfigParser()
            settings.read(root / "controls.ini", encoding="utf-8")
            self.assertEqual(settings["fps"]["detail"], "3")
            self.assertEqual(settings["fps"]["corner"], "top_right")
            self.assertEqual(settings["fps"]["key"], "F10")
            self.assertEqual(settings["fps"]["menu_lang"], "en")
            self.assertFalse(settings["fps"].getboolean("show"))
            self.assertFalse(restore_source_file(root, "controls.ini", manifest))

    def test_reference_identities_are_pinned_and_unique(self):
        all_identities = reference()
        self.assertEqual(len(all_identities), 30784)
        self.assertEqual(len(required_reference(all_identities)), 30776)


if __name__ == "__main__":
    unittest.main()
