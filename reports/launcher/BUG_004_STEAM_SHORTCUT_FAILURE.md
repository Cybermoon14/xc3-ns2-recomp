# BUG-004 — Steam shortcut and direct-launch investigation

## Diagnostic findings

1. **Read-only host inspection:**
   - Steam registry (`HKCU\Software\Valve\Steam\SteamPath` = `c:/program files (x86)/steam`, `HKLM\Software\Valve\Steam\InstallPath` = `C:\Program Files (x86)\Steam`) resolves cleanly to account suffix `8440` after BUG-003 normalization.
   - Real `shortcuts.vdf` analysis showed existing functional non-Steam shortcuts serialize 16 standard fields (`appid`, `AppName`, `Exe`, `StartDir`, `icon`, `ShortcutPath`, `LaunchOptions`, `AllowDesktopConfig`, `AllowOverlay`, `OpenVR`, `Devkit`, `DevkitGameID`, `DevkitOverrideAppID`, `LastPlayTime`, `FlatpakAppID`, `tags`), using `zlib.crc32((Exe + AppName).encode()) | 0x80000000` (`u32`).
   - Direct inspection of `M:\Nova pasta\link\native\xc3.exe` confirmed PE subsystem `3` (`IMAGE_SUBSYSTEM_WINDOWS_CUI`), launched headless via `ProcessStartInfo` with `WorkingDirectory = installation folder`, `XC3_WINDOWED=1`, `PATH` prepended with `Media`, and arguments `[Exefs, Content]`.
2. **Confirmed code defects causing direct-launch failure:**
   - **GUI mutex collision (`launcher/App.xaml.cs`):** `OnStartup` checked the single-instance mutex (`Local\Ouroboros-<key>`) before checking direct-launch arguments (`--steam-play` / `--launch-game`). Whenever the launcher window was already open (such as right after creating a shortcut), launching from Steam hit `if (!first) { Shutdown(); return; }`, silently exiting in ~`0.47s` with exit code `0` without starting `xc3.exe` (reproduced with the packaged `v0.1.2-preview` binary and a stub `xc3.exe`).
   - **Strict single-argument matching (`launcher/App.xaml.cs`):** `e.Args is ["--steam-play"]` rejected extra wrapper flags or `--launch-game`, opening the GUI instead of starting the game.
   - **Silent/incomplete readiness & folder fallback (`launcher/MainWindow.xaml.cs`):** `PlayFromSteam()` used `??` against `state?.Folder` (which did not fall back on empty string `""`), silently returned `0` when `xc3.exe` was already running, and recorded no direct-launch trace.
   - **Shortcut repair & verification (`launcher/qol_steam.py`):** `own()` missed relocated/edited shortcuts matching `xc3-launcher.exe` when launch options or name varied, and new shortcuts omitted several standard Steam fields (`ShortcutPath`, `OpenVR`, `Devkit`, `DevkitGameID`, `DevkitOverrideAppID`, `LastPlayTime`, `FlatpakAppID`).

## Resolution implemented

- **`launcher/App.xaml.cs`:** Bypass GUI single-instance mutex when `--steam-play` or `--launch-game` is present, handle `--install-dir <path>` override, normalize GUI mutex base path via `GetLongPathNameW`, and surface actionable errors safely (`OUROBOROS_HEADLESS=1` non-blocking support for automated tests).
- **`launcher/MainWindow.xaml.cs`:** Unified `ResolveConfiguredFolder()`, added explicit `ReadinessFailure()` diagnostics, non-silent already-running guard, and structured `logs/steam-launch.log` output across installation and `%LOCALAPPDATA%\Ouroboros\logs`.
- **`launcher/qol_steam.py`:** Complete 16-field standard binary VDF shortcut creation matching real Steam structure, robust repair preserving non-zero `appid` and `tags`/unknown fields across launcher relocations, and post-write `shortcuts.vdf` read-back verification (`verified: true`) returning sanitized diagnostics.
- **`launcher/QualityOfLife.cs` & `localization/*.json`:** Added installation readiness warning when `!Ready`, colored status feedback banners, verified target summary, and sanitized `steam_install_ready` export across all 5 language catalogs.
