# Changelog

All notable changes to **Project Ouroboros (`xc3-ns2-recomp`)** are documented here.

## [0.2.5-preview] — Vulkan Stability & Runtime Hotfix (Runtime v0.2.1-preview)

- **Vulkan buffer-access robustness (Issue #16):** Enabled Vulkan `robustBufferAccess2` protection (`[gfx] guard_buffer_ranges = 1`) when supported by the GPU and driver with `robustBufferAccessUpdateAfterBind`, falling back safely to the original policy on unsupported hardware without enabling unsupported features.
- **GPU resource lifetime & mirror invalidation fixes:** Fixed stale P3 per-submission mirror memoization across overlapping chunk invalidations, protected reserved pool jobs and pending submissions during deferred destruction, prevented reentrant destruction during command recording, and added capture-generation checks during replay and import recovery.
- **Correctness-preserving graphics pipeline fallback:** Switched default graphics pipeline lookup to non-deferring first-use mode (`[nvn] gpl_async = 0`) while keeping whole-pipeline prewarm, GPL workers, and upgrades parallel, preventing temporary missing rendering while pipelines are being compiled and retrying failed builds instead of poisoning pipeline keys.
- **Terminal Vulkan device-loss handling & diagnostics:** Retained the first device-loss report, stopped further submissions and false completion/FPS logging, exited with recovery code `0x4F42` mapped to localized launcher recovery guidance, persisted `LAUNCH_EXIT` diagnostics, and kept heavy address-binding tracing off by default (`[gfx] fault_address_bindings = 0`).
- **Launcher save-manager fix:** Fixed a WPF `ResourceReferenceKeyNotFoundException` (`ThemedComboBox`) when previewing imported saves by inheriting the implicit `ComboBox` style, cleared stale previews on new inspections, and surfaced save validation errors clearly.
- **Independent versioning & transactional runtime upgrade:** Bumped launcher version to `0.2.5-preview` and native runtime version to `0.2.1-preview` (`p3-selective-o2-robust`) while preserving `v3.0.0` game content compatibility and in-place runtime upgrades that reuse existing game data, lifted CPU objects, sealed shader packs, saves, mods, and settings.

## [0.2.4-preview] — Smart Updater Reliability & Windows Compatibility Hotfix

- **Persistent update helper diagnostics (Issue #13 / BUG-011):** Update helper execution (`apply` / `recover`) now writes a rotating UTF-8 log at `.ouroboros-update/helper.log` that survives launcher exit, exposed directly in the launcher via **Open helper log**.
- **Launcher-to-helper readiness handshake:** `ApplyUpdate` waits asynchronously (bounded 6 s timeout) for `.ouroboros-update/helper.ready.json` with matching transaction token and helper PID before closing the launcher; early helper failures keep the launcher open with actionable error details instead of closing silently.
- **Windows `RUNASADMIN` / `WinError 740` restart support:** `start_launcher()` falls back to Win32 `ShellExecuteExW` (`runas`, `SEE_MASK_NOCLOSEPROCESS`) when `CreateProcess` returns `ERROR_ELEVATION_REQUIRED (740)` on the verified `xc3-launcher.exe`, handling UAC cancellation (`ERROR_CANCELLED / 1223`) explicitly and preventing uncaught post-rollback restart loops.
- **Evidence-based launcher directory ownership (Issue #14 / BUG-012):** `inspect_launcher_root()` distinguishes harmless leftover `save/` and `save_backups/` folders from active/incomplete game installations (`ouroboros-install.json`, `source-install.json`, `checkpoints.json`, `cpu/`, `game-input/`, `romfs/`, `shaders/`, `link/`), allowing launcher-only updates without touching legacy saves while preserving strict rejection for mixed installations.
- **Actionable update errors:** Surfaces the exact offending relative path or conflicting marker for `different_base` and `unsafe_destination` errors across all 5 languages.

## [0.2.3-preview] — Installation Reliability & Runtime Versioning Hotfix

- **Deterministic release ZIP timestamps (Issue #11 / BUG-008):** Full and incremental release packages (`package_public.py`, `package_qol.py`) now write timezone-independent deterministic ZIP entry timestamps (`2025-01-01 00:00:00` or safe `SOURCE_DATE_EPOCH`), preventing future-dated extracted files from causing CMake/Ninja infinite manifest regeneration loops.
- **Runtime build timestamp safeguard:** `clean_install.py` now normalizes any future-dated managed build inputs before invoking CMake/Ninja during installation, retry, and runtime upgrade (without touching saves, mods, or game data), clearing stale `build.ninja`/`.ninja_deps`/`.ninja_log` only when future inputs are detected.
- **Independent launcher and runtime versioning (Issue #12 / BUG-009):** `BUILD_INFO.json` now derives `runtime_version` from `backend.RUNTIME_VERSION` (`0.2.0-preview`) independently of `launcher_version` (`0.2.3-preview`). `InstallationFlow.IsLegacyRuntime()`, `Pages.cs`, and `backend.classify_runtime_version()` all compare against the authoritative runtime version rather than the launcher version, eliminating false **Runtime Upgrade Available** loops after launcher-only updates.
- **Safe legacy metadata migration:** Valid `p3-selective-o2` installations whose `ouroboros-install.json` was mis-stamped with a launcher-only `0.2.1-preview`/`0.2.2-preview` tag are repaired atomically during verification without recompiling the runtime.

## [0.2.2-preview] — Smart Updater & Update Notifications

- **Automatic update checking enabled by default for new installations:** Runs asynchronously after launcher startup (`DispatcherPriority.ApplicationIdle`), deduplicates concurrent checks, cancels cleanly on close, and stays quiet on transient offline/network errors.
- **Safe preference migration for existing users:** Preserves explicit enabled/disabled preferences; displays a one-time, non-intrusive invitation on Home (*"Automatically check for updates?"* with **Enable** / **Not now**) when legacy `AutoCheckUpdates = false` provenance cannot be distinguished.
- **Home screen update notification & Updates navigation badge:** Displays an integrated, localized update availability card on Home with dynamic version info, release summary, **Update Now**, **Later** (session + 24 h cooldown per tag), and **View Release Notes**, paired with a discreet **New** badge on the **Updates** navigation item.
- **Preserved Smart Updater security & incremental delivery:** All updates continue through the signed RSA-3072 manifest, SHA-256 verification, transactional copy-before-replace, and rollback workflow.

## [0.2.1-preview] — Installation Compatibility Hotfix

- **NASM / dav1d Unicode & long-path compatibility (Issue #9 / BUG-007):** Added a native Win32 UTF-16LE (`wmain`) NASM compatibility shim (`launcher/nasm_compat.py`, `tools/nasm_unicode_shim.cpp`) that activates automatically when launcher, toolchain, or installation paths contain non-ASCII Unicode characters (such as `U+2013` EN DASH, accented characters, or CJK) or long paths, while preserving full `dav1d` x86-64 AVX-512/AVX2/SSE assembly optimizations (`NXRT_DAV1D_ASM=1`).
- **Early NASM assembly preflight:** Verifies real x86-64 COFF assembly against the effective build paths before expensive game-data and native-code stages begin.
- **Targeted CMake cache recovery & checkpoint preservation:** `build_native.ps1` detects `NXRT_NASM:FILEPATH` changes in `link/nxrt/CMakeCache.txt` and refreshes only the generic runtime cache (`--fresh`), preserving verified Stage 1–3 progress (including all 153 compiled CPU objects) on retry.
- **Improved NASM error diagnostics:** Added specific NASM diagnostic categories in `InstallationFlow.cs`, prioritized actual `fatal:` lines in error summaries, and added sanitized `nasm_preflight_*` fields in `installation_diagnostics.py`.

## [0.2.0-preview] — Graphics, Performance & Mod Compatibility Update

### Performance
- **Local VRAM mirroring for oversized GPU buffers (P3):** Decoupled device-local VRAM mirror chunks (`mirror_granule_mb = 128`, `mirror_max_bind_mb = 256`, `<= 8 MiB` upload slicing) from `32 MiB` host imports on GPUs with `>= 2048 MiB` mirror budget, eliminating PCIe host-RAM escapes for large vertex/storage bindings.
- **Submission-local `cap_ensure()` memoization:** Added a 64-entry per-submission memo keyed by `(serial, generation, cap_id, first, last)` to cut replay bitmap overhead.
- **NVN command recording & handle optimizations:** Added ABI-safe `thread_local` per-`CmdList` `hold()`/state deduplication (`[nvn] p3_rec_dedup`), stack-allocated handle drop buffer, and selective `x86-64-v3` host codegen on hot NVN translation units.
- **Selective `/O2` hot lifted-shard compilation & CPU compatibility:** Public installations now compile the 25 ETW-hot lifted shards at `/O2` and the remaining 128 cold shards at `/O1`, with automatic `x86-64-v3` / `x86-64` host CPU detection. Optional local LLVM 19 PGO training tooling remains available (`scripts/train_r3_pgo.py`, `launcher/build_profile_variant.py`).
- **Pipeline scheduling & memory polling:** Disabled unnecessary cold GPL background shader compilation by default (`[nvn] gpl_cold = 0`), persisted expensive (`>= 50 ms`) Vulkan graphics pipelines on orderly exit, combined replay observation/invalidation scans, and retained validated P1/P1.1 write-watch and `MultiPoolSnap` gains.

### Graphics & NVIDIA Reconstruction
- **Fixed native `1920×1080` & Dynamic resolution policies:** Restored fixed native `1920×1080` rendering alongside Dynamic resolution across the launcher, `F1` menu, and `F10` measured scene/output telemetry.
- **Integrated NVIDIA DLSS / DLAA dependency manager:** Added official NVIDIA Streamline `2.14.16` acquisition, SHA-256 verification, repair, local ZIP import, rollback, and DLAA/Dynamic presets on the **Graphics** page with clean fallback to built-in TAAU.
- **Shader integrity & NVN1 compatibility:** Protected the sealed `30,776`-entry base shader pack (`shader_pack_write = 0`), fixed sampler-cache identity on LOD bias changes, and added `gl_Position` `(x, y) -> (y, x)` FMA-order Z-prepass alignment for Switch 1 `NVN1` mod vertex shaders.

### Mod Compatibility & Save Management
- **Universal RomFS game mod management:** Separated **Game Mods** from **Controller Artwork**, adding loose-file and multi-archive ARH/ARD overrides, DLC routing, priority ordering, conflict detection, safe archive extraction, and Switch 1 `NVN1` shader conversion into a dedicated secondary mod shader cache.
- **External save import & native migration:** Added automatic Switch/emulator save layout discovery, autosave (`bf3game00a.sav`) recognition, active-account UID mapping, native game save migration, and transactional backup/restore.

### Installation, Migration & Launcher
- **Transactional `v0.1.x -> v0.2.0-preview` runtime upgrade:** Existing installations can upgrade in place via **Upgrade Runtime to v0.2.0-preview** (or `backend.py upgrade-runtime`), reusing prepared game data, saves, mods, controller prompts, verified shaders, and 128 cold CPU objects, safely merging P3 defaults into `nxrt.ini`, and rolling back automatically on failure.
- **Launcher vs. runtime version clarity:** Distinct Launcher, Runtime, and Game (`3.0.0`) versions across Home, Diagnostics, About, and receipts; `launcher+runtime` signed update manifest scope prevents older launchers from applying incomplete launcher-only updates.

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
