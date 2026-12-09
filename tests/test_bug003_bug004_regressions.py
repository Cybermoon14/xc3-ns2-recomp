"""Regression tests for BUG-003 (Windows 8.3 short paths) and BUG-004 (Steam shortcuts & direct launch)."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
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
import time
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "launcher"), str(ROOT / "scripts" / "signing"), str(ROOT / "tests")]
import package_qol
import qol_steam as steam
import qol_transaction as transaction
import qol_update as update
import release_assets as signing
import test_launcher_qol as qol_fixtures
import test_release_signing as sign_fixtures


def short_path_for(path: Path) -> Path | None:
    if os.name != "nt":
        return None
    buf = ctypes.create_unicode_buffer(32768)
    count = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, len(buf))
    return Path(buf.value) if count > 0 else None


def system_short_temp_base() -> Path | None:
    if os.name != "nt":
        return None
    for env_key in ("LOCALAPPDATA", "TEMP", "TMP"):
        raw = os.environ.get(env_key)
        if not raw:
            continue
        base = Path(raw) / ("Temp" if env_key == "LOCALAPPDATA" else "")
        if base.is_dir():
            return base
    return None


@unittest.skipUnless(os.name == "nt", "Windows filesystem short-path tests")
class Bug003ShortPathCompatibilityTests(unittest.TestCase):
    def _make_short_dir_on_c_or_skip(self):
        base = system_short_temp_base()
        if base is None:
            self.skipTest("No writable Windows temp volume with 8.3 aliases")
        temp = tempfile.TemporaryDirectory(prefix="Ouroboros 8dot3 Test 日本 ", dir=base)
        self.addCleanup(temp.cleanup)
        long_dir = Path(temp.name)
        alias = short_path_for(long_dir)
        if alias is None or "~" not in str(alias):
            self.skipTest("8.3 short filenames disabled on active temp volume")
        return long_dir, alias

    def test_program_files_and_unicode_short_path_equivalence(self):
        pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        if pf.is_dir():
            pf_short = short_path_for(pf)
            if pf_short and "~" in str(pf_short):
                self.assertEqual(update.canonical(pf_short), pf.resolve())
        long_dir, alias = self._make_short_dir_on_c_or_skip()
        self.assertEqual(update.canonical(alias), long_dir.resolve())
        self.assertEqual(update.canonical(str(alias).lower().replace("\\", "/")), long_dir.resolve())
        nonexistent = alias / "nested subdir" / "journal.json"
        self.assertEqual(update.canonical(nonexistent), long_dir.resolve() / "nested subdir" / "journal.json")

    def test_junction_and_traversal_still_rejected_under_short_path(self):
        long_dir, alias = self._make_short_dir_on_c_or_skip()
        for bad in (r"\\localhost\c$\Windows", str(alias / "con" / "x.txt"), str(alias / "nul.json")):
            with self.subTest(bad=bad), self.assertRaises(update.UpdateError):
                update.canonical(bad)
        if shutil.which("pwsh") or shutil.which("powershell"):
            shell = shutil.which("pwsh") or shutil.which("powershell")
            target = long_dir / "real_target"
            target.mkdir()
            link = long_dir / "junc"
            subprocess.run(
                [shell, "-NoProfile", "-NonInteractive", "-Command",
                 "New-Item -ItemType Junction -Path $env:LNK -Target $env:TGT | Out-Null"],
                check=True, capture_output=True,
                env={**os.environ, "LNK": str(link), "TGT": str(target)},
            )
            self.addCleanup(lambda: link.exists() and link.rmdir())
            short_link = short_path_for(link) or (alias / "junc")
            with self.assertRaises(update.UpdateError) as err:
                update.canonical(short_link / "new_child.txt")
            self.assertEqual(err.exception.code, "unsafe_path")

    def test_steam_discovery_and_shortcut_write_via_short_path(self):
        long_dir, alias = self._make_short_dir_on_c_or_skip()
        launcher_long = long_dir / "Ouroboros Launcher"
        launcher_long.mkdir()
        (launcher_long / "xc3-launcher.exe").write_bytes(b"fixture")
        steam_long = long_dir / "Steam Library"
        (steam_long / "userdata" / "87654321" / "config").mkdir(parents=True)
        (steam_long / "steam.exe").write_bytes(b"fixture")
        steam_short = short_path_for(steam_long)
        launcher_short = short_path_for(launcher_long)
        accts = steam.accounts([steam_short])
        self.assertEqual(len(accts), 1)
        token = accts[0][0]
        res = steam.change(launcher_short, token, "add", [steam_short], running=lambda _: False)
        self.assertEqual(res["code"], "steam_added")
        self.assertTrue(res["verified"])
        self.assertEqual(Path(res["start_dir"]), launcher_long.resolve())

    def test_update_transaction_and_rollback_through_short_path(self):
        long_dir, alias = self._make_short_dir_on_c_or_skip()
        root_long = long_dir / "Launcher Install"
        root_long.mkdir()
        root_short = short_path_for(root_long)
        old_bytes = json.dumps({"launcher_version": "0.1.2-preview"}).encode()
        new_bytes = json.dumps({"launcher_version": "0.1.3-preview.2", "source_commit": "b" * 40}).encode()
        (root_long / "BUILD_INFO.json").write_bytes(old_bytes)
        (root_long / "xc3-launcher.exe").write_bytes(b"old-exe")
        (root_long / "launcher").mkdir()
        for name in transaction.WORKER:
            (root_long / "launcher" / name).write_bytes(b"worker")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("BUILD_INFO.json", new_bytes)
            z.writestr("xc3-launcher.exe", b"new-exe")
        packet = buf.getvalue()
        asset = {
            "name": "fixture.zip", "kind": "incremental", "from": ["0.1.2-preview"],
            "size": len(packet), "sha256": qol_fixtures.sha(packet),
            "files": [
                {"path": "BUILD_INFO.json", "size": len(new_bytes), "sha256": qol_fixtures.sha(new_bytes),
                 "previous": qol_fixtures.sha(old_bytes)},
                {"path": "xc3-launcher.exe", "size": 7, "sha256": qol_fixtures.sha(b"new-exe"),
                 "previous": qol_fixtures.sha(b"old-exe")},
            ],
        }
        meta = json.dumps({
            "schema": 1, "platform": "windows-x64", "min_updater": "0.1.2-preview",
            "version": "v0.1.3-preview.2", "source_commit": "b" * 40,
            "compatibility": {"scope": "launcher", "migrations": [], "invalidates": [], "rollback": "copy-before-replace"},
            "assets": [asset],
        }).encode()
        listing = qol_fixtures.preview("v0.1.3-preview.2", [
            {"name": asset["name"], "size": asset["size"]},
            {"name": update.MANIFEST}, {"name": update.SIGNATURE},
        ])

        def fetcher(url):
            if url.startswith(update.API):
                return json.dumps([listing]).encode()
            return meta if url.endswith(update.MANIFEST) else b"sig"

        @contextmanager
        def opener(_url):
            yield io.BytesIO(packet)

        with mock.patch.object(update, "authenticate"), mock.patch.object(transaction, "is_process_running", return_value=False):
            staged = transaction.prepare(root_short, "v0.1.3-preview.2", asset["name"], asset["sha256"],
                                         lambda: False, lambda *a: None, fetcher=fetcher, opener=opener, keys={"k": ("", "")})
            self.assertEqual(staged["state"], "Staged")
            def start_cb(journal, args=()):
                if args:
                    transaction.json_write(journal.directory / "ack.json", {"token": args[1]})
                return mock.Mock(poll=mock.Mock(return_value=None))
            out = transaction.update_helper(root_short, 123, keys={"k": ("", "")}, wait=lambda *a: None,
                                            start=start_cb, running=lambda _: False)
            self.assertEqual(out["state"], "Committed")
            self.assertEqual((root_long / "xc3-launcher.exe").read_bytes(), b"new-exe")

    @unittest.skipUnless(shutil.which("pwsh"), "PowerShell required for ephemeral test signing")
    def test_release_signing_and_verify_via_short_path(self):
        long_dir, alias = self._make_short_dir_on_c_or_skip()
        with sign_fixtures.EphemeralSigner() as signer:
            rel_dir = long_dir / "Release Staging"
            rel_dir.mkdir()
            rel_short = short_path_for(rel_dir)
            base_zip = long_dir / "v0.1.1.zip"
            full_zip = rel_dir / "xc3-ns2-recomp-v0.1.2-preview-windows-x64.zip"
            inc_zip = rel_dir / "xc3-ns2-recomp-v0.1.2-preview-launcher-update.zip"
            worker_src = (ROOT / signing.WORKER).read_bytes()
            base_entries = {
                "BUILD_INFO.json": json.dumps({"launcher_version": "0.1.1-preview", "source_commit": "a" * 40}).encode(),
                signing.WORKER: worker_src,
            }
            full_entries = {
                "BUILD_INFO.json": json.dumps({"launcher_version": "0.1.2-preview", "source_commit": "b" * 40,
                                               "production_signing_configured": True}).encode(),
                signing.WORKER: worker_src,
            }
            sign_fixtures.make_zip(base_zip, base_entries)
            sign_fixtures.make_zip(full_zip, full_entries)
            base_sha = qol_fixtures.sha(base_zip.read_bytes())
            manifest_path = rel_dir / update.MANIFEST
            package_qol.author(short_path_for(base_zip), short_path_for(full_zip),
                               short_path_for(inc_zip) or (rel_short / inc_zip.name),
                               manifest_path, base_sha)
            (rel_dir / (update.SIGNATURE + ".pending")).write_bytes(signer.sign(manifest_path.read_bytes()))
            with mock.patch.object(signing, "embedded_keys", return_value={signer.public["key_id"]: (signer.public["modulus"], signer.public["exponent"])}):
                fp = signer.public["sha256"]
                self.assertEqual(signing.seal(rel_short, short_path_for(base_zip), base_sha, fp), "v0.1.2-preview")
                raw, _, keys, _ = signing.inspect_release(rel_short, short_path_for(base_zip), base_sha, fp)
                update.authenticate(raw, (rel_short / update.SIGNATURE).read_bytes(), keys)


class Bug004SteamIntegrationTests(unittest.TestCase):
    def test_shortcut_fields_repair_and_launcher_relocation(self):
        with tempfile.TemporaryDirectory(prefix="Ouroboros Steam Repair 日本 ") as td:
            root = Path(td)
            launcher1 = root / "Ouroboros v1"
            launcher2 = root / "Ouroboros v2"
            for d in (launcher1, launcher2):
                (d / "assets" / "branding").mkdir(parents=True)
                (d / "xc3-launcher.exe").write_bytes(b"exe")
                (d / "assets" / "branding" / "ouroboros.ico").write_bytes(b"ico")
            steam_dir = root / "Steam"
            (steam_dir / "userdata" / "24681357" / "config").mkdir(parents=True)
            (steam_dir / "steam.exe").write_bytes(b"steam")
            accts = steam.accounts([steam_dir])
            token = accts[0][0]
            res1 = steam.change(launcher1, token, "add", [steam_dir], running=lambda _: False)
            self.assertEqual(res1["code"], "steam_added")
            self.assertTrue(res1["verified"])
            self.assertEqual(res1["launch_options"], "--steam-play")

            db = steam_dir / "userdata" / "24681357" / "config" / "shortcuts.vdf"
            _, entries = steam.decode(db.read_bytes())
            fmap = {f.key.decode(): f for f in entries[0].value}
            orig_appid = struct.unpack("<I", fmap["appid"].value)[0]
            self.assertGreater(orig_appid, 0x80000000)
            for required_key in ("AppName", "Exe", "StartDir", "icon", "ShortcutPath", "LaunchOptions",
                                 "AllowDesktopConfig", "AllowOverlay", "OpenVR", "Devkit", "DevkitGameID",
                                 "DevkitOverrideAppID", "LastPlayTime", "FlatpakAppID", "tags"):
                self.assertIn(required_key, fmap)

            # User tweaks launch options in Steam; relocation must still repair existing shortcut and preserve appid!
            steam.set_field(entries[0].value, steam.Field(1, b"LaunchOptions", b"--custom\0"))
            db.write_bytes(steam.encode([steam.Field(0, b"shortcuts", entries)]))
            res2 = steam.change(launcher2, token, "add", [steam_dir], running=lambda _: False)
            self.assertEqual(res2["code"], "steam_updated")
            _, entries2 = steam.decode(db.read_bytes())
            self.assertEqual(len(entries2), 1)
            fmap2 = {f.key.decode(): f for f in entries2[0].value}
            self.assertEqual(struct.unpack("<I", fmap2["appid"].value)[0], orig_appid)
            self.assertEqual(fmap2["LaunchOptions"].value, b"--steam-play\0")
            self.assertIn(str(launcher2.resolve()), fmap2["Exe"].value.decode("utf-8"))

    @unittest.skipUnless(os.name == "nt" and shutil.which("dotnet"), "Windows .NET SDK required for real WPF launcher E2E test")
    def test_real_wpf_direct_launch_works_with_gui_open_and_tracks_lifetime(self):
        with tempfile.TemporaryDirectory(prefix="steam-e2e 日本 ") as td:
            root = Path(td)
            launcher_dir = root / "Launcher"
            game_dir = root / "Game Install"
            exefs = game_dir / "game-input/prepared/exefs"
            content = game_dir / "game-input/prepared/content/aoc/010074f013263009/romfs"
            media = game_dir / "media/bin"
            shaders = game_dir / "shaders"
            stub_src = root / "stub_src"
            for d in (launcher_dir, exefs, content, media, shaders, stub_src):
                d.mkdir(parents=True, exist_ok=True)

            # Build real WPF launcher into launcher_dir (framework-dependent for speed in test)
            r_pub = subprocess.run(
                ["dotnet", "publish", str(ROOT / "launcher" / "Ouroboros.csproj"),
                 "-c", "Release", "--self-contained", "false", "-o", str(launcher_dir), "--nologo"],
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(r_pub.returncode, 0)

            (stub_src / "xc3.csproj").write_text(
                '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType>'
                '<TargetFramework>net10.0</TargetFramework><AssemblyName>xc3</AssemblyName></PropertyGroup></Project>',
                encoding="utf-8",
            )
            (stub_src / "Program.cs").write_text(
                'using System;\nusing System.IO;\nusing System.Threading;\n'
                'File.WriteAllText(Path.Combine(Environment.CurrentDirectory, "stub_record.json"), '
                'System.Text.Json.JsonSerializer.Serialize(new { cwd = Environment.CurrentDirectory, args, '
                'win = Environment.GetEnvironmentVariable("XC3_WINDOWED"), '
                'path0 = (Environment.GetEnvironmentVariable("PATH") ?? "").Split(";")[0] }));\n'
                'Thread.Sleep(1200);\nEnvironment.Exit(7);\n',
                encoding="utf-8",
            )
            native_dir = game_dir / "link/native"
            native_dir.mkdir(parents=True)
            subprocess.run(
                ["dotnet", "publish", str(stub_src / "xc3.csproj"),
                 "-c", "Release", "--self-contained", "false", "-o", str(native_dir), "--nologo"],
                capture_output=True, text=True, check=True,
            )

            exe_path = native_dir / "xc3.exe"
            exe_sha = hashlib.sha256(exe_path.read_bytes()).hexdigest().lower()
            (exefs / "main.npdm").write_bytes(b"NPDM")
            (content / "bf3.ard").write_bytes(b"ARD")
            (media / "avcodec-63.dll").write_bytes(b"DLL")
            (shaders / "shaders.preload.pack").write_bytes(b"PACK")
            (game_dir / "controls.ini").write_text("[display]\n", encoding="utf-8")
            (game_dir / "nxrt.ini").write_text("[ouroboros]\nui_language = en-US\n", encoding="utf-8")
            (game_dir / "relr.tsv").write_text("0\n", encoding="utf-8")
            (game_dir / "ouroboros-install.json").write_text(json.dumps({
                "mode": "source-build", "version": "3.0.0", "program": "040074f013262001",
                "exe": str(exe_path), "exe_sha256": exe_sha,
                "media": str(media), "shader_pack": str(shaders / "shaders.preload.pack"),
                "exefs": str(exefs), "content": str(game_dir / "game-input/prepared/content"),
            }), encoding="utf-8")
            (launcher_dir / "launcher.paths.json").write_text(json.dumps({
                "Root": str(game_dir), "Worker": "", "Python": "", "Release": "", "Media": "", "Shaders": "", "Encoder": "",
            }), encoding="utf-8")
            (launcher_dir / "launcher.user.json").write_text(json.dumps({
                "Folder": str(game_dir), "UiLanguage": "en-US",
            }), encoding="utf-8")

            env = {**os.environ, "OUROBOROS_HEADLESS": "1"}
            launcher_exe = str(launcher_dir / "xc3-launcher.exe")

            # 1. Start GUI launcher first (previously silently blocked --steam-play with exit 0!)
            gui = subprocess.Popen([launcher_exe], cwd=str(launcher_dir), env=env)
            try:
                time.sleep(1.5)
                t0 = time.monotonic()
                res = subprocess.run([launcher_exe, "--steam-play", "--extra-steam-flag"], cwd=str(launcher_dir),
                                     env=env, capture_output=True, text=True, timeout=20)
                dt = time.monotonic() - t0
                self.assertEqual(res.returncode, 7, msg=res.stderr)
                self.assertGreaterEqual(dt, 1.0)
                rec = json.loads((game_dir / "stub_record.json").read_text(encoding="utf-8"))
                self.assertEqual(Path(rec["cwd"]).resolve(), game_dir.resolve())
                self.assertEqual([str(Path(a).resolve()) for a in rec["args"]],
                                 [str(exefs.resolve()), str((game_dir / "game-input/prepared/content").resolve())])
                self.assertEqual(rec["win"], "1")
                self.assertEqual(Path(rec["path0"]).resolve(), media.resolve())
                self.assertTrue((game_dir / "logs/steam-launch.log").is_file())
            finally:
                gui.terminate()
                gui.wait(timeout=5)

            # 2. Invalid install directory returns actionable error code 1 cleanly without hanging
            bad = subprocess.run([launcher_exe, "--launch-game", "--install-dir", str(root / "missing")],
                                 cwd=str(launcher_dir), env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(bad.returncode, 1)
            self.assertIn("Selected installation folder does not exist", bad.stderr)


if __name__ == "__main__":
    unittest.main()
