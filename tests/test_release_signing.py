"""Production-format verification using ephemeral RSA trust and no owner credentials."""
from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "launcher"), str(ROOT / "scripts/signing"), str(ROOT / "tests")]
import package_qol
import qol_transaction as Tx
import qol_update as U
import release_assets as signing
import test_launcher_qol as fixtures

BASE, TAG = "0.1.1-preview", "v0.1.2-preview"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class EphemeralSigner:
    """The test process exports only public metadata and signatures."""
    SCRIPT = """
$rsa = [System.Security.Cryptography.RSA]::Create(3072)
try {
  $pub = $rsa.ExportParameters($false)
  $spki = $rsa.ExportSubjectPublicKeyInfo()
  $fingerprint = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($spki)).ToLowerInvariant()
  @{algorithm='rsa-pkcs1-sha256'; key_id='ouroboros-'+$fingerprint.Substring(0,24); sha256=$fingerprint;
    modulus=[Convert]::ToBase64String($pub.Modulus); exponent=[Convert]::ToBase64String($pub.Exponent)} |
    ConvertTo-Json -Compress
  while (($line = [Console]::ReadLine()) -ne $null) {
    $data = [Convert]::FromBase64String($line)
    [Convert]::ToBase64String($rsa.SignData($data,
        [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1))
  }
} finally { $rsa.Dispose() }
"""

    def __enter__(self):
        self.proc = subprocess.Popen(["pwsh", "-NoProfile", "-NonInteractive", "-Command", self.SCRIPT],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.public = json.loads(self.proc.stdout.readline())
        return self

    def sign(self, raw):
        self.proc.stdin.write(base64.b64encode(raw).decode("ascii") + "\n")
        self.proc.stdin.flush()
        value = self.proc.stdout.readline().strip()
        if not value:
            raise RuntimeError("Ephemeral signer returned no detached signature.")
        return json.dumps({"key_id": self.public["key_id"], "algorithm": self.public["algorithm"],
                           "signature": value}).encode("ascii")

    def __exit__(self, *ignored):
        self.proc.stdin.close()
        self.proc.wait(timeout=10)
        self.proc.stdout.close()


def make_zip(path, entries):
    checks = "".join(f"{sha(blob)}  {name}\n" for name, blob in sorted(entries.items())).encode("utf-8")
    with zipfile.ZipFile(path, "w") as archive:
        for name, blob in entries.items():
            archive.writestr(name, blob)
        archive.writestr("SHA256SUMS.txt", checks)


class PackageOmissionTests(unittest.TestCase):
    def test_only_the_pinned_cmake_store_test_certificate_can_be_omitted(self):
        name, size, digest = package_qol.CMAKE_STORE_TEMPLATE
        missing = {name.casefold(): (name, size, digest)}
        self.assertEqual(package_qol.unsupported_removals(missing, {}), set())
        for other in ((name, size, "0" * 64), ("toolchain/required.dat", size, digest)):
            with self.subTest(name=other[0], digest=other[2]):
                self.assertEqual(package_qol.unsupported_removals({other[0].casefold(): other}, {}), {other[0]})


@unittest.skipUnless(sys.platform == "win32" and shutil.which("pwsh"), "Windows CNG and PowerShell required")
class ProductionFormatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signer = cls.enterClassContext(EphemeralSigner())

    def setUp(self):
        space = self.enterContext(tempfile.TemporaryDirectory(prefix="signing public fixture "))
        self.root = Path(space)
        self.candidate = self.root / "candidate"
        self.candidate.mkdir()
        self.src = self.root / "src"
        self.worker = self.src / signing.WORKER
        self.worker.parent.mkdir(parents=True)
        self.worker.write_text("TRUSTED_KEYS = {}\n", encoding="utf-8")
        self.public = self.root / "publisher-key.public.json"
        self.public.write_text(json.dumps(self.signer.public), encoding="utf-8")
        self.fingerprint = self.signer.public["sha256"]
        self.sign_key = signing.approve_public(self.public, self.fingerprint, self.worker)
        self.enterContext(mock.patch.object(signing, "ROOT", self.src))
        self.baseline = self.root / "old.zip"
        self.full = self.candidate / signing.FULL_NAME.format(tag=TAG)
        self.delta = self.candidate / signing.DELTA_NAME.format(tag=TAG)
        self.manifest = self.candidate / U.MANIFEST
        self.pending = self.candidate / signing.PENDING
        self.sig = self.candidate / U.SIGNATURE
        previous = {"BUILD_INFO.json": json.dumps({"launcher_version": BASE}).encode(),
                    signing.WORKER: b"TRUSTED_KEYS = {}\n", "xc3-launcher.exe": b"fixture former",
                    "toolchain/immutable.dat": b"same dependency"}
        next_release = dict(previous, **{"BUILD_INFO.json": json.dumps({
            "launcher_version": TAG[1:], "source_commit": "a" * 40, "production_signing_configured": True}).encode(),
            signing.WORKER: self.worker.read_bytes(), "xc3-launcher.exe": b"fixture successor"})
        make_zip(self.baseline, previous)
        make_zip(self.full, next_release)
        self.checksum = U.digest(self.baseline)
        package_qol.author(self.baseline, self.full, self.delta, self.manifest, self.checksum)

    def args(self):
        return self.candidate, self.baseline, self.checksum, self.fingerprint

    def test_owner_public_pin_matches_dotnet_and_is_idempotent(self):
        self.assertEqual(self.sign_key, self.signer.public["key_id"])
        self.assertEqual(signing.approve_public(self.public, self.fingerprint, self.worker), self.sign_key)
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            signing.approve_public(self.public, "f" * 64, self.worker)
        extra = dict(self.signer.public, private="forbidden")
        self.public.write_text(json.dumps(extra), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "public JSON"):
            signing.approve_public(self.public, self.fingerprint, self.worker)

    def test_production_format_signature_is_accepted_and_checksum_write_recoverable(self):
        raw = self.manifest.read_bytes()
        self.pending.write_bytes(self.signer.sign(raw))
        self.assertEqual(signing.seal(*self.args()), TAG)
        _, _, keys, payloads = signing.inspect_release(*self.args())
        U.authenticate(raw, self.sig.read_bytes(), keys)
        sums = self.candidate / "SHA256SUMS.txt"
        self.assertEqual(sums.read_text(), signing.checksum_list(self.candidate, payloads))
        sums.unlink()
        self.assertEqual(signing.seal(*self.args()), TAG)
        self.assertEqual(sums.read_text(), signing.checksum_list(self.candidate, payloads))

    def test_modified_manifest_and_modified_package_are_rejected(self):
        raw = self.manifest.read_bytes()
        self.pending.write_bytes(self.signer.sign(raw))
        self.manifest.write_bytes(raw + b"\n")
        with self.assertRaisesRegex(ValueError, "bad_signature"):
            signing.seal(*self.args())
        self.assertFalse(self.sig.exists())
        self.manifest.write_bytes(raw)
        with self.delta.open("ab") as stream:
            stream.write(b"tampering")
        with self.assertRaisesRegex(ValueError, "payload failed"):
            signing.seal(*self.args())
        self.assertFalse(self.sig.exists())

    def test_foreign_and_corrupted_signatures_never_finalize(self):
        raw = self.manifest.read_bytes()
        with EphemeralSigner() as foreign:
            self.pending.write_bytes(foreign.sign(raw))
        with self.assertRaisesRegex(ValueError, "bad_signature"):
            signing.seal(*self.args())
        replacement = json.loads(self.signer.sign(raw))
        changed = bytearray(base64.b64decode(replacement["signature"]))
        changed[-1] ^= 1
        replacement["signature"] = base64.b64encode(changed).decode("ascii")
        self.pending.write_text(json.dumps(replacement), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "bad_signature"):
            signing.seal(*self.args())
        self.assertFalse(self.sig.exists())

    def test_manifest_cannot_claim_same_or_newer_base(self):
        data = json.loads(self.manifest.read_bytes())
        for asset in data["assets"]:
            asset["from"] = ["v0.1.2-preview", "v0.1.3-preview"]
        with self.assertRaisesRegex(ValueError, "Invalid version ordering"):
            U.manifest(json.dumps(data).encode(), TAG)


class SteamPersistence(unittest.TestCase):
    def test_existing_shortcut_is_identical_after_in_place_launcher_replacement(self):
        test = fixtures.SteamFixtures()
        test.setUp()
        try:
            steam = fixtures.steam
            steam.change(test.launcher, test.token, "add", [test.steam], running=lambda _: False)
            previous = test.db.read_bytes()
            executable = test.launcher / Tx.EXE
            Tx.atomic_data(executable, data=b"synthetic verified successor")
            report = steam.change(test.launcher, test.token, "status", [test.steam], running=lambda _: False)
            self.assertEqual(report["code"], "steam_present")
            self.assertEqual(test.db.read_bytes(), previous)
            self.assertIn(b"--steam-play", previous)
        finally:
            test.doCleanups()


class ApplyVersionGuard(unittest.TestCase):
    def test_pending_update_cannot_downgrade_after_local_installation_changes(self):
        fixture = fixtures.UpdateTransaction()
        fixture.setUp()
        try:
            fixture.prepare()
            newer = json.dumps({"launcher_version": "0.1.9-preview"}).encode("utf-8")
            path = fixture.root / "BUILD_INFO.json"
            path.write_bytes(newer)
            state = fixture.apply()
            self.assertEqual(state["state"], "Rolled back")
            self.assertEqual(state["error"], "downgrade_blocked")
            self.assertEqual(path.read_bytes(), newer)
            self.assertEqual((fixture.root / Tx.EXE).read_bytes(), fixture.old[Tx.EXE])
        finally:
            fixture.doCleanups()


if __name__ == "__main__":
    unittest.main()
