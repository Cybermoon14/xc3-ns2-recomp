# Architecture

Project Ouroboros separates the **redistributable Windows frontend/tooling** from **locally built game-specific artifacts**.

## High-Level Layers

1. **WPF Graphical Launcher (`launcher/`):**
   - Native `.NET 10` / WPF desktop application with a dark `WindowChrome` shell, 12 dedicated screens, embedded vector icons (`Icons.cs`), and shared `nxrt.ini` / `controls.ini` configuration binding (`RuntimeConfig.cs`).
   - Uses `Locale.cs` and embedded UTF-8 catalogs (`localization/*.json`) with English (`en-US`) as the unconditional fresh-install default.
   - Idle CPU usage is event-driven (`0%` polling while the game runs).
2. **Local Preparation & Maintenance Worker (`launcher/backend.py`, `clean_install.py`, `build_*.py`, `tools/`):**
   - Invoked by the launcher as a subprocess to validate NUP/extracted inputs, generate the module map, drive `nxrecomp` + `clang-cl` + `CMake`/`Ninja`, run the offline shader pipeline, import community controller archives, back up/restore saves, and verify/repair installations.
3. **Native Windows Runtime Integration (`runtime/first_boot/`, `runtime/windows_native/`):**
   - Builds on the pinned `NXRT` (`v0.3.6`) Vulkan/SDL3/XAudio2/FFmpeg runtime via deterministic patch scripts (`tools/patch_r3_*`, `patch_r4_sured.py`, `patch_r5_stability.py`, `patch_r6_romfs.py`).
   - Key XC3-specific subsystems:
     - **Direct tail-call dispatch (`OUROBOROS_R3_DISPATCH`)** and **verified uncontended SDK mutex CAS HLE (`xc3_fast_hle.cpp`)** for 7 XC3 `3.0.0` routines.
     - **Demand-committed guest physical memory (`R5-LAZY-VAMM`)** preserving XC3's 10.5 GiB Switch 2 address space while reducing host Private Commit on 16 GB RAM PCs.
     - **`subsdk1` `R_AARCH64_TLSDESC` (`1031`) host resolution** eliminating unhandled relocations across all 7 NSOs.
     - **Coalesced NVN write-watch polling** and **8-slot `MultiPoolSnap` texture pool caching**.
     - **Anti-ghosting TAAU** plus optional **NVIDIA DLSS** and **AMD FSR 3** temporal resolve paths (`frame_gen = off` by default).
     - **Startup-scoped read-only ARH/ARD synthetic RomFS overlay (`controller_prompts.cpp`)** for Xbox, DualShock 4, and DualSense button prompts with automatic fallback to original Nintendo resources.
     - **Localized in-game `F1` menu & `F10` telemetry HUD (`xc3_play_ui.cpp`)** reading the same UTF-8 catalogs and INI settings as the launcher.
     - **Native Windows branding (`resources/windows/xc3.rc`)** embedding `assets/branding/ouroboros.ico` and version metadata directly into `xc3.exe`.

## Launcher updates and Steam

The WPF Updates page delegates release discovery, staging, and hashing to isolated bundled Python. A verified bootstrap helper takes ownership only after the launcher exits and retains a minimal rollback journal until startup confirmation. Signed manifests limit automatic replacement to managed launcher files. [Migration and rollback](UPDATING.md)

The Home page can manage a standard Steam shortcut for a selected account. The shortcut targets the launcher in a lightweight launch mode that shares its existing executable verification and native launch arguments. [Steam integration](STEAM.md)

## Configuration & Storage Separation

- Game inputs remain **read-only**.
- Writable state (`nxrt.ini`, `controls.ini`, `save/account`, `pipeline_cache.bin`, `boot.log`, imported controller overlays) lives strictly inside the user's chosen installation directory.
- Configuration and save edits are blocked by the launcher while `xc3.exe` is running and reloaded when the game exits.
