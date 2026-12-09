# v0.1.2-preview regression scope

The development branch extends published `v0.1.1-preview` (`490eb7d33bea035cdbe6029643db76e2bc1b3b62`) through `6cea6bc07c4df61c300d8e0a4fcd78dfc8273355` with the BUG-003 and BUG-004 compatibility fixes. Shader, reference, native runtime, and BUG-001 installation compatibility files remain unchanged on that baseline.

## BUG-001 external acceptance

- The GitHub Issue #1 reporter independently confirmed that installation completed cleanly and the game is running on the originally affected VS Build Tools 18 system.
- BUG-001 is externally validated on the affected configuration. That confirmation does not substitute for validation of `v0.1.2-preview` Smart Updater or Steam integration.

## BUG-003 — Windows 8.3 short-path compatibility

- Verified `qol_update.canonical()`, `qol_cli.py`, `package_qol.py`, `qol_steam.py`, `qol_transaction.py`, and `scripts/signing/release_assets.py` across actual Windows `C:\PROGRA~1`, `C:\PROGRA~2\Steam`, `c:/program files (x86)/steam`, and dynamic NTFS 8.3 aliases on `%LOCALAPPDATA%\Temp` (`C:\Users\...\OUROBO~...`), including spaces, Unicode, and nonexistent target files.
- Confirmed UNC/device prefixes (`\\?\`, `\\localhost\...`), reserved DOS device names (`con`, `nul.json`), and Windows junctions remain rejected (`UpdateError("unsafe_path")`), even under 8.3 short paths.
- Ran `test_bug003_bug004_regressions.py` (`7` passing), `test_launcher_qol.py` (`21` passing), and `test_release_signing.py` (`8` passing) under a simulated real Windows 8.3 `%TEMP%` directory matching GitHub Actions `windows-latest`.

## BUG-004 — Steam integration and direct game launch

- Confirmed non-Steam shortcut serialization emits all 16 standard Steam binary KeyValues fields with standard `appid` (`crc32(Exe + AppName) | 0x80000000`), repairs relocated/modified shortcuts while preserving existing non-zero `appid` and unrelated shortcuts, and reads back `shortcuts.vdf` after atomic writes.
- Verified with a compiled `.NET 10` WPF `xc3-launcher.exe` and stand-in `xc3.exe` executable inside an isolated fixture that `--steam-play` (including with extra launch arguments and `--launch-game`) succeeds even while the GUI launcher window is already open, preserves `cwd`, `[Exefs, Content]` args, `XC3_WINDOWED=1`, and prepended `Media` `PATH`, waits for `xc3.exe` exit, propagates exit code `7`, writes `logs/steam-launch.log`, and exits cleanly with actionable error code `1` on missing installations.

## Automated suite & exclusions

- Complete suite (`M:\Project Ouroboros\Toolchain\Portable\python\python.exe -B -m unittest discover -s tests -v`): `Ran 108 tests in 126.409s, OK (skipped=4)` (with `OUROBOROS_TEST_TOOLCHAIN` configured; environment-gated skips cover unstaged published executables, private mod archives, or unconfigured local bundle paths).
- Scope excludes real Steam client desktop/Big Picture/Overlay interactive testing, DualSense-via-Steam testing, real NUP extraction, full game compilation, shader generation, real game launch, and owner-operated production signing (pending owner execution after Windows CI pass).

[BUG-003 report](BUG_003_WINDOWS_SHORT_PATH_COMPATIBILITY.md) · [BUG-004 report](BUG_004_STEAM_SHORTCUT_FAILURE.md) · [Updater architecture](SMART_UPDATER_ARCHITECTURE.md) · [Security model](UPDATE_SECURITY_MODEL.md) · [Steam validation](STEAM_INTEGRATION_VALIDATION.md)
