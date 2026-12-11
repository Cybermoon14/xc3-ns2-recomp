# Project Ouroboros — v0.2.4-preview

## Smart Updater Reliability & Windows Compatibility Hotfix

This update improves launcher update reliability and Windows compatibility.

### Fixes

- Added persistent update helper diagnostics (`.ouroboros-update/helper.log`) that survive launcher shutdown and are accessible via **Open helper log**.
- Added an asynchronous launcher-to-helper readiness handshake so early helper initialization failures keep the launcher open with actionable errors instead of closing silently.
- Fixed launcher restart handling for Windows `RUNASADMIN` compatibility flags (`WinError 740`) using `ShellExecuteExW` (`runas`) on the verified launcher executable, with explicit UAC cancellation handling and safe non-looping rollback recovery.
- Fixed incorrect `unsafe_destination` blocking caused by harmless leftover `save/` or `save_backups/` directories in the launcher root while preserving strict rejection for mixed launcher/game installations and leaving legacy saves untouched.
- Improved error messages for `unsafe_destination`, `different_base`, elevation cancellation, and restart failures, surfacing the exact offending relative path or conflicting marker.
- Preserved signed update verification, SHA-256 integrity checks, deterministic ZIP timestamps, independent launcher (`0.2.4-preview`) / runtime (`0.2.0-preview`) versioning, and transactional rollback.

This is a launcher-only maintenance update. Compatible existing `v0.2.0-preview` runtimes do not require recompilation.

### Updating

- **Users with a working `v0.2.3-preview` Smart Updater:** Open **Updates** in the launcher and install the signed incremental update (`xc3-ns2-recomp-v0.2.4-preview-launcher-update.zip`).
- **Recovery for users blocked by previous updater bugs (`RUNASADMIN` / `WinError 740`, leftover `save/` folders in the launcher root, or modified managed launcher files):**
  1. Download `xc3-ns2-recomp-v0.2.4-preview-windows-x64.zip` and verify its SHA-256 against `SHA256SUMS.txt`.
  2. Extract it into a **new, separate portable launcher folder** (do **not** extract over your game installation folder).
  3. Open the new `xc3-launcher.exe` and point it to your existing game installation folder.
  4. Your existing game data, `v0.2.0-preview` runtime, saves, mods, shaders, and compatible compilation checkpoints remain intact with **no recompilation required**.

Related issues: #13 and #14.

Thanks to the community for the detailed reports and testing.

Project Ouroboros — Beyond the limits of Aionios.
