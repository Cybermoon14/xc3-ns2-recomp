import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from audit_nup import SUPER, TOC, PACKAGE, DIR, FILE, audit
from compare_nso import normalize


def write_fixture(path, *, corrupt_index=False, corrupt_payload=False, malformed_child=False):
    payload = b"NSO0" + bytes(252)
    pool = b"programexefsmain"
    package = PACKAGE.pack(1, 0, 2, 0xFFFFFFFF, 0, 1, 1, 0, 0, 0, 0, bytes(20))
    directories = b"".join(DIR.pack(*row) for row in
                           ((0, 0, 0, 1, 0), (0, 7, 1, 1, 0), (7, 5, 2, 1, 0)))
    children = struct.pack("<III", 1, 2, 99 if malformed_child else 3)
    pool_offset = TOC.size + len(package) + len(directories) + FILE.size + len(children)
    toc_size = pool_offset + len(pool)
    blob = (SUPER.size + toc_size + 15) & ~15
    file = FILE.pack(12, 4, len(payload), blob, len(payload), hashlib.sha256(payload).digest(),
                     0, 0, 0, bytes(12))
    toc = TOC.pack(b"TOC\x01", 1, 3, 1, pool_offset, len(pool), 0)
    toc += package + directories + file + children + pool
    digest = bytes(32) if corrupt_index else hashlib.sha256(toc).digest()
    header = SUPER.pack(b"NUP\x01", SUPER.size, 1, SUPER.size, len(toc), digest,
                        blob, blob + len(payload), 1, 0, bytes(16), bytes(32))
    stored = payload[:-1] + b"\xff" if corrupt_payload else payload
    path.write_bytes(header + toc + bytes(blob - SUPER.size - len(toc)) + stored)


class NupTests(unittest.TestCase):
    def test_nested_exefs_verified_and_staged(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "example.nup"
            staging = Path(temp) / "staging"
            write_fixture(archive)
            package, = audit(archive, staging)["packages"]
            self.assertEqual(package["exefs_path"], "program/exefs")
            self.assertTrue(package["exefs"][0]["payload_verified"])
            self.assertEqual(len(list(staging.glob("*/main"))), 1)
            self.assertFalse((Path(temp) / "main").exists())

    def test_rejects_invalid_toc_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "example.nup"
            write_fixture(archive, corrupt_index=True)
            with self.assertRaisesRegex(ValueError, "TOC SHA-256"):
                audit(archive)

    def test_rejects_invalid_payload_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "example.nup"
            write_fixture(archive, corrupt_payload=True)
            with self.assertRaisesRegex(ValueError, "payload integrity"):
                audit(archive)

    def test_rejects_invalid_child_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "example.nup"
            write_fixture(archive, malformed_child=True)
            with self.assertRaisesRegex(ValueError, "invalid child"):
                audit(archive)


class NormalizeTests(unittest.TestCase):
    def test_removes_only_branch_displacement(self):
        encode = lambda word: struct.pack("<I", word)
        self.assertEqual(normalize(encode(0x94000004)), normalize(encode(0x9400000A)))
        self.assertNotEqual(normalize(encode(0x94000004)), normalize(encode(0x14000004)))
        self.assertNotEqual(normalize(encode(0x34000020)), normalize(encode(0x34000021)))
        self.assertNotEqual(normalize(encode(0x90000000)), normalize(encode(0x90000001)))
