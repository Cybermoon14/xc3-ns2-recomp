"""Regression tests for Project Ouroboros Premium Launcher & Unified Branding."""
from __future__ import annotations

import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ARTWORK = ROOT / "assets/branding/ouroboros-logo.png"
ICO = ROOT / "assets/branding/ouroboros.ico"
RC_FILE = ROOT / "resources/windows/xc3.rc"
LAUNCHER_EXE = ROOT / "release-launcher-premium/xc3-launcher.exe"
BRANDED_GAME_EXE = ROOT / "builds/branded-native/native/xc3.exe"

APPROVED_ARTWORK_SHA256 = "3861c583e861a810499ced5461c2bd04bf4c102f983fa634468c0a89989356f6"
EXPECTED_ICON_SIZES = [16, 24, 32, 48, 64, 96, 128, 256]


def _pe_icon_sizes(exe_path: Path) -> list[int]:
    k32 = ctypes.windll.kernel32
    k32.LoadLibraryExW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_uint32]
    k32.LoadLibraryExW.restype = ctypes.c_void_p
    k32.FreeLibrary.argtypes = [ctypes.c_void_p]
    k32.FindResourceW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    k32.FindResourceW.restype = ctypes.c_void_p
    k32.LoadResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.LoadResource.restype = ctypes.c_void_p
    k32.LockResource.argtypes = [ctypes.c_void_p]
    k32.LockResource.restype = ctypes.c_void_p
    k32.SizeofResource.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.SizeofResource.restype = ctypes.c_uint32
    ENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)
    k32.EnumResourceNamesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ENUMPROC, ctypes.c_void_p]
    k32.EnumResourceNamesW.restype = ctypes.c_bool

    hm = k32.LoadLibraryExW(str(exe_path), None, 0x00000002)
    if not hm:
        raise OSError(f"LoadLibraryExW failed on {exe_path}")
    try:
        groups: list[int] = []

        def cb(_h, _t, name, _lp):
            groups.append(name)
            return True

        k32.EnumResourceNamesW(hm, ctypes.c_void_p(14), ENUMPROC(cb), 0)
        if not groups:
            return []
        hr = k32.FindResourceW(hm, ctypes.c_void_p(groups[0]), ctypes.c_void_p(14))
        hg = k32.LoadResource(hm, hr)
        ptr = k32.LockResource(hg)
        sz = k32.SizeofResource(hm, hr)
        data = ctypes.string_at(ptr, sz)
        _, _, cnt = struct.unpack_from("<HHH", data, 0)
        sizes = []
        for i in range(cnt):
            bw = struct.unpack_from("<B", data, 6 + i * 14)[0]
            sizes.append(256 if bw == 0 else bw)
        return sorted(sizes)
    finally:
        k32.FreeLibrary(hm)


class PremiumLauncherTests(unittest.TestCase):
    def test_approved_master_artwork_identity_exact(self) -> None:
        self.assertTrue(ARTWORK.is_file(), "assets/branding/ouroboros-logo.png must exist")
        digest = sha256(ARTWORK.read_bytes()).hexdigest()
        self.assertEqual(digest, APPROVED_ARTWORK_SHA256)

    def test_multi_resolution_ico_contains_all_eight_sizes(self) -> None:
        self.assertTrue(ICO.is_file(), "assets/branding/ouroboros.ico must exist")
        raw = ICO.read_bytes()
        reserved, kind, count = struct.unpack_from("<HHH", raw, 0)
        self.assertEqual((reserved, kind, count), (0, 1, 8))
        sizes = sorted(256 if raw[6 + i * 16] == 0 else raw[6 + i * 16] for i in range(count))
        self.assertEqual(sizes, EXPECTED_ICON_SIZES)

    def test_csproj_and_themes_embed_artwork_icon_and_dark_popup(self) -> None:
        csproj = (ROOT / "launcher/Ouroboros.csproj").read_text(encoding="utf-8")
        self.assertIn("<ApplicationIcon>..\\assets\\branding\\ouroboros.ico</ApplicationIcon>", csproj)
        self.assertIn("ouroboros-logo.png", csproj)
        controls = (ROOT / "launcher/Themes/Controls.xaml").read_text(encoding="utf-8")
        self.assertIn("PART_Popup", controls)
        self.assertIn("ComboBoxItem", controls)
        self.assertIn("ToggleSwitchStyle", controls)
        self.assertIn("HeroPlayButtonStyle", controls)

    def test_native_cmake_wires_windows_rc_icon(self) -> None:
        self.assertTrue(RC_FILE.is_file())
        rc_txt = RC_FILE.read_text(encoding="utf-8")
        self.assertIn("ouroboros.ico", rc_txt)
        cmake = (ROOT / "runtime/windows_native/CMakeLists.txt").read_text(encoding="utf-8")
        self.assertIn("LANGUAGES CXX RC", cmake)
        self.assertIn("resources/windows/xc3.rc", cmake)

    def test_published_launcher_and_native_exe_have_embedded_icons(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows PE icon check")
        checked = 0
        for exe in (LAUNCHER_EXE, BRANDED_GAME_EXE):
            if exe.is_file():
                self.assertEqual(_pe_icon_sizes(exe), EXPECTED_ICON_SIZES, f"Unexpected icon sizes in {exe}")
                checked += 1
        if checked == 0:
            self.skipTest("Published executables not staged locally")

    def test_published_launcher_starts_in_english_and_switches_locale(self) -> None:
        if os.name != "nt" or not LAUNCHER_EXE.is_file():
            self.skipTest("Published Windows launcher not present")
        with tempfile.TemporaryDirectory() as td:
            out_en = Path(td) / "en.json"
            out_pt = Path(td) / "pt.json"
            subprocess.run([str(LAUNCHER_EXE), "--qa-language", td, "-", str(out_en)], check=True, timeout=25)
            subprocess.run([str(LAUNCHER_EXE), "--qa-language", td, "pt-BR", str(out_pt)], check=True, timeout=25)
            d_en = json.loads(out_en.read_text(encoding="utf-8"))
            d_pt = json.loads(out_pt.read_text(encoding="utf-8"))
            self.assertEqual(d_en["initial"], "en-US")
            self.assertEqual(d_en["home"], "Home")
            self.assertEqual(d_pt["selected"], "pt-BR")
            self.assertEqual(d_pt["home"], "Início")


if __name__ == "__main__":
    unittest.main()
