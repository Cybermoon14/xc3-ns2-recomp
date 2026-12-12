<p align="center">
  <img src="assets/branding/ouroboros-logo.png" alt="Project Ouroboros — Xenoblade Chronicles 3 Nintendo Switch 2 Edition" width="760">
</p>

<h1 align="center">Project Ouroboros</h1>

<p align="center">
  <strong>Xenoblade Chronicles 3 — Nintendo Switch 2 Edition</strong><br>
  <em>Beyond the limits of Aionios.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%20x86--64-0A66C2?style=flat-square" alt="Platform: Windows x86-64">
  <img src="https://img.shields.io/badge/Release-v0.2.5--preview%20(Prerelease)-1F6FEB?style=flat-square" alt="Release: v0.2.5-preview (Prerelease)">
  <img src="https://img.shields.io/badge/Target%20Version-3.0.0%20(040074F013262001)-8B1E3F?style=flat-square" alt="Target Version: 3.0.0">
  <img src="https://img.shields.io/badge/License-GPL--3.0-2E7D32?style=flat-square" alt="License: GPL-3.0">
</p>

<p align="center">
  <strong><a href="https://github.com/Cybermoon14/xc3-ns2-recomp/releases/tag/v0.2.5-preview">Download Project Ouroboros v0.2.5-preview (Windows x64 Prerelease)</a></strong><br>
  <sub><code>xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip</code> · Launcher <code>v0.2.5-preview</code> · Runtime <code>v0.2.1-preview</code> · Verify against release <code>SHA256SUMS.txt</code></sub>
</p>

<p align="center">
  <sub>Header artwork is AI-generated fan artwork created for Project Ouroboros and is not official Nintendo or MONOLITH SOFT artwork.</sub>
</p>

---

> ### IMPORTANT — BRING YOUR OWN GAME
>
> **Project Ouroboros does not provide Xenoblade Chronicles 3, game dumps, ROMs, encryption keys, or original game assets.**
>
> Users must provide their own legally acquired and authorized game data. Game-specific executable and shader artifacts are prepared locally on the user's computer from verified user input.
>
> **Do not request or share copyrighted game files, encryption keys, or derived game binaries through GitHub Issues or Pull Requests.**

---

## What's New in `v0.2.5-preview` (`v0.2.0`–`v0.2.5` Series)

> **Current Public Prerelease:** Launcher `v0.2.5-preview` · Native Runtime `v0.2.1-preview` · Target Game `3.0.0`

### Vulkan Stability & Runtime Hotfix (`v0.2.5-preview`, Issue [#16](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/16))
- Added Vulkan buffer-access robustness (`robustBufferAccess2`, enabled automatically when supported by the GPU and driver) to mitigate reported device-loss crashes.
- Corrected GPU resource lifetime, deferred destruction, buffer invalidation, and pending submission ownership issues.
- Improved pipeline fallback (`gpl_async = 0`) to prevent temporary missing rendering while preserving parallel prewarm and library compilation; heavy address-binding diagnostics are disabled by default.
- Improved device-loss recovery and diagnostic reporting, and fixed a launcher crash affecting save management previews.
- Local Daedal Isle gameplay validation passed on the RTX 3060. RTX 2070 reporter validation is pending; Issue #16 remains open. Performance optimization remains ongoing, and initial pipeline compilation can still cause stutter.
- **Runtime upgrade required:** Download the signed full portable package and upgrade the existing installation to runtime `v0.2.1-preview`. No full game reinstallation is required.

### Recent Reliability & Updater Improvements (`v0.2.1` → `v0.2.4`)
- **Smart Updater reliability & Windows elevation (`v0.2.4-preview`, Issues [#13](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/13) & [#14](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/14)):**
  - Persistent updater helper diagnostics written to `.ouroboros-update/helper.log` (with an **Open helper log** button on **Updates**).
  - Asynchronous launcher-to-helper readiness handshake (`.ouroboros-update/helper.ready.json`) so the launcher stays open and reports actionable diagnostics if the helper fails to start.
  - Win32 `ShellExecuteExW("runas")` fallback when `xc3-launcher.exe` requires elevation (`WinError 740` / `RUNASADMIN`), with explicit UAC-cancellation (`uac_cancelled`) handling and safe rollback without restart loops.
  - Evidence-based launcher-root detection that safely preserves harmless leftover `save/` and `save_backups/` folders instead of falsely rejecting updates with `unsafe_destination`.
- **Deterministic build timestamps & independent versioning (`v0.2.3-preview`, Issues [#11](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/11) & [#12](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/12)):**
  - Deterministic ZIP timestamps and a pre-build timestamp safeguard prevent CMake/Ninja regeneration loops on systems whose clocks differ from archive timestamps.
  - **Independent Launcher vs. Runtime versioning:** The launcher (`0.2.4-preview`) and native game runtime (`0.2.0-preview`) are tracked independently so launcher-only updates never falsely request a runtime recompilation.
- **Automatic update notifications (`v0.2.2-preview`):**
  - Non-blocking update checks on startup (enabled by default, configurable in **Updates**) display an inline update banner on **Home** when a newer signed release is available, while keeping downloads and installation strictly user-confirmed.
- **NASM / `dav1d` Unicode path compatibility (`v0.2.1-preview`, Issue [#9](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/9)):**
  - Native Unicode-aware NASM compatibility shim, early assembly preflight, improved compiler diagnostics, and targeted CMake cache recovery while preserving `dav1d` assembly optimizations.

### Core Runtime & Feature Milestone (`v0.2.0-preview`)
> **Graphics, Performance & Mod Compatibility Update** — The largest native runtime and launcher milestone since `v0.1.0-preview`, included in full in `v0.2.5-preview`.

### Performance & Frame Pacing
- **Significant CPU and GPU performance improvements:** Local VRAM mirroring for eligible oversized GPU buffers, submission-local `cap_ensure()` memoization, NVN command recording deduplication, reduced handle and write-watch overhead, disabled unnecessary cold GPL background shader compilation (`gpl_cold = 0`), and selective `/O2` optimization for the 25 hottest lifted CPU shards (with automatic `x86-64-v3` / `x86-64` host CPU selection).
- **Restored 60 FPS title-screen performance on the reference hardware:** Recovered title-screen performance from `50.4 FPS` to `59.8–59.9 FPS` (measured Vulkan GPU pass time `19.23 ms -> 4.30–4.49 ms`, `0` oversized-buffer PCIe escapes) on the reference i5-10400 + RTX 3060 system at Fixed `1920×1080` TAAU — independently verified on both the public selective-`/O2` build (without PGO) and the local P3 PGO build. *(Note: the private development PGO profile is not redistributed; in paired Eagus Wilderness testing, the public selective-`/O2` build averaged `51.4 FPS` [range `48.9–58.5 FPS`, 1% low `32.9–45.0 FPS`] vs `51.9 FPS` with local PGO. Heavy combat and CPU-heavy regions can still drop below 60 FPS.)*
- **Improved frame pacing and reduced stuttering:** Persists expensive (`>= 50 ms`) Vulkan graphics pipelines on orderly exit and removes background cold-GPL compile storms.

### Graphics, Resolution & NVIDIA Reconstruction
- **True native `1920×1080` internal rendering in Fixed mode:** Restored true `1920×1080` internal 3D scene rendering when Fixed mode is selected, with accurate `F10` scene/output telemetry.
- **Prevents unwanted drops to `960×540` in Fixed mode:** Pins guest 3D DRS scale tables and emergency load thresholds so Fixed `1080p` stays at `1920×1080` instead of silently dropping to `960×540`.
- **Optional Dynamic Resolution:** Full Dynamic Resolution support remains available in both the launcher **Graphics** page and the in-game `F1` menu.
- **Integrated NVIDIA dependency manager (DLSS & DLAA):** Download, SHA-256 verify, repair, import from an official local ZIP, or roll back the official NVIDIA Streamline `2.14.16` bundle directly from **Graphics**, with one-click DLAA and Dynamic DLSS presets and clean fallback to built-in TAAU.
- **Improved visual fidelity:** Protects the sealed `30,776`-entry base shader pack (`shader_pack_write = 0`), fixes sampler-cache identity on LOD bias changes, and improves Switch 1 `NVN1` shader Z-prepass alignment.

### Universal RomFS Mod Manager
- **Integrated RomFS mod manager:** Dedicated **Mods -> Game Mods** management separated cleanly from **Controller Artwork**, supporting loose-file and multi-archive `ARH`/`ARD` overrides and DLC routing.
- **Improved compatibility with Nintendo Switch 1 mods:** Local Switch 1 `NVN1` shader extraction and Vulkan 1.3 translation into a separate secondary mod shader cache with `gl_Position` Z-prepass alignment *(not every third-party mod is compatible; some outfit mods remain experimental)*.
- **Import, enable, disable, and reorder compatible mods:** Safe archive extraction (blocking ExeFS binary patches), priority ordering, and automatic file-conflict detection.

### External Save Import & Migration
- **Import compatible saves exported from Nintendo Switch emulators:** Recognizes flat and nested exported save folders/archives, including autosaves (`bf3game00a.sav`).
- **Import compatible saves exported from original Nintendo Switch 1 hardware:** Supports user-exported save dumps (for example, exported via standard console save tools) with automatic active-account UID mapping.
  - *Note: Project Ouroboros imports **already-exported** save files/archives from your PC — it does **not** connect directly to a Nintendo Switch console or extract saves directly from emulators.*
- **Supported save migration to the Switch 2 Edition:** Compatible imported saves are mapped to the active runtime account so the Switch 2 Edition `3.0.0` native save migration can load your progress.
- **Safe save backup and restoration:** Transactional local backups before import and one-click restore.

### Existing-User Runtime Upgrade Support
- **Upgrade from `v0.1.x-preview`:** Download the full `xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip` into a separate portable launcher folder and select your existing installation. Click **Upgrade Runtime to v0.2.1-preview**. Prepared game data, saves, mods, controller prompts, verified shaders and 128 compatible cold CPU objects are preserved; the 25 hot shards are rebuilt as needed.
- **Upgrade from runtime `v0.2.0-preview`:** The new runtime hotfix reuses all 153 verified CPU objects in compatible installations and rebuilds and relinks the native runtime with transactional rollback. See [Download & Installation](#download--installation).
- **Already on runtime `v0.2.1-preview` with profile `p3-selective-o2-robust`?** The runtime is current if the installation passes compatibility verification. Launcher and runtime versions are independent.

---

## About

**Project Ouroboros** (`xc3-ns2-recomp`) is an independent native Windows port of **Xenoblade Chronicles 3 — Nintendo Switch 2 Edition**, built through static recompilation of the original ARM64 game code into native x86-64 code.

Powered by a Vulkan and SDL3 runtime, the project aims to provide a polished PC experience with modern graphics options, configurable performance, native controller support, and a streamlined local installation process.

- **Target game version:** `3.0.0` (Nintendo Switch 2 Edition)
- **Program ID:** `040074F013262001`
- **Platform:** Windows 10 / 11 (`x86-64`)
- **Latest public release:** [`v0.2.5-preview` (Prerelease)](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/tag/v0.2.5-preview) — **Launcher `0.2.5-preview` · Native Runtime `0.2.1-preview` · Game `3.0.0`** *(Includes the P3 performance and graphics improvements, universal RomFS mod and save migration support, prior launcher fixes, and the Vulkan stability and pipeline fallback hotfix for Issue #16. Broader hardware validation, performance optimization and full campaign playthrough remain open.)*

---

## Features

| Feature | Status | Notes |
| :--- | :--- | :--- |
| Native ARM64-to-x86-64 static recompilation (`153` lifted objects, `121,042` RELR) | **Implemented** | Selective `/O2` on 25 hot lifted shards + `/O1` on 128 cold shards; automatic `x86-64-v3` / `x86-64` host ISA selection |
| Vulkan rendering & P3 VRAM mirroring / pipeline caching | **Implemented** | Native Win32 swapchain, Vulkan 1.3 SPIR-V validation, local VRAM mirroring for eligible large GPU buffers, submission-local memoization, NVN recording dedup, `gpl_cold = 0` default |
| Vulkan device-loss mitigation & pipeline fallback | **Implemented / Validation ongoing** | Buffer-access robustness when supported, corrected resource lifetime and pipeline fallback; Issue #16 local RTX 3060 validation passed, RTX 2070 reporter validation pending |
| Fixed native `1920×1080` & Dynamic resolution policies | **Implemented** | Configurable in launcher **Graphics** and in-game `F1` menu with accurate `F10` scene/output telemetry |
| Title-screen & field performance improvements (P3) | **Partial** | Owner-confirmed title-screen recovery (up to `59.8 FPS` on i5-10400 + RTX 3060 at Fixed `1080p` TAAU); heavy combat and CPU-heavy regions can still drop below 60 FPS |
| Built-in TAAU & Spatial reconstruction | **Implemented** | TAAU default (`frame_gen = off`); Spatial available in launcher and `F1` |
| NVIDIA DLSS / DLAA (integrated dependency manager) & AMD FSR 3 | **Implemented / Experimental** | Official NVIDIA Streamline `2.14.16` acquisition, SHA-256 verification, repair, local ZIP import, and DLAA/DLSS presets on **Graphics** with clean fallback to TAAU; FSR 3 experimental |
| Offline shader extraction & sealed 30,776-entry base pack integrity | **Implemented** | Reconciles `30,784` reference identities (`30,776` required valid Vulkan 1.3 program pairs locally validated on dev host); write-protected base pack |
| Optimized memory management (`R5-LAZY-VAMM`) | **Implemented** | Demand-committed virtual memory layout tuned for 16 GB RAM systems |
| SDL3 controller support & native ARH/ARD prompt overlays | **Implemented** | Automatic Xbox, DualShock 4, DualSense, and Nintendo layouts (restart required for overlay switch) |
| Universal RomFS game mods & separate controller prompt library | **Implemented** | Loose-file & ARH/ARD overrides, priority ordering, conflict detection, and Switch 1 `NVN1` shader translation with `gl_Position` Z-prepass alignment (some third-party outfit mods remain experimental) |
| In-game `F1` settings menu & `F10` telemetry HUD | **Implemented** | Shared `nxrt.ini` / `controls.ini` persistence across launcher and runtime |
| Native WPF graphical launcher (.NET 10) | **Implemented** | Dark-themed 12-screen launcher covering Home, Installation, Graphics, Performance, Controls, Audio, Language, Mods, Saves, Updates, Diagnostics, and About |
| Authorized plaintext NUP & extracted-dump installation | **Partial** | Preserves `v0.1.1` MSVC `14.44` / Clang `19.1.7` compatibility and transactional object caching; broader clean-host coverage remains open |
| External Switch & emulator save import, migration & backup | **Implemented** | Automatic layout discovery, autosave recognition, active-account mapping, native game migration, and transactional backup/restore |
| Multilingual launcher & F1 interface (5 languages) | **Implemented** | English (`en-US`) default; optional `zh-CN`, `ja-JP`, `pt-BR`, `es-ES` |
| Integrated Smart Updater, auto-notifications & runtime migration | **Implemented** | RSA-3072 signed update manifests, automatic startup update notifications, independent launcher/runtime versioning, persistent `helper.log` & readiness handshake, `ShellExecuteExW` elevation fallback, and transactional rollback |
| Steam library integration and direct game launching | **Implemented** | **Add to Steam** shortcut creation, shortcut repair, duplicate prevention, and verified `--steam-play` direct launch |
| Preservation of existing installations, saves, settings, mods, and compatible caches | **Implemented** | Upgrades reuse prepared game data, saves, `nxrt.ini` / `controls.ini` (with safe P3 config merge), mods, controller prompts, verified shaders, and all 153 compatible CPU objects when upgrading from runtime `v0.2.0-preview` (128 cold objects from `v0.1.x`) |
| Full campaign & DLC playthrough compatibility | **Partial / Open** | Early chapters and tested areas verified; full campaign soak remains open |
| Optional local LLVM PGO variant | **Experimental** | Local training/build tooling included (`scripts/train_r3_pgo.py`, `launcher/build_profile_variant.py`); game-derived `.profdata` is not redistributed |

---

## Launcher Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/images/launcher-home.png" alt="Project Ouroboros Launcher — Home"><br><sub><strong>Home</strong> — Ready status, direct play, quick settings, and Add to Steam</sub></td>
    <td width="50%"><img src="docs/images/launcher-installation.png" alt="Project Ouroboros Launcher — Installation"><br><sub><strong>Installation</strong> — Authorized NUP and extracted-dump local preparation</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/launcher-graphics.png" alt="Project Ouroboros Launcher — Graphics"><br><sub><strong>Graphics</strong> — Display options, frame pacing, and upscaler selection</sub></td>
    <td width="50%"><img src="docs/images/launcher-controls.png" alt="Project Ouroboros Launcher — Controls"><br><sub><strong>Controls</strong> — SDL3 input profiles and native button prompt overlays</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/launcher-mods.png" alt="Project Ouroboros Launcher — Mods"><br><sub><strong>Mods</strong> — Local mod management and community controller artwork import</sub></td>
    <td width="50%"><img src="docs/images/launcher-updates.png" alt="Project Ouroboros Launcher — Updates"><br><sub><strong>Updates</strong> — Signed Smart Updater checks, changelog view, and recovery</sub></td>
  </tr>
</table>

---

## Download & Installation

> **[Download Project Ouroboros v0.2.5-preview — Windows x64 Full Package (`xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip`)](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/download/v0.2.5-preview/xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip)**
> Release page: [`v0.2.5-preview`](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/tag/v0.2.5-preview) · Verify SHA-256 against [`SHA256SUMS.txt`](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/download/v0.2.5-preview/SHA256SUMS.txt)

> [!IMPORTANT]
> **For fresh installations and upgrades to this release, download the full Windows x64 ZIP (`xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip`).**
>
> **Independent Launcher & Runtime Versioning:** The **Launcher** (`v0.2.5-preview`), **Native Runtime** (`v0.2.1-preview`), and **Target Game** (`3.0.0`) are tracked independently. Unlike the earlier launcher-only `v0.2.1`–`v0.2.4` updates, this release has scope `"launcher+runtime"` and requires upgrading older native runtimes. Do not extract the ZIP over the existing game installation.

### 1. First-Time Installation

1. **Download and extract the full Windows x64 ZIP** (`xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip`) to a clean folder (for example, `C:\Games\ProjectOuroboros`). Unicode folder names are supported.
2. **Open `xc3-launcher.exe`** (English by default; switchable across 5 languages under **Language**).
3. **Select your authorized Xenoblade Chronicles 3 Switch 2 Edition `3.0.0` NUP** (`Select NUP`, or choose an authorized extracted `exefs + content` folder via `Select folder`).
4. **Choose the installation destination** (~40 GiB free for NUP preparation, ~8 GiB free for an extracted dump).
5. **Click `Install Game`** and grant consent if prompted for any missing Microsoft Windows SDK / MSVC CRT downloads.
6. **Launch the game** from **Home** (or click **Add to Steam** to add a direct-launch shortcut to your Steam library) once preparation completes cleanly.

### 2. Upgrading from `v0.1.0-preview`, `v0.1.1-preview`, or `v0.1.2-preview`

Existing `v0.1.x` installations do **not** need to re-extract the NUP or regenerate shaders:

1. **Close the game and your previous launcher.** Keep your existing prepared game folder, saves, mods, controller artwork, settings, and `_toolchain` directory in place.
2. **Download and extract `xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip`** into a **separate portable launcher folder**.
3. **Open the new `xc3-launcher.exe`** (it automatically reads your selected installation, or re-select it under **Installation**).
4. **Click `Upgrade Runtime to v0.2.1-preview`** on **Home** (or run `toolchain\python\python.exe -B launcher\backend.py upgrade-runtime "<install-dir>" "<install-dir>\_toolchain\toolchain.local.json"`).
   - Reuses prepared game data, saves, mods, controller prompts, verified `30,776`-entry shader pack, and all `128` compatible `/O1` cold CPU objects.
   - Recompiles only the `25` hot CPU shards at `/O2`, builds and `--link-audit`s the `v0.2.1-preview` runtime in staging, safely merges current runtime defaults into `nxrt.ini` while preserving your settings, and activates atomically with automatic rollback if interrupted.

### 3. Updating from `v0.2.0-preview`–`v0.2.4-preview` & Future Signed Updates

1. Close the game and old launcher; keep the existing game installation untouched.
2. Download the full signed `xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip` and verify its SHA-256 against the published `SHA256SUMS.txt`.
3. Extract into a **new, separate portable launcher folder**, open `xc3-launcher.exe`, and select the existing game installation.
4. Click **Upgrade Runtime to v0.2.1-preview**. Compatible prepared data, all 153 verified lifted CPU objects from runtime `v0.2.0-preview`, shader packs, saves, mods, artwork, NVIDIA dependencies, settings and compatible pipeline caches are reused. The native runtime is rebuilt and relinked with transactional rollback if interrupted.

- **Automatic notifications & signed updates:** The launcher checks GitHub Releases on startup (configurable under **Updates**). Launcher-only updates can use signed incremental packages where available; runtime-scoped releases require the appropriate runtime upgrade. See [docs/UPDATING.md](docs/UPDATING.md).

### Bundled Toolchain & External Microsoft Dependencies

- **Already bundled inside `toolchain\` (no manual developer setup required):** Portable Python `3.11.9` (`Pillow`, `zstandard`, `capstone`, `lz4`), `LLVM 19.1.7` (`clang-cl`, `lld-link`, `llvm-lib`), `CMake 3.31.6`, `Ninja 1.12.1`, `NASM 2.16.03`, Khronos `SPIRV-Tools 1.4.363.0` + `glslangValidator 16.7.0`, precompiled generic `spirv_harness.exe`, FFmpeg + `libvpx`/`libvorbis`/`libogg` media kit, 6 graphics source archives (`SDL3`, `ImGui`, `VMA`, `zstd`, `Vulkan-Headers`, `volk`), and pinned upstream `NXRT`/`nxrecomp`/`nso-reader` sources.
- **Automatic official Microsoft downloads (only if absent on your PC, after explicit user consent):**
  - **Microsoft Windows SDK C++ (`10.0.26100.4948`)** via official NuGet (~65 MiB) — headers, x64 import libraries, `rc.exe`, and `mt.exe`.
  - **Microsoft Visual C++ `14.44` CRT & Linker** via official Visual Studio channel VSIX packages (~77 MiB) — CRT headers, x64 static libraries, and `link.exe`.

For full dependency manifests and notices, inspect `DEPENDENCIES.json` inside the release package, [docs/QUICKSTART.md](docs/QUICKSTART.md), and [docs/BUILD.md](docs/BUILD.md).

---

## Supported Game Version

- **Title:** Xenoblade Chronicles 3 — Nintendo Switch 2 Edition
- **Display Version:** `3.0.0`
- **Program ID:** `040074F013262001`

Other game versions, base Switch 1 builds, or modified dumps are **not tested** and fail input verification before staging.

---

## Hardware Requirements

### Tested Hardware (Development System)

The figures reported in this repository were measured on a single development machine:

- **CPU:** Intel Core i5-10400 (`6C / 12T`, `x86-64-v3`)
- **GPU:** NVIDIA GeForce RTX 3060 12 GB (Vulkan 1.3 driver)
- **RAM:** 16 GB
- **Storage:** SSD (~32.2 GB required for NUP preparation plus working build/shader space)
- **OS:** Windows 11 x64
- **Controller:** Sony PlayStation DualSense (wired USB)

In controlled benchmarks on this reference system (Fixed `1920×1080`, Native render quality, TAAU, VSync, 60 FPS cap, frame generation off, general game mods disabled), the public `v0.2.0-preview` selective-`/O2` build (without PGO) reached **`59.8–59.9 FPS`** on the title screen (1% low `48.0–48.5 FPS`, GPU pass time `4.30–4.49 ms`, `0` oversized-buffer PCIe escapes, ~`21%` fewer recorded NVN commands vs `v0.1.x`/`P2.1`) and averaged **`51.4 FPS`** (`48.9–58.5 FPS`, 1% low `32.9–45.0 FPS`) in warm Eagus Wilderness gameplay, closely tracking the local P3 PGO reference (`59.9 FPS` title, `51.9 FPS` Eagus average, `+0.65 ms` `guest_other` delta without PGO). *(The private development LLVM 19 PGO profile is game-derived and not redistributed; tooling for optional local PGO training is included. These figures are from a single reference hardware configuration and do not represent locked 60 FPS across the entire game — heavy combat and CPU-intensive areas can still experience frame drops and occasional stuttering.)*

### Preliminary Requirements

- 64-bit Windows 10 or Windows 11
- **Minimum CPU:** 64-bit `x86-64` CPU with `CMPXCHG16B` (the installer automatically selects safe `x86-64` codegen when `x86-64-v3` features are unavailable)
- **Recommended CPU:** `x86-64-v3` (`AVX2`, `FMA`, `BMI2`, `F16C`, `LZCNT`, `MOVBE`) — automatically enabled when supported
- Vulkan 1.3 capable GPU with up-to-date drivers
- 16 GB RAM recommended (with `R5-LAZY-VAMM` enabled)
- SSD with sufficient space for local compilation and shader caching

### Untested Hardware

- **AMD Radeon and Intel Arc GPUs** have not yet been validated.
- **Other CPU architectures** and lower-RAM configurations have not been validated.
- **60 FPS is not guaranteed** across all hardware configurations or all game areas.

---

## Controller Support

- Native **SDL3** gamepad support for Xbox, PlayStation DualShock 4, PlayStation DualSense, and Nintendo controllers.
- **Native button prompt overlays** (`Nintendo`, `Xbox`, `PS4`, `PS5`, `Auto`) mounted through a read-only synthetic ARH/ARD overlay at startup (changing artwork profiles requires restarting the game).
- Wired DualSense automatic PS5 prompt selection has been verified locally. **Bluetooth controller transport** and full physical button-matrix testing remain open.
- Community button prompt archives are **not redistributed** in this repository; users import original archives locally through the **Mods** page. See [docs/MODS.md](docs/MODS.md).

---

## Controls and Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `F1` | Open / close the in-game settings menu |
| `F10` | Toggle the performance telemetry & frametime graph HUD |

Keyboard and gamepad bindings are configurable through the launcher and `controls.ini`. See [docs/SETTINGS.md](docs/SETTINGS.md).

---

## Language Support

- **English (`en-US`)** is the official project language and the default on every fresh installation regardless of Windows display language.
- Optional interface languages available in both the launcher and native `F1` menu:
  - English (`en-US`)
  - Simplified Chinese (`zh-CN`)
  - Japanese (`ja-JP`)
  - Brazilian Portuguese (`pt-BR`)
  - Spanish (`es-ES`)
- Application UI language is stored independently from in-game text and voice settings. See [docs/LANGUAGES.md](docs/LANGUAGES.md).

---

## Validation & Known Limitations

- **Verified highlights (`v0.2.0`–`v0.2.5-preview`):**
  - **Vulkan stability hotfix (`v0.2.1-preview` runtime):** Buffer-access robustness, GPU resource lifetime and pipeline fallback corrections; local RTX 3060 Daedal Isle tests passed without the reported freeze or temporary missing scenery. Issue #16 remains open for reporter validation.
  - **P3 runtime & title-screen performance recovery (`v0.2.0-preview` runtime):** Local VRAM mirroring for eligible oversized GPU buffers, `cap_ensure()` submission memoization, NVN recording deduplication, disabled cold GPL background compile storms (`gpl_cold = 0`), and selective `/O2` compilation of the 25 hot lifted shards. Title-screen performance recovery was confirmed by the project owner on the reference i5-10400 + RTX 3060 system.
  - **Graphics, NVIDIA DLSS/DLAA & resolution policies:** Fixed native `1920×1080` and Dynamic resolution policies across launcher, `F1`, and `F10` telemetry; integrated official NVIDIA Streamline `2.14.16` dependency manager with SHA-256 verification, repair, local ZIP import, and TAAU fallback.
  - **Universal RomFS mods & external save compatibility:** Separate **Game Mods** and **Controller Artwork** management, multi-archive ARH/ARD overrides, Switch 1 `NVN1` shader conversion with `gl_Position` Z-prepass alignment, and external Switch/emulator save discovery, active-account mapping, native migration, and transactional backups.
  - **Installation & Smart Updater hardening (`v0.2.1`–`v0.2.4-preview`):** Unicode NASM/`dav1d` path compatibility, automatic startup update notifications, deterministic build timestamps, independent launcher/runtime versioning, persistent `.ouroboros-update/helper.log` with readiness handshake, `ShellExecuteExW` elevation fallback, and safe legacy `save/` root handling *(external confirmation on Issues #13 & #14 pending)*.
  - **Preserved `v0.1.1` / `v0.1.2` reliability:** Clang `19.1.7` + MSVC `14.44` compatibility (BUG-001), Windows 8.3 short-path normalization (BUG-003), Steam shortcut creation/direct launching (BUG-004), and RSA-3072 signed update manifests.
- **Known limitations (preview release):**
  - **Open Issue [#10](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/10) — Intermittent `VK_ERROR_DEVICE_LOST` / GPU freeze (under investigation, NOT yet fixed):** Some systems may experience a Vulkan device-lost freeze during extended gameplay when `p3_rec_dedup = 1` is active. **Temporary workaround:** open `nxrt.ini` in your game installation folder and set `p3_rec_dedup = 0` until a proper runtime fix is released. See [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).
  - **Issue [#16](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/16) — Rendering freeze / device loss:** Mitigated in local gameplay tests with the new runtime; confirmation on the reporter’s RTX 2070 remains pending. The underlying fault is not conclusively resolved across all hardware.
  - **Heavy combat & CPU-heavy areas:** Performance drops can still occur during heavy combat and in CPU-intensive open-world regions.
  - **Stuttering:** Occasional traversal or pipeline-compilation stuttering remains.
  - **Third-party mods:** Mod compatibility is not universal; some third-party Switch 1 outfit mods (such as Nia's custom cosplay during camera-proximity fading) may exhibit flickering or graphical incompatibilities.
  - **Local PGO not redistributed:** Game-derived LLVM PGO profiles are not distributed in public packages; clean installs build selective `/O2` on the 25 hot shards and provide optional local PGO training scripts.
  - **Hardware & playthrough scope:** Performance varies with hardware and configuration. Full campaign and DLC playthrough validation, **AMD Radeon / Intel Arc GPUs**, **Bluetooth controllers**, Steam Input / Big Picture profiles, interactive UAC elevation confirmation on `RUNASADMIN` systems, and broader clean-host coverage remain open.
  - **Upcoming / not yet implemented:** Ultrawide aspect-ratio support, arbitrary custom internal resolution targets beyond Fixed `1080p` / Dynamic, keyboard-and-mouse gameplay controls, and cheats are not included in `v0.2.5-preview`.
- **Some in-game tutorial illustrations** still display original Nintendo controller diagrams even when Xbox or PlayStation overlays are active.
- **External build toolchain required when compiling manually from source:** Users building outside the prepackaged release need MSVC/Windows SDK, LLVM (`clang-cl`), pinned upstream `NXRT`/`nxrecomp` checkouts, FFmpeg/codec libraries, and `SPIRV-Tools`.

## Documentation

- [Quick Start Guide](docs/QUICKSTART.md) — Step-by-step installation and prerequisites
- [Mods & Controller Artwork](docs/MODS.md) — Built-in mod manager and local prompt archive import
- [Smart Updater & Migration](docs/UPDATING.md) — Independent launcher/runtime versioning, signed updates, migration, and recovery
- [Steam Integration](docs/STEAM.md) — Add to Steam, direct game launching, and shortcut backup
- [Compatibility & Validation](docs/COMPATIBILITY.md) — Tested features, hardware scope, and open checks
- [Troubleshooting](docs/TROUBLESHOOTING.md) — Common errors, Issue #10 temporary workaround, updater logs, and diagnostics export
- [Settings](docs/SETTINGS.md) · [Languages](docs/LANGUAGES.md) · [Building from Source](docs/BUILD.md) · [Release Doc Sync Checklist](docs/DOCUMENTATION_SYNC_CHECKLIST.md)

---

## Credits and Acknowledgments

### Primary Projects & Technical Foundations

- **[weile10000 — XC2 NS2 Recomp](https://github.com/weile10000/xc2-ns2-recomp):** Direct upstream runtime (`NXRT`) and static-lifting (`nxrecomp`) source dependency, and primary Windows architectural reference.
- **[leitoga — XC3 PC Port for Linux](https://github.com/leitoga/XC3-PC-PORT):** XC3 input layout, NSO reader reference, and shader investigation reference.
- **[Duck912 — XCDE NS2 Recomp](https://github.com/Duck912/xcde-ns2-recomp):** Windows architecture and launcher reference.
- **[Goldoire — fefw-recomp](https://github.com/Goldoire/fefw-recomp):** Upstream static-lifting and `NXRT` runtime foundation.
- **[jmars125 — xc3-recomp](https://github.com/jmars125/xc3-recomp):** Compatible NSO reader reference for local RELR generation.

*(External project maintainers are not affiliated with and did not personally work on Project Ouroboros.)*

### Community Controller Artwork (Local User Import Only — Not Redistributed)

- **gaun217** — [PlayStation 4 & PlayStation 5 Button Prompts](https://gamebanana.com/mods/645044) (`CC BY-NC-ND 4.0`)
- **mega pilk** — [Xbox Button Prompts](https://gamebanana.com/mods/640770) (`CC BY-NC-ND 4.0`)

### AI-Assisted Development

Project Ouroboros was developed with engineering assistance from **OpenAI Codex** and **Google Antigravity**.

For full dependency attributions, commit pins, and license notices, see [CREDITS.md](CREDITS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), and [CODE_PROVENANCE.md](CODE_PROVENANCE.md).

---

## License

Project Ouroboros first-party source code is licensed under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](LICENSE).

Third-party libraries, upstream components, and runtime notices retain their respective licenses and copyright notices. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and `licenses/`.

---

## Legal Notice

Project Ouroboros is an independent, unofficial project focused on interoperability and game preservation. It is not affiliated with, endorsed by, or sponsored by **Nintendo** or **MONOLITH SOFT**.

All game titles, characters, trademarks, and original game assets belong to their respective rights holders. Users are solely responsible for obtaining and using their own game data in compliance with applicable laws.
