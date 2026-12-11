# Compatibility & Validation Status

This document summarizes what has been verified for **`v0.2.4-preview`** (Launcher `v0.2.4-preview` · Native Runtime `v0.2.0-preview` · Game `3.0.0`) and what remains open.

## Supported Game Input

| Item | Status | Details |
| :--- | :--- | :--- |
| Xenoblade Chronicles 3 — Nintendo Switch 2 Edition `3.0.0` (`040074F013262001`) | **Supported** | Plaintext NUP and read-only extracted (`exefs` + `content`) layouts verified on development host |
| Base Switch 1 dumps / other versions | **Unsupported** | Rejected at input validation before staging |

## CPU & Hardware Support

| Hardware | Support Level | Notes |
| :--- | :--- | :--- |
| `x86-64-v3` CPUs (`AVX2`, `FMA`, `BMI2`, `F16C`, `LZCNT`, `MOVBE`) | **Recommended** | Automatically selected at build time (`Intel Core i5-10400` reference system) |
| Baseline `x86-64` CPUs with `CMPXCHG16B` (pre-AVX2) | **Fallback supported** | Automatically selects safe `x86-64` compilation without AVX2/FMA instructions; performance not yet benchmarked on older CPUs |
| NVIDIA GeForce GPUs (Vulkan 1.3) | **Tested (RTX 3060 12 GB)** | Built-in TAAU, Spatial, and official NVIDIA Streamline `2.14.16` DLSS/DLAA supported |
| AMD Radeon & Intel Arc GPUs | **Not Tested** | Requires community/hardware testing |
| System RAM | **16 GB recommended** | `R5-LAZY-VAMM` enabled by default; lower RAM configurations not tested |

## Feature & Runtime Matrix

| Area | Status | Evidence / Scope |
| :--- | :--- | :--- |
| Boot, Title Screen, Opening Movies (4K VP9 Vulkan Video) | **Implemented** | Title-screen recovery confirmed by project owner (`50.4 -> 59.8 FPS`, GPU `19.23 -> 4.06–4.42 ms` on reference i5-10400 + RTX 3060 at Fixed `1080p` TAAU); 3 consecutive opening movies verified with `0` audio underruns |
| Field Exploration & Heavy Combat | **Partial** | Improved by P3 VRAM mirroring, NVN dedup, `gpl_cold = 0`, and selective `/O2` hot shards, but heavy combat and CPU-intensive regions can still drop below 60 FPS and exhibit occasional stuttering. Open [Issue #10](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/10) (`VK_ERROR_DEVICE_LOST` with `p3_rec_dedup = 1`) has a temporary `p3_rec_dedup = 0` workaround while under investigation |
| Fixed `1920×1080` & Dynamic Resolution Policies | **Implemented** | Verified in launcher **Graphics**, `F1` menu, `--link-audit`, and `F10` scene/output telemetry |
| NVIDIA DLSS / DLAA Dependency Manager | **Implemented** | Official Streamline `2.14.16` download, SHA-256 verification, repair, local ZIP import, rollback, and TAAU fallback |
| Universal RomFS Game Mods & NVN1 Shaders | **Implemented / Partial** | Separate **Game Mods** & **Controller Artwork**, multi-archive ARH/ARD overrides, DLC routing, and Switch 1 `NVN1` shader conversion with `gl_Position` Z-prepass alignment; some third-party outfit mods (e.g., Nia camera-near fade) remain experimental |
| External Switch & Emulator Save Import / Migration | **Implemented** | Layout discovery, autosave (`bf3game00a.sav`) recognition, active-account mapping, native migration, and transactional backup/restore verified; universal compatibility across every game patch/save variant is not guaranteed |
| Sealed 30,776-Entry Base Shader Pack | **Implemented** | Verified locally (`shader_pack_write = 0` write protection); generated locally from user game input, never redistributed |
| Wired Controllers (SDL3 + DualSense) | **Implemented** | Wired DualSense automatic PS5 prompt mount verified; virtual Xbox/PS/Switch Pro tested |
| Bluetooth Controllers | **Not Tested** | Physical Bluetooth transport and haptics remain open |
| Standalone Installation & Runtime Upgrade (`v0.1.x -> v0.2.x`) | **Partial** | Preserves `v0.1.1` MSVC `14.44` / Clang `19.1.7` fix, adds Unicode NASM/`dav1d` compatibility (`v0.2.1`), deterministic build timestamps (`v0.2.3`), and transactional `upgrade-runtime` with P3 config merge and rollback; broader clean-host coverage remains open |
| Smart Updater & Production Signing | **Implemented / Partial** | RSA-3072 manifest verification, automatic startup update notifications (`v0.2.2`), independent launcher/runtime versioning (`v0.2.3`), persistent `helper.log`, readiness handshake, `ShellExecuteExW` elevation fallback, and safe legacy `save/` handling (`v0.2.4`); external confirmation on Issues #13 & #14 (including live interactive UAC on `RUNASADMIN`) remains open |
| Steam Library Integration & Direct Launch | **Partial** | Shortcut creation, duplicate repair, and `--steam-play` direct game launch validated by project owner; Steam Input & Big Picture remain open |
| Full Campaign & DLC Playthrough | **Open** | Later chapters, side content, and DLC areas have not yet been fully playtested |
