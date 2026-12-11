# Project Ouroboros — v0.2.3-preview

## Installation Reliability & Runtime Versioning Hotfix

This update fixes two issues affecting installation reliability and runtime upgrade detection.

### Fixes

- Fixed a CMake/Ninja regeneration loop caused by future file timestamps in extracted release packages.
- Added safer, deterministic release archive timestamps across both full and incremental packages.
- Added automatic timestamp normalization for future-dated managed build files before compilation, without modifying saves, mods, or game data.
- Separated launcher (`0.2.3-preview`) and runtime (`0.2.0-preview`) version tracking across `BUILD_INFO.json`, the launcher UI, and verification logic.
- Fixed incorrect **Runtime Upgrade Available** notifications after launcher-only updates.
- Prevented unnecessary runtime rebuilds when a compatible `v0.2.0-preview` runtime is already installed.
- Added safe, automatic metadata repair for compatible existing installations affected by mis-stamped `0.2.1-preview`/`0.2.2-preview` runtime markers.
- Preserved Smart Updater functionality, automatic update notifications, NASM Unicode compatibility, and existing installation progress.

### Updating

Users running `v0.2.2-preview` can update through the launcher's **Updates** section.

This is a launcher and installation maintenance update. Compatible existing `v0.2.0-preview` runtimes do not require recompilation.

If you previously encountered a runtime upgrade loop, update the launcher and allow it to verify and repair the existing installation state.

Existing game data, saves, mods, and compatible compilation artifacts remain protected.

Related issues: #11 and #12.

Thanks to the community members who provided detailed reports and helped identify these problems.

Project Ouroboros — Beyond the limits of Aionios.
