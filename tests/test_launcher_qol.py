"""Isolated updater, process and Steam regression fixtures."""
from contextlib import contextmanager
import base64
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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"launcher"))
import qol_steam as steam
import qol_transaction as transaction
import qol_update as update

TAG = "v0.1.3-preview.2"
BASE = "0.1.2-preview"
COMMIT = "b"*40


def encode(value):
    return json.dumps(value).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def preview(tag, assets=None, **extra):
    return {"tag_name": tag, "draft": False, "prerelease": True, "published_at": "2026-12-09T00:00:00Z",
            "body": "Example notes", "assets": assets or [{"name": f"xc3-ns2-recomp-{tag}-windows-x64.zip"}], **extra}


def sign_fixture(payload):
    code = """
$rsa = [System.Security.Cryptography.RSA]::Create(2048)
$p = $rsa.ExportParameters($false)
$s = $rsa.SignData([Convert]::FromBase64String($env:OUROBOROS_TEST_PAYLOAD),
[System.Security.Cryptography.HashAlgorithmName]::SHA256,
[System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
@{m=[Convert]::ToBase64String($p.Modulus); e=[Convert]::ToBase64String($p.Exponent);
  s=[Convert]::ToBase64String($s)} | ConvertTo-Json -Compress
$rsa.Dispose()
"""
    result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", code], check=True,
        capture_output=True, env={**os.environ, "OUROBOROS_TEST_PAYLOAD": base64.b64encode(payload).decode()})
    fixture = json.loads(result.stdout)
    keys = {"test": (fixture["m"], fixture["e"])}
    detached = encode({"key_id": "test", "algorithm": "rsa-pkcs1-sha256", "signature": fixture["s"]})
    return detached, keys


class Discovery(unittest.TestCase):
    def test_incorrect_api_order_latest_preview_draft_and_stable(self):
        old = preview("v0.1.3-preview.1")
        wanted = preview("v0.1.3-preview.10")
        draft = preview("v0.1.8-preview")
        stable = preview("v0.1.9")
        draft["draft"] = True
        stable["prerelease"] = False
        data = update.published_release(BASE, lambda url: encode([draft, old, stable, wanted]))
        self.assertEqual(data["tag"], wanted["tag_name"])
        self.assertEqual(data["code"], "available")
        self.assertEqual(update.published_release(BASE, lambda url: encode([preview(f"v{BASE}")]))["code"], "up_to_date")

    def test_offline_api_and_rate_limit(self):
        import urllib.error
        url = update.API
        for error, expected in ((urllib.error.URLError("offline"), "offline"),
                                (urllib.error.HTTPError(url, 500, "", {}, None), "api_error"),
                                (urllib.error.HTTPError(url, 429, "", {"Retry-After": "10"}, None), "rate_limited")):
            with mock.patch.object(update.urllib.request, "build_opener") as factory:
                factory.return_value.open.side_effect = error
                with self.assertRaises(update.UpdateError) as result:
                    update.fetch(url)
                self.assertEqual(result.exception.code, expected)
        self.assertFalse(update.permitted_url("https://github.com.evil.invalid/Cybermoon14"))
        self.assertFalse(update.permitted_url("https://github.com/other/repo/releases/download/v/asset.zip"))
        self.assertTrue(update.permitted_url("https://release-assets.githubusercontent.com/example"))

    def test_json_duplicate_schema_and_missing_signing(self):
        with self.assertRaises(update.UpdateError):
            update.parse(b'{"schema":1,"schema":2}')
        with self.assertRaises(update.UpdateError):
            update.manifest(b'{"schema":2}', TAG)
        with self.assertRaisesRegex(update.UpdateError, "signing_unavailable"):
            update.authenticate(b"{}", b"{}", keys={})

    @unittest.skipUnless(os.name == "nt" and shutil.which("pwsh"), "Windows PowerShell 7 required")
    def test_actual_cng_signature_valid_and_tampered(self):
        payload = b"independent signature fixture"
        detached, keys = sign_fixture(payload)
        update.authenticate(payload, detached, keys)
        with self.assertRaisesRegex(update.UpdateError, "bad_signature"):
            update.authenticate(payload+b"!", detached, keys)


class UpdateTransaction(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="Ouroboros isolated 日本 ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.old = {"BUILD_INFO.json": encode({"launcher_version": BASE}), "xc3-launcher.exe": b"old launcher"}
        self.new = {"BUILD_INFO.json": encode({"launcher_version": TAG[1:], "source_commit": COMMIT}),
                    "xc3-launcher.exe": b"new launcher"}
        for name, data in self.old.items():
            (self.root/name).write_bytes(data)
        (self.root/"launcher").mkdir()
        for name in transaction.WORKER:
            (self.root/"launcher"/name).write_bytes(b"isolated fixture")
        self.config = self.root/"launcher.user.json"
        self.config.write_bytes(b"user-selected scope")
        self.game = self.root.parent/f"{self.root.name} fixture game"
        self.game.mkdir()
        self.addCleanup(shutil.rmtree, self.game)
        for name in ("save.dat", "shader.pack", "native.obj", "nxrt.ini", "original.nup", "controls.ini"):
            (self.game/name).write_bytes(name.encode())
        self.keys = {"fixture": ("", "")}
        self.check_signature = mock.patch.object(update, "authenticate")
        self.check_signature.start()
        self.addCleanup(self.check_signature.stop)
        self.check_game = mock.patch.object(transaction, "is_process_running", return_value=False)
        self.check_game.start()
        self.addCleanup(self.check_game.stop)

    def fixture(self, kind="incremental", extra=None):
        output = io.BytesIO()
        contents = dict(self.new)
        contents.update(extra or {})
        with zipfile.ZipFile(output, "w") as z:
            for name, data in contents.items():
                z.writestr(name, data)
        packet = output.getvalue()
        asset = {"name": "fixture.zip", "kind": kind, "from": [BASE], "size": len(packet), "sha256": sha(packet),
                 "files": [{"path": name, "size": len(data), "sha256": sha(data),
                            "previous": sha(self.old[name]) if name in self.old else None}
                           for name, data in self.new.items()]}
        meta = {"schema": 1, "platform": "windows-x64", "min_updater": BASE, "version": TAG, "source_commit": COMMIT,
                "compatibility": {"scope": "launcher", "migrations": [], "invalidates": [], "rollback": "copy-before-replace"},
                "assets": [asset]}
        return packet, asset, meta

    def prepare(self, kind="incremental", extra=None, cancel=lambda: False, override=None, transform=None, sign=False):
        packet, asset, meta = self.fixture(kind, extra)
        raw = encode(meta)
        signature = b"fixture signature"
        if sign:
            self.check_signature.stop()
            signature, self.keys = sign_fixture(raw)
        listing = preview(TAG, [{key: asset[key] for key in ("name","size")}, {"name": update.MANIFEST},
                                {"name": update.SIGNATURE}])
        def fetcher(url):
            if url.startswith(update.API):
                return encode([listing])
            return raw if url.endswith(update.MANIFEST) else signature
        @contextmanager
        def opener(url):
            response = transform(packet) if transform else packet
            yield io.BytesIO(response)
        return transaction.prepare(self.root, TAG, asset["name"], asset["sha256"], cancel, lambda *args: None,
                                   fetcher=fetcher, opener=override or opener, keys=self.keys)

    def start(self, journal, args=()):
        if args:
            transaction.json_write(journal.directory/"ack.json", {"token": args[1]})
        return mock.Mock(poll=mock.Mock(return_value=None))

    def apply(self, **kwargs):
        return transaction.update_helper(self.root, 123, keys=self.keys, wait=lambda *args: None,
            start=kwargs.pop("start", self.start), running=lambda _: False, **kwargs)

    def test_signed_incremental_and_data_preservation(self):
        state = self.prepare()
        self.assertEqual(state["state"], "Staged")
        outcome = self.apply()
        self.assertEqual(outcome["state"], "Committed")
        self.assertEqual((self.root/"xc3-launcher.exe").read_bytes(), self.new["xc3-launcher.exe"])
        self.assertEqual(self.config.read_bytes(), b"user-selected scope")
        self.assertEqual({p.name: p.read_bytes() for p in self.game.iterdir()},
                         {p.name: p.name.encode() for p in self.game.iterdir()})

    @unittest.skipUnless(os.name == "nt" and shutil.which("pwsh"), "Windows PowerShell 7 required")
    def test_signed_fixture_end_to_end(self):
        self.prepare(sign=True)
        self.assertEqual(self.apply()["state"], "Committed")
        self.assertEqual(self.config.read_bytes(), b"user-selected scope")

    def test_full_fallback_replaces_only_signed_launcher_files(self):
        self.prepare("full", extra={"toolchain/runtime cache.dat": b"outside managed update"})
        self.assertEqual(self.apply()["state"], "Committed")
        self.assertFalse((self.root/"toolchain").exists())

    def test_prechecked_hashes_reuse_unchanged_local_files(self):
        _, asset, _ = self.fixture()
        (self.root/"xc3-launcher.exe").write_bytes(self.new["xc3-launcher.exe"])
        self.assertEqual([entry["path"] for entry in transaction.operations(self.root, asset)], ["BUILD_INFO.json"])

    def test_insufficient_space_cancel_and_bad_hash(self):
        with mock.patch.object(transaction.shutil, "disk_usage", return_value=mock.Mock(free=1)):
            with self.assertRaisesRegex(update.UpdateError, "insufficient_space"):
                self.prepare()
        with self.assertRaisesRegex(update.UpdateError, "canceled"):
            self.prepare(cancel=lambda: True)
        with self.assertRaisesRegex(update.UpdateError, "incorrect_hash"):
            self.prepare(transform=lambda packet: b"\0"*len(packet))
        self.assertEqual((self.root/"xc3-launcher.exe").read_bytes(), self.old["xc3-launcher.exe"])

    def test_interrupted_download_leaves_no_partial(self):
        @contextmanager
        def broken(url):
            class Body:
                def read(self, size):
                    raise ConnectionError("fixture")
            yield Body()
        with self.assertRaises(ConnectionError):
            self.prepare(override=broken)
        self.assertFalse((self.root/transaction.LOCAL/"package.partial").exists())

    def test_running_game_and_concurrent_lock(self):
        with mock.patch.object(transaction, "is_process_running", return_value=True):
            with self.assertRaisesRegex(update.UpdateError, "game_running"):
                self.prepare()
        journal = transaction.Journal(self.root, create=True)
        with transaction.lock(journal.directory):
            with self.assertRaisesRegex(update.UpdateError, "update_busy"):
                self.prepare()

    def test_unsafe_archive_and_unmanaged_manifest(self):
        for entry in ("../settings.ini", "C:/target.txt", "assets/a:b", "launcher/aux.py",
                      "BUILD_INFO.JSON"):
            with self.subTest(entry=entry), self.assertRaises(update.UpdateError):
                self.prepare("full", extra={entry: b"fixture"})
        _, _, meta = self.fixture()
        meta["assets"][0]["files"][0]["path"] = "launcher.user.json"
        with self.assertRaises(update.UpdateError):
            update.manifest(encode(meta), TAG)

    @unittest.skipUnless(os.name == "nt" and shutil.which("pwsh"), "Windows junction fixture")
    def test_reparse_point_cannot_redirect_a_managed_file(self):
        other = self.game / "external fixture"
        other.mkdir()
        sentinel = other / "ouroboros.ico"
        sentinel.write_bytes(b"original")
        link = self.root / "assets/branding"
        link.parent.mkdir()
        script = "New-Item -ItemType Junction -Path $env:QOL_LINK -Target $env:QOL_TARGET | Out-Null"
        subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script], check=True, capture_output=True,
                       env={**os.environ, "QOL_LINK": str(link), "QOL_TARGET": str(other)})
        try:
            self.new["assets/branding/ouroboros.ico"] = b"synthetic replacement"
            with self.assertRaises(update.UpdateError) as result:
                self.prepare()
            self.assertEqual(result.exception.code, "unsafe_path")
            self.assertEqual(sentinel.read_bytes(), b"original")
        finally:
            link.rmdir()

    def test_locked_replacement_restores_previous_bytes(self):
        self.prepare()
        def replace(path, source=None):
            if path.name == "xc3-launcher.exe":
                raise PermissionError("locked synthetic executable")
            transaction.atomic_data(path, source=source)
        result = self.apply(replace=replace)
        self.assertEqual(result["state"], "Rolled back")
        self.assertEqual((self.root/"BUILD_INFO.json").read_bytes(), self.old["BUILD_INFO.json"])

    def test_failed_startup_rolls_back(self):
        self.prepare()
        def fail(journal, args=()):
            return mock.Mock(poll=mock.Mock(return_value=2))
        self.assertEqual(self.apply(start=fail)["state"], "Rolled back")
        self.assertEqual((self.root/"xc3-launcher.exe").read_bytes(), self.old["xc3-launcher.exe"])

    def test_process_termination_then_recovery_is_idempotent(self):
        class PowerLoss(BaseException):
            pass
        self.prepare()
        def interrupted(path, source=None):
            transaction.atomic_data(path, source=source)
            raise PowerLoss()
        with self.assertRaises(PowerLoss):
            self.apply(replace=interrupted)
        self.assertEqual(transaction.Journal(self.root).data["state"], "Applying")
        for _ in range(2):
            report = transaction.recover(self.root, self.keys, start=self.start, running=lambda _: False)
            self.assertEqual(report["state"], "Rolled back")
        self.assertEqual((self.root/"BUILD_INFO.json").read_bytes(), self.old["BUILD_INFO.json"])

    def test_actual_windows_process_exit_wait(self):
        with subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(.55)"]) as process:
            transaction.wait_launcher(process.pid, Path(sys.executable))
            self.assertIsNotNone(process.poll())


class SteamFixtures(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="Ouroboros Steam 日本 ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.launcher = self.root/"Launcher"
        self.launcher.mkdir()
        (self.launcher/"xc3-launcher.exe").write_bytes(b"fixture")
        self.steam = self.root/"Steam Library"
        for user in ("12345678","98765432"):
            (self.steam/"userdata"/user/"config").mkdir(parents=True)
        (self.steam/"steam.exe").write_bytes(b"fixture")
        self.db = self.steam/"userdata/12345678/config/shortcuts.vdf"
        self.keys = steam.accounts([self.steam])
        self.token = self.keys[0][0]

    def test_missing_standard_nonstandard_and_multiple_accounts(self):
        self.assertEqual(steam.steam_accounts([])["code"], "steam_unavailable")
        ordinary = self.root/"Steam"
        ordinary.mkdir()
        (ordinary/"steam.exe").touch()
        (ordinary/"userdata/11111/config").mkdir(parents=True)
        self.assertEqual(len(steam.steam_accounts([ordinary])["accounts"]), 1)
        self.assertEqual(len(self.keys), 2)
        self.assertNotEqual(*[key for key, _, _ in self.keys])

    def test_empty_missing_update_duplicate_and_remove(self):
        def run(action, root=None):
            return steam.change(root or self.launcher, self.token, action, [self.steam], running=lambda _: False)["code"]
        self.assertEqual(run("add"), "steam_added")
        self.assertEqual(run("add"), "steam_up_to_date")
        self.assertEqual(run("status"), "steam_present")
        other = self.root/"New Launcher 日本"
        other.mkdir()
        (other/"xc3-launcher.exe").touch()
        self.assertEqual(run("add",other), "steam_updated")
        backup = self.db.with_name("shortcuts.ouroboros-backup.vdf")
        self.assertTrue(backup.is_file())
        tree, entries = steam.decode(self.db.read_bytes())
        self.assertEqual(len(entries), 1)
        self.assertIn(str(other.resolve()), steam.strings(entries[0].value, b"exe")[0])
        self.assertEqual(run("remove"), "steam_removed")
        self.assertEqual(run("status"), "steam_absent")
        self.db.write_bytes(b"")
        self.assertEqual(run("add"), "steam_added")

    def test_unrelated_and_unknown_fields_are_preserved(self):
        other = steam.Field(0,b"4",[steam.Field(1,b"appname",b"Other Game\0"),
                                    steam.Field(7,b"UnknownFlag",struct.pack("<Q",123456)),
                                    steam.Field(0,b"UnknownObject",[steam.Field(1,b"weird",b"\xff\0")])])
        raw = steam.encode([steam.Field(0,b"shortcuts",[other])])
        self.db.write_bytes(raw)
        steam.change(self.launcher,self.token,"add",[self.steam],running=lambda _:False)
        _, entries = steam.decode(self.db.read_bytes())
        self.assertEqual(steam.encode([entries[0]]),steam.encode([other]))
        steam.change(self.launcher,self.token,"remove",[self.steam],running=lambda _:False)
        self.assertEqual(self.db.read_bytes(),raw)

    def test_corrupt_database_and_running_steam_are_untouched(self):
        self.db.write_bytes(b"\x00truncated")
        for active, expected in ((True,"steam_running"),(False,"steam_invalid")):
            with self.assertRaises(update.UpdateError) as result:
                steam.change(self.launcher,self.token,"add",[self.steam],running=lambda _:active)
            self.assertEqual(result.exception.code, expected)
        self.assertEqual(self.db.read_bytes(),b"\x00truncated")
        self.assertFalse(self.db.with_name("shortcuts.ouroboros-backup.vdf").exists())


if __name__ == "__main__":
    unittest.main()
