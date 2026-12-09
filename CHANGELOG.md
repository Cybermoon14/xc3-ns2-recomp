# Changelog

All notable changes to **Project Ouroboros (`xc3-ns2-recomp`)** are documented here.

## [0.1.2-preview] — Launcher and quality of life candidate

- Check compatible published previews from the Updates page. Startup checks are optional.
- Add signed, transactional launcher updates with verified incremental packages, startup confirmation and rollback. Executable replacement needs an approved publisher key. Use the separate-folder migration until signing is configured.
- Add, update or remove the standard Ouroboros Steam shortcut from the Home page, with explicit approval and per-account backup.
- Add an owner-operated release signing workflow with an encrypted local vault, approved public-key pinning, and pre- and post-signing package verification.
- Reject an equal or older version again immediately before file replacement.
- Include localized update and Steam controls and sanitized diagnostics. Preserve prepared installations and the v0.1.1 toolchain correction.

## [0.1.1-preview] — Release candidate

- Fix installer selection of an incompatible newer MSVC STL with the pinned Clang 19.1.7 compiler. Use an installed or officially provisioned MSVC 14.44 toolset alongside newer Visual Studio installations.
- Run a lifted-style C++20 compile and Windows x64 link check with the selected dependencies before preparing game data. Keep previously prepared data available when retrying.
- Include the fatal compiler message and sanitized toolchain diagnostics, and stop scheduling shards after repeated identical fatal errors.

## [0.1.0-preview] — Initial Public Source Preparation (2026-12-08)

### Added
- **Premium Windows WPF Launcher (.NET 10):** Redesigned 11-screen dark-themed launcher (`Home`, `Installation`, `Graphics`, `Performance`, `Controls`, `Audio`, `Language`, `Mods`, `Saves`, `Diagnostics`, `About`) with integrated dark `WindowChrome`, full dark control templates, unified resolution and upscaler controls, and vector icons.
- **Unified Windows Application Branding:** Integrated the approved Project Ouroboros artwork (`assets/branding/ouroboros-logo.png`) and an 8-resolution (`16..256 px`) Windows icon (`assets/branding/ouroboros.ico`) into both `xc3-launcher.exe` (`Ouroboros.csproj`) and locally built `xc3.exe` (`resources/windows/xc3.rc` wired in CMake).
- **Standalone Local Installation Pipeline (R8):** Authorized plaintext NUP verification/staging and read-only extracted-dump installation, independent 153-object CPU compilation, 16 complete SDK libjpeg-turbo NEON entries, 121,042-entry RELR audit, and offline shader extraction/validation reconciling `30,784` reference fingerprints (`30,776` required valid Vulkan 1.3 program pairs).
- **Runtime Performance & Stability Enhancements (R1–R5):** Native 1080p output configuration, direct tail-call dispatch table, verified uncontended SDK mutex HLE fast-paths, coalesced NVN write-watch polling, `MultiPoolSnap` texture pool caching, anti-ghosting TAAU plus optional NVIDIA DLSS and AMD FSR 3 paths (`frame_gen = off`), `R5-LAZY-VAMM` demand-committed guest memory, `subsdk1` `R_AARCH64_TLSDESC` (`1031`) resolution, and 60 ms XAudio2 output headroom.
- **Native Controller Prompt Overlays (R6):** SDL3 input mapping and startup-scoped read-only ARH/ARD synthetic RomFS overlay with local-only conversion of user-supplied community Xbox, PS4, and PS5 archives.
- **Multilingual UI & English Standardization:** English (`en-US`) fresh-install default regardless of Windows display language, plus shared UTF-8 catalogs for `zh-CN`, `ja-JP`, `pt-BR`, and `es-ES` across the launcher and native `F1` menu.
- **Save Management & Diagnostics:** Safe save backup/export/import and local diagnostic export.

### Known Open Gates Before Final `v0.1.0` Release
- Independent clean-host Windows standalone installation acceptance.
- Campaign-wide and DLC playthrough stability validation.
- AMD/Intel GPU and Bluetooth controller validation.
- Optional LLVM PGO variant benchmark comparison and promotion decision.
