# Project Ouroboros v0.2.0-preview — Graphics, Performance & Mod Compatibility Update

**Beyond the limits of Aionios.**

> **IMPORTANT — BRING YOUR OWN GAME (PREVIEW RELEASE)**
> This package does **not** include Xenoblade Chronicles 3, game dumps, ROMs, encryption keys, compiled game executables, game-derived shaders, or game-derived PGO profiles. You must supply your own legally acquired **Xenoblade Chronicles 3 — Nintendo Switch 2 Edition v3.0.0 (`040074F013262001`)** plaintext NUP or extracted dump.

---

## Performance Improvements

- **Local VRAM mirroring for oversized GPU buffers:** Eligible large vertex and storage buffer bindings (`mirror_granule_mb = 128`, `mirror_max_bind_mb = 256`, `<= 8 MiB` upload slicing on GPUs with `>= 2048 MiB` mirror budget) now stay in device-local VRAM instead of escaping over PCIe into system RAM.
- **Submission-local memoization & replay efficiency:** Added a 64-entry per-submission `cap_ensure()` memoization cache, combined replay observation/invalidation scans, and reduced redundant write-watch and mirror-lookup overhead.
- **NVN command recording & handle optimization:** Added ABI-safe `thread_local` per-`CmdList` `hold()` and redundant state/bind deduplication (`[nvn] p3_rec_dedup`), stack-allocated handle drop buffering, and selective `x86-64-v3` host code generation on hot NVN translation units.
- **Selective `/O2` hot lifted-code compilation & CPU compatibility:** Public installations now automatically compile the 25 hottest lifted CPU shards at `/O2` and the remaining 128 cold shards at `/O1`, while automatically detecting host CPU ISA (`x86-64-v3` when supported, safe `x86-64` fallback on pre-AVX2 CPUs).
- **Improved pipeline compilation scheduling:** Disabled unnecessary cold GPL background shader compilation by default (`[nvn] gpl_cold = 0`) and persisted expensive (`>= 50 ms`) Vulkan graphics pipelines on orderly exit.

### Reference Benchmarks (Single Hardware Configuration)

Measured on the project reference PC (**Intel Core i5-10400, NVIDIA GeForce RTX 3060 12 GB, 16 GB RAM, Windows 11**, Fixed `1920×1080`, TAAU, VSync, 60 FPS limit, general game mods disabled):

- **Title screen (Public selective `/O2` build, no PGO):** `50.4 FPS` (`P2.1`) → **`59.8–59.9 FPS`** (`1% low 48.0–48.5 FPS`, GPU pass time `4.30–4.49 ms`, `0` oversized-buffer PCIe escapes, `8,110–8,153` recorded cmds/f — matching the local P3 PGO build's `59.9 FPS` / `4.47–4.58 ms` GPU)
- **Eagus Wilderness warm gameplay (paired 60 s window):** Public selective `/O2` (no PGO) averaged **`51.4 FPS`** (`48.9–58.5 FPS`, `1% low 32.9–45.0 FPS`, `guest_other 12.44 ms`) vs accepted local P3 (with PGO) averaging **`51.9 FPS`** (`49.1–55.8 FPS`, `1% low 35.9–41.4 FPS`, `guest_other 11.79 ms`)

*Transparency note: These measurements are from a **single reference hardware configuration** and must not be extrapolated to locked 60 FPS across the entire game. The private development LLVM 19 PGO profile is game-derived and **not redistributed** in public archives; clean public installations automatically reproduce all P3 runtime, VRAM mirroring, NVN recording, pipeline, and selective `/O2` hot-shard optimizations, and bundle `scripts/train_r3_pgo.py` + `launcher/build_profile_variant.py` for users who wish to train a local PGO profile from their own gameplay.*

---

## Graphics & Reconstruction

- **True native `1920×1080` internal rendering in Fixed mode:** Restored true `1920×1080` internal 3D rendering and prevented unwanted dynamic resolution drops to `960×540` while Fixed mode is selected, with accurate `F10` scene/output telemetry.
- **Optional Dynamic Resolution:** Switch seamlessly between Fixed native `1920×1080` and Dynamic resolution across the launcher **Graphics** page and the in-game `F1` menu.
- **Integrated NVIDIA DLSS / DLAA dependency manager:** Download, SHA-256 verify, repair, import local archives, or roll back the official **NVIDIA Streamline `2.14.16`** bundle directly from **Graphics**, with DLAA and Dynamic DLSS presets and clean fallback to built-in TAAU.
- **Improved visual fidelity & shader-pack integrity:** Write-protected the sealed `30,776`-entry base shader pack (`shader_pack_write = 0`), fixed sampler cache identity when LOD bias changes, preserved built-in TAAU, Spatial, and experimental FSR 3 paths, and added `gl_Position` FMA-order Z-prepass alignment for Switch 1 `NVN1` mod vertex shaders.

---

## Mod Compatibility

- **Universal RomFS game mod manager:** Dedicated **Mods -> Game Mods** workflow supporting loose-file and multi-archive `ARH`/`ARD` overrides, DLC resource routing, enable/disable toggles, priority ordering, conflict detection, and safe archive extraction (ExeFS binary patches `.nso`/`.ips`/`.pchtxt` remain blocked).
- **Separate Controller Artwork library:** PlayStation 4, PlayStation 5, and Xbox community button-prompt overlays remain managed cleanly under **Mods -> Controller Artwork** (local user import only; third-party artwork is not redistributed).
- **Switch 1 `NVN1` mod shader conversion:** Compatible mod shaders are translated locally into a dedicated secondary mod shader cache (`mods/game/shaders/spirv`) without modifying the base shader pack.

---

## Save Management

- **Import compatible saves exported from Nintendo Switch emulators and original Switch 1 hardware:** Automatic discovery of flat and nested exported save folders/archives, autosave (`bf3game00a.sav`) recognition, active-account UID mapping, and supported native save migration to the Switch 2 Edition `3.0.0`. *(Project Ouroboros imports already-exported save files/archives stored locally on your PC; it does not connect directly to a Nintendo Switch console or extract saves directly from emulators.)*
- **Safe save backup & restoration:** Transactional backups created before import, improved validation and error reporting, and safe local restoration.

---

## Installation & Launcher

- **Preserved reliability fixes:** Retains Clang `19.1.7` + MSVC `14.44` toolset compatibility (BUG-001), transactional COFF-verified object caching, Windows 8.3 short-path normalization (BUG-003), Steam shortcut creation/repair and `--steam-play` direct launching (BUG-004), DualSense/SDL3 controller support, audio/video playback, and 5-language UI (`en-US`, `pt-BR`, `ja-JP`, `es-ES`, `zh-CN`).
- **Clear Launcher vs. Runtime vs. Game versioning:** Home, Diagnostics, and About now display your Launcher version (`v0.2.0-preview`), installed Runtime version, and target Game version (`3.0.0`) separately so partially migrated installations are never misreported.

---

## Updating from Previous Versions (`v0.1.0` / `v0.1.1` / `v0.1.2-preview`)

> **How existing `v0.1.2-preview` users obtain `v0.2.0-preview`:** Because `v0.2.0-preview` updates the native `xc3.exe` runtime, the legacy `v0.1.2-preview` Smart Updater intentionally blocks automatic launcher-only replacement and directs you to the GitHub Releases page. Download the full Windows x64 ZIP (`xc3-ns2-recomp-v0.2.0-preview-windows-x64.zip`) from the release page — no launcher-only incremental ZIP is issued for this release.

You do **not** need to re-extract your NUP or regenerate shaders:

1. Close `xc3.exe` and your previous launcher. Keep your existing game folder, saves, mods, controller prompts, settings, shaders, and `_toolchain` directory in place.
2. Extract `xc3-ns2-recomp-v0.2.0-preview-windows-x64.zip` into a **separate portable launcher folder** and open `xc3-launcher.exe`.
3. Select your existing game installation if needed and click **Upgrade Runtime to v0.2.0-preview** on **Home**.
   - Reuses prepared game data, saves, mods, controller prompts, verified `30,776`-entry shader pack, and all `128` verified `/O1` cold CPU objects.
   - Recompiles only the `25` hot shards at `/O2`, builds and `--link-audit`s the new `v0.2.0-preview` runtime in staging, safely merges P3 defaults into `nxrt.ini`, and activates atomically with automatic rollback if interrupted or canceled.

---

## Known Issues & Limitations

This is a **PREVIEW** release:

- **Heavy combat & CPU-heavy regions:** Frame-rate drops can still occur during heavy combat and in CPU-intensive open-world areas.
- **Stuttering:** Occasional traversal or pipeline-compilation stuttering remains.
- **Third-party outfit mods:** Not every third-party Xenoblade Chronicles 3 mod is compatible; some Switch 1 outfit mods (such as Nia's custom cosplay during camera-proximity fading) can exhibit flickering or visual artifacts.
- **Hardware & playthrough scope:** Performance varies with hardware and settings. Full campaign and DLC playthrough validation, AMD Radeon and Intel Arc GPUs, Bluetooth controllers, Steam Input / Big Picture mode, and broader clean-host installation testing remain open.
- **Save compatibility:** External save migration covers verified layouts and supported payloads; universal compatibility across every game patch or modified save is not guaranteed.

---

## Credits

- **[weile10000 — XC2 NS2 Recomp](https://github.com/weile10000/xc2-ns2-recomp)** & **[Goldoire — fefw-recomp](https://github.com/Goldoire/fefw-recomp):** Direct upstream `NXRT` runtime and `nxrecomp` static-lifting foundation.
- **[leitoga — XC3 PC Port for Linux](https://github.com/leitoga/XC3-PC-PORT)**, **[Duck912 — XCDE NS2 Recomp](https://github.com/Duck912/xcde-ns2-recomp)**, and **[jmars125 — xc3-recomp](https://github.com/jmars125/xc3-recomp):** Technical and architectural references.
- **Community Controller Artwork Authors (local import only, not redistributed):** `gaun217` (PS4/PS5 prompts) and `mega pilk` (Xbox prompts).

*(Project Ouroboros is an independent unofficial fan project unaffiliated with Nintendo or MONOLITH SOFT.)*
