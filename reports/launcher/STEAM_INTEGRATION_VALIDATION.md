# Steam integration validation

Windows registry entries select a verified Steam root with steam.exe and a local userdata structure. The integration enumerates numeric account folders, uses masked suffixes in selection, and never reads Steam login or authentication records.

Binary KeyValues parsing recognizes the standard nested object, string, integer and other supported wire values. It retains case, order and opaque payload bytes where no owned field changes. Unexpected wire types and malformed files block writes. New Ouroboros entries emit the 16 standard Steam shortcut fields (`appid`, `AppName`, `Exe`, `StartDir`, `icon`, `ShortcutPath`, `LaunchOptions`, `AllowDesktopConfig`, `AllowOverlay`, `OpenVR`, `Devkit`, `DevkitGameID`, `DevkitOverrideAppID`, `LastPlayTime`, `FlatpakAppID`, `tags`), match real Steam `appid` computation (`crc32(Exe + AppName) | 0x80000000`), and repair relocated or launch-option-edited entries while preserving non-zero app IDs and unrelated metadata.

Direct game launch (`--steam-play` / `--launch-game`) runs independently of the GUI single-instance mutex so Steam launches work even when the launcher window is open, validates installation readiness and `xc3.exe` SHA-256 through `StartVerifiedGame`, keeps the helper alive until `xc3.exe` exits, and writes sanitized launch diagnostics to `logs/steam-launch.log`. Post-write verification reads `shortcuts.vdf` back before reporting success. Tests verify end-to-end process lifetime, `cwd`, arguments, `XC3_WINDOWED`, `PATH`, and `8.3` alias paths with a compiled WPF launcher and stub `xc3.exe` fixture; real desktop Steam client + DualSense validation remains an owner-operated check.

[Binary Steam shortcut structure](https://reverseengineering.wiki/index.php/Format%3ASteam_client_data_files)
