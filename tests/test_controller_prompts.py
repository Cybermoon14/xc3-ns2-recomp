"""Structural regression tests for the local XC3 controller prompt pipeline."""
import io
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from patch_r6_romfs import patch
from prepare_controller_prompts import CORE, cell_size, decode_record, encode_record, import_archive, source_column
from wilay_prompts import address, mip_layout, read_textures


def make_wilay():
    data = bytearray(8192)
    struct.pack_into("<4sI",data,0,b"LAHD",10003)
    struct.pack_into("<I",data,0x24,0x80)
    struct.pack_into("<2I",data,0x80,24,1)
    struct.pack_into("<3I",data,0x98,1000,4096-0x80,4096)
    struct.pack_into("<9I4s",data,8192-40,0,0,8,8,1,1,77,2,10001,b"LBIM")
    return data


class ControllerPromptTests(unittest.TestCase):
    def test_layout_bounds(self):
        raw=make_wilay()
        entries=read_textures(raw)
        self.assertEqual(list(entries),[1000])
        self.assertEqual([i[1:3] for i in mip_layout(entries[1000])],[(8,8),(4,4)])
        for at in (0,0x24,0x9c,len(raw)-4):
            broken=bytearray(raw)
            struct.pack_into("<I",broken,at,0xffffffff)
            with self.subTest(at=at), self.assertRaises(ValueError):
                read_textures(broken)

    def test_tiled_blocks_are_distinct_and_bounded(self):
        locations={address(x,y,3,2,16) for y in range(21) for x in range(12)}
        self.assertEqual(len(locations),252)
        self.assertTrue(all(0 <= pos < 6144 and pos%16 == 0 for pos in locations))

    def test_face_columns_follow_guest_positions(self):
        self.assertEqual([source_column("pc",0,i) for i in range(8)],[0,1,2,3,5,4,7,6])
        self.assertEqual([source_column("nintendo",0,i) for i in range(8)],list(range(8)))
        self.assertEqual([source_column("pc",1,i) for i in range(8)],list(range(8)))

    def test_dlc_font_cell_size(self):
        from types import SimpleNamespace
        self.assertEqual(cell_size("font_icon.wilay",SimpleNamespace(width=384,height=560)),(48,56))

    def test_xbc1_round_trip_both_codecs(self):
        from types import SimpleNamespace
        raw=b"test payload " * 25
        crc=tuple(range(256))
        for codec in (1,3):
            header=struct.pack("<4s4I28s",b"xbc1",codec,0,0,0,b"icon_button.wilay")
            packed=encode_record(header,raw,crc)
            record=SimpleNamespace(offset=0,size=len(packed),packed=len(packed)-48,decoded=len(raw),flags=2)
            with self.subTest(codec=codec):
                self.assertEqual(decode_record(io.BytesIO(packed),record,crc)[1],raw)
                damaged=bytearray(packed)
                damaged[16]^=1
                with self.assertRaises(ValueError):
                    decode_record(io.BytesIO(damaged),record,crc)

    def test_reject_unverified_archive_and_changed_romfs_source(self):
        with tempfile.TemporaryDirectory() as name:
            folder=Path(name)
            (folder/"ps4buttons.7z").write_bytes(b"untrusted")
            with self.assertRaisesRegex(ValueError,"Unverified mod archive"):
                import_archive(folder,"ps4")
        with self.assertRaisesRegex(ValueError,"patch anchor"):
            patch("unrecognized RomFS source")

    @unittest.skipUnless(os.environ.get("OUROBOROS_R6_MOD_ARCHIVES"),"Private mod archives unavailable")
    def test_real_archive_inventory(self):
        for profile,count in (("ps4",19),("ps5",19),("xbox",3)):
            with self.subTest(profile=profile):
                inventory=import_archive(Path(os.environ["OUROBOROS_R6_MOD_ARCHIVES"]),profile)
                self.assertEqual(len(inventory),count)
                self.assertTrue(set(CORE).issubset(inventory))
                for asset in inventory.values():
                    self.assertTrue(read_textures(asset))
