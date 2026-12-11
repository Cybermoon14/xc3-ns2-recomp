# Project Ouroboros — v0.2.1-preview

## Installation Compatibility Hotfix

This update addresses an installation failure caused by NASM's handling of Unicode characters in Windows folder paths.

### Fixes and improvements

- Fixed NASM compilation failures involving Unicode characters in installation paths.
- Added automatic compatibility handling for affected build paths.
- Improved compatibility with long paths.
- Added an early NASM compilation check to detect toolchain problems before expensive installation stages.
- Improved installation error messages and diagnostics.
- Improved recovery from failed runtime compilation.
- Preserved compatible installation progress and previously compiled native objects.
- Preserved dav1d AV1 assembly optimizations.

### Updating from v0.2.0-preview

Users running `v0.2.0-preview` can update directly from the **Updates** page using the signed incremental launcher update package (`xc3-ns2-recomp-v0.2.1-preview-launcher-update.zip`) or download the full `xc3-ns2-recomp-v0.2.1-preview-windows-x64.zip` package.

Users affected by runtime compilation failures should update to this version and retry the installation using their existing game data and installation directory.

Do not delete previously prepared game files or valid compilation artifacts.

### Known limitations

This hotfix has been validated locally on Windows 11. External validation and Windows 10 validation remain pending.

This is an installation-focused hotfix and does not introduce major graphics or performance changes.

Related issue: #9

Project Ouroboros — Beyond the limits of Aionios.
