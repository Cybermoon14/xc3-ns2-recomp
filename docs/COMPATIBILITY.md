# Compatibility & Validation Status

This document summarizes what has been verified on the development system and what remains open before a final `v0.1.0` public release.

## Supported Game Input

| Item | Status | Details |
| :--- | :--- | :--- |
| Xenoblade Chronicles 3 — Nintendo Switch 2 Edition `3.0.0` (`040074F013262001`) | **Supported** | Plaintext NUP and read-only extracted (`exefs` + `content`) layouts verified on development host |
| Base Switch 1 dumps / other versions | **Unsupported** | Rejected at input validation before staging |

## Feature & Runtime Matrix

| Area | Status | Evidence / Scope |
| :--- | :--- | :--- |
| Boot, Title Screen, Opening Movies (4K VP9 Vulkan Video) | **Implemented** | 3 consecutive opening movies verified with hardware decode and `0` audio underruns |
| Early Gameplay (Everblight Plain combat, exploration, tutorial JPEGs) | **Implemented** | Verified with 16 complete SDK libjpeg-turbo NEON entries and 30,776-module Vulkan 1.3 shader pack |
| Save Creation, Cold Continue, Backup/Export/Import | **Implemented** | Verified byte-identical round-trip across 6 save slots |
| Sustained Play Stability | **Partial** | Tested up to 30-minute continuous field soak on RTX 3060 + 16 GB RAM (`R5-LAZY-VAMM`) |
| Full Campaign & DLC Playthrough | **Open** | Later chapters, side content, and DLC areas have not yet been fully playtested |
| Performance (~60 FPS @ 1080p) | **Partial** | Measured `59.4–59.7 FPS` in warm-cache opening/field benchmarks on i5-10400 + RTX 3060; heavy real-time cutscenes and non-PGO `/O1` builds can dip below 60 FPS |
| Optional LLVM PGO Optimized Build | **Experimental** | Toolchain scripts included; matched benchmark acceptance pending |
| NVIDIA GeForce GPUs (RTX 3060 tested) | **Tested** | Vulkan 1.3 driver + TAAU, DLSS, and FSR 3 paths exercised |
| AMD Radeon & Intel Arc GPUs | **Not Tested** | Requires community/hardware testing |
| Wired Controllers (SDL3 + DualSense) | **Implemented** | Wired DualSense automatic PS5 prompt mount verified; virtual Xbox/PS/Switch Pro tested |
| Bluetooth Controllers | **Not Tested** | Physical Bluetooth transport and haptics remain open |
| Clean-Host Windows Standalone Installation | **Pending** | Isolated dependency-denial checks passed on dev host; full clean-machine installation acceptance is open |
