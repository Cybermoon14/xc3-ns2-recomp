"""Public fixture coverage for launcher data protection and language catalogs."""
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"launcher"),str(ROOT/"tools")]
import backend
from clean_install import COMPONENTS, EXECUTABLES, read_toolchain
from maintenance import manage_saves, redact, remove_artwork
from make_ui_catalog import LOCALES, render

class LauncherTests(unittest.TestCase):
    def test_catalogs_share_stable_keys(self):
        entries=[json.loads(path.read_text(encoding="utf-8")) for path in sorted((ROOT/"localization").glob("*.json"))]
        self.assertEqual(len(entries),5)
        for translation in entries:
            self.assertLessEqual(translation.keys(),entries[0].keys())
            self.assertTrue(all(translation.values()))
            self.assertIn("Home",translation)
            self.assertIn("Interface language",translation)

    def test_native_catalog_falls_back_to_english_and_preserves_format_arguments(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)
            for locale in LOCALES:
                contents = {"Value: %s": "English value: %s"} if locale == "en-US" else {}
                (source / f"{locale}.json").write_text(json.dumps(contents), encoding="utf-8")
            self.assertEqual(render(source).count('"English value: %s"'), len(LOCALES))
            (source / "pt-BR.json").write_text('{"Value: %s": "Valor: %d"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changes format arguments"):
                render(source)

    def test_rejects_wrong_container_and_ambiguous_dump(self):
        with tempfile.TemporaryDirectory(prefix="R7 teste 日本語 ") as path:
            root=Path(path)
            invalid=root/"a.nup"
            invalid.write_bytes(b"invalid NUP")
            with self.assertRaises(ValueError):
                backend.validate(invalid)
            with self.assertRaisesRegex(ValueError,"unambiguous"):
                backend.validate(root)

    def test_cancel_before_mutation(self):
        with tempfile.TemporaryDirectory() as path:
            signal=Path(path)/"cancel"
            signal.write_text("cancel")
            with patch.object(backend,"cancellation",signal),self.assertRaises(InterruptedError):
                backend.check_cancel()

    def test_insufficient_space_leaves_empty_destination(self):
        with tempfile.TemporaryDirectory() as path:
            target=Path(path)
            with patch.object(backend,"validate",return_value={"kind":"nup","resident_bytes":10**19}):
                with self.assertRaisesRegex(ValueError,"Insufficient space"):
                    backend.prepare(target/"source.nup",target)
            self.assertEqual(list(target.iterdir()),[])

    def test_backup_precedes_save_import(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path)
            destination=root/"install"
            origin=root/"external"
            rel=Path("account")/("1"*32)/"bf3game01.sav"
            for location,data in ((destination/"save",b"current"),(origin,b"incoming")):
                file=location/rel
                file.parent.mkdir(parents=True)
                file.write_bytes(data)
            (origin/"unrelated.exe").write_bytes(b"ignored")
            record=manage_saves(destination,"import",origin)
            self.assertEqual((destination/"save"/rel).read_bytes(),b"incoming")
            self.assertEqual((Path(record["backup"])/rel).read_bytes(),b"current")
            self.assertFalse((destination/"save/unrelated.exe").exists())
            self.assertEqual(manage_saves(destination,"list",destination)["saves"][0]["name"],rel.name)

    def test_removal_keeps_recoverable_profile(self):
        with tempfile.TemporaryDirectory() as path:
            root=Path(path)
            mod=root/"mods/controller-prompts/ps5"
            mod.mkdir(parents=True)
            (mod/"payload").write_text("local")
            remove_artwork(root,"ps5")
            self.assertFalse(mod.exists())
            self.assertEqual(next((root/"mods/removed-controller-prompts").glob("*/payload")).read_text(),"local")
            with self.assertRaises(ValueError):
                remove_artwork(root,"../outside")

    def test_verified_tool_manifest_rejects_replaced_executable(self):
        with tempfile.TemporaryDirectory() as name:
            temp=Path(name)
            paths={}
            hashes={}
            for key,kind in COMPONENTS.items():
                target=temp/key
                paths[key]=str(target)
                if kind=="dir":
                    target.mkdir()
                else:
                    target.write_bytes(key.encode())
                    hashes[key]=hashlib.sha256(key.encode()).hexdigest()
            config=temp/"toolchain.json"
            config.write_text(json.dumps({"paths":paths,"sha256":hashes}))
            self.assertEqual(read_toolchain(config).keys(),COMPONENTS.keys())
            (temp/EXECUTABLES[0]).write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError,"SHA-256 mismatch"):
                read_toolchain(config)

    def test_prepare_resumes_only_matching_nup_receipt(self):
        with tempfile.TemporaryDirectory() as name:
            dest=Path(name)
            (dest/"prepared").mkdir()
            receipt=dest/"prepared/preparation.json"
            receipt.write_text(json.dumps({"source_toc_sha256":"a"}))
            with patch.object(backend,"validate",return_value={"kind":"nup","source_toc_sha256":"a"}), \
                 patch.object(backend,"validate_extracted",return_value={"version":"3.0.0"}):
                self.assertEqual(backend.prepare(dest/"game.nup",dest)["version"],"3.0.0")
            with patch.object(backend,"validate",return_value={"kind":"nup","source_toc_sha256":"b"}), \
                 self.assertRaisesRegex(ValueError,"different NUP"):
                backend.prepare(dest/"game.nup",dest)

    def test_redaction(self):
        secret="AXDC-secret"
        text=redact("config C:\\Users\\Someone\\game_dump\\main\npassword="+secret)
        self.assertNotIn(secret,text)
        self.assertNotIn("Someone",text)

if __name__=="__main__":
    unittest.main()
