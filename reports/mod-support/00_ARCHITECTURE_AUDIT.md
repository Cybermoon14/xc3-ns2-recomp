# Phase 0 — Universal Mod Support Architecture Audit

**Branch:** `feature/general-romfs-mod-support` (based on `main` @ `e97dceab504cdafe50fb8dd12262d3e122707cd2`)  
**Target Title:** Xenoblade Chronicles 3 Nintendo Switch 2 Edition v3.0.0 (`040074F013262001`)  
**Audited Date:** 2026-12-09  

---

## 1. Executive Summary

Project Ouroboros currently exposes a **Mods** page in its WPF launcher that is exclusively a **controller button-prompt artwork importer** (`PS4`, `PS5`, `Xbox`), backed by fixed-SHA-256 whitelist matching (`tools/prepare_controller_prompts.py`), hardcoded `XCPR6A1` bundle serialization (`runtime/first_boot/controller_prompts.cpp`), and an upstream `NXRT v0.3.6` RomFS overlay (`fs_romfs.cpp`) whose virtual ARH/ARD patching code is still hardcoded to Xenoblade Chronicles 2 (`bf2.arh` / `bf2.ard` and XC2 title IDs).

Submitting any general game mod archive (such as `nia_blade_cosplay.zip` or `mio_nia_blade_outfit_uncensored.zip`) to the existing Mods UI fails immediately in `launcher/backend.py` (`import_art()`) with:

```text
ValueError: not enough values to unpack (expected 1, got 0)
```

Furthermore, even if loose game files were placed directly on disk, XC3 Switch 2 loads almost all runtime character, UI, texture, audio, and shader-bearing resources through **five ARH/ARD pairs** located under `aoc/010074f013263009/romfs/`, rather than from the loose filesystem or from `bf3.arh` alone. Both reference Switch 1 community mods also embed **Switch 1 Maxwell `NVN1` (`CONTROL_ID == 1`) shader microcode**, which has **0% hash overlap** with the pre-translated Switch 2 `shaders.preload.pack` (`30,784` SPIR-V modules).

No general rewrite of the runtime filesystem is necessary. The existing `NXRT` layered RomFS builder (`fs_romfs.cpp` overridden via `tools/patch_r6_romfs.py` -> `fs_romfs_r6.cpp`) and secondary `ShaderCache` lookup (`nvn_shaders.cpp`) provide clean extension points to support general RomFS/ARH+ARD game mods alongside isolated controller prompt overlays.

---

## 2. Exact Call Chain of the Reported `artwork` Exception

Issue #4 reported the following failure when attempting to import community game mod ZIPs in the launcher:

```text
Worker (artwork) failed [Installation Error] (exit 2): not enough values to unpack (expected 1, got 0)
```

Audited call chain:
1. **UI Trigger (`launcher/Pages.cs`, L1614 / L1689):** `BuildMods()` presents a file picker (`Controller artwork (*.7z;*.zip)|*.7z;*.zip`) that executes `Run("artwork", folder, picker.FileName, encoder)`.
2. **Launcher CLI Dispatch (`launcher/MainWindow.xaml.cs`, L806–846):** Spawns `python.exe -B -X utf8 launcher/backend.py --cancel <cancelFile> artwork <folder> <archive> <encoder>`.
3. **CLI Command Handler (`launcher/backend.py`, L415–420):** Calls `import_art(Path(args.folder), Path(args.archive), Path(args.encoder))`.
4. **Exception Site (`launcher/backend.py`, L265–271):**
   ```python
   profile,= [key for key,(name,identity) in SUPPORTED.items()
              if archive.name.lower()==name.lower() and digest(archive)==identity]
   ```
   Where `SUPPORTED` (`ARCHIVES` in `tools/prepare_controller_prompts.py`, L25–29) contains only three fixed archives (`ps4buttons.7z`, `ps5buttons.7z`, `xc3_xbox_button_prompts.zip`). Any other filename or SHA-256 yields an empty list `[]`. Single-element tuple unpacking `profile, = []` raises `ValueError: not enough values to unpack (expected 1, got 0)`.
5. **Top-Level Handler (`launcher/backend.py`, L429–431):** Catches `(ValueError, RuntimeError)` and exits cleanly with status `2` after printing the raw exception message without directing the user to general game mod import.

---

## 3. Existing Infrastructure Audit & Extension Analysis

| Component | Exact Path | Current Role | Extension vs. Reuse Decision |
|---|---|---|---|
| **WPF Mods UI** | `launcher/Pages.cs` (`BuildMods`, L1600+) | Only imports PS4/PS5/Xbox controller artwork and selects prompt style (`controls/button_prompts`) | **Extend / Redesign:** Separate `Game Mods` (default) from `Controller Prompts`, add drag-and-drop, priority ordering, conflict view, preview image, search/filter, repair, and non-advertising note keeping Cheats separate. |
| **Worker CLI** | `launcher/backend.py` (L265–289, L393–435) | Runs `artwork` (`import_art`), `validate_overlay`, `check_installation`, saves, diagnostics | **Modify & Extend:** Fix `import_art` to reject non-artwork archives with an explicit actionable error pointing to `Game Mods`; add general mod CLI commands (`mod-inspect`, `mod-import`, `mod-list`, `mod-toggle`, `mod-reorder`, `mod-remove`, `mod-repair`, `mod-scan-conflicts`) serialized atomically per install. |
| **Controller Artwork Tooling** | `tools/prepare_controller_prompts.py`, `runtime/first_boot/controller_prompts.{h,cpp}` | Converts 3 specific SW1 prompt archives into `.wilay` TXTR records inside `mods/controller-prompts/<profile>/<mode>/` (`XCPR6A1`) and mounts `/bf3.ard` | **Preserve & Isolate:** Keep controller prompt layout under `mods/controller-prompts/` untouched; ensure runtime layered RomFS mounts `kPrompt` segments after/alongside general game mods without cross-contamination. |
| **Native RomFS Overlay** | `Toolchain/.../nxrt/.../services/fs_romfs.cpp` + `tools/patch_r6_romfs.py` -> `fs_romfs_r6.cpp` | `NXRT` `apply_mods()` builds layered RomFS + virtual `.ard` tail (`RawFile`/`StoredXbc1`) and rebuilds `arh1` trie via `compose_arh_layers()` — **but** hardcodes XC2 `bf2.arh`/`bf2.ard` and reads `[fs] mods` as a single folder or `mods/` with XC2 title IDs (`0100e9500403` / `04007ef01f8a`). | **Extend via `tools/patch_r6_romfs.py`:** Generalize `fs_romfs_r6.cpp` (compiled directly into `xc3.exe`, overriding `nxrt.lib`'s `fs_romfs.cpp.obj` before link) for XC3's **5 ARH/ARD pairs** (`/bf3`, `/dlc01/bf3_dlc01`..`/dlc04/bf3_dlc04`), loose RomFS replacements and new files, arbitrary replacement file sizes, per-mod priority ordering (`[mods] order`/`disabled` or active staged priority tree), while retaining `kPrompt` overlay injection cleanly. |
| **Shader Cache & Translation** | `Toolchain/.../nxrt/.../gfx/nvn/nvn_shaders.cpp`, `api_program.cpp` (`patch_r3_graphics_recovery.py`) | `ShaderCache::find()` hashes `(code, read_control(control))` for BOTH `NVN2` (`cid=201`) and `NVN1` (`cid=1`), checks `shaders.preload.pack` then `<shader_cache>/<hash>.spv`. R4 binding skips draws unless ALL stages link. | **Extend cleanly:** Override `nvn_shaders.cpp` -> `nvn_shaders_mod.cpp` in `runtime/windows_native/CMakeLists.txt` (same mechanism as `fs_romfs_r6.cpp` & `api_program_r3.cpp`) to add a read-only secondary mod shader cache (`[nvn] mod_shader_cache`, e.g., `mods/game/shaders/spirv`) loaded alongside base `shaders/` without mutating `shaders.preload.pack` or `ouroboros-install.json` hashes. |
| **Offline Translator** | `Toolchain/Portable/translator/spirv_harness.exe` + `spirv-tools/bin/spirv-val.exe` | Translates Switch NVN microcode (`NVN2` and `NVN1`) to Vulkan 1.3 SPIR-V offline and emits `results.tsv` resource bindings. | **Reuse directly during mod import/conversion:** Validated empirically to translate **189/189 (`100%`)** unique Switch 1 `NVN1` shaders across both reference mods with zero `spirv-val` failures. |
| **Install Integrity & Diagnostics** | `launcher/backend.py`, `launcher/clean_install.py` (`link_toolchain_identity`, `ouroboros-install.json`), `launcher/MainWindow.xaml.cs` | Checks `exe_sha256`, `shader_pack_sha256`, `relr.tsv`, `nxrt.ini`; exports redacted text reports. | **Preserve & Extend:** Ensure mod staging NEVER modifies verified core install artifacts (`game-input/`, `shaders/`, `xc3.exe`, `relr.tsv`). Add redacted mod state/priority/conflict/format logs to diagnostics exports while masking user home paths, Steam IDs, and irrelevant local filenames. |
| **Localization** | `launcher/Locale.cs`, `localization/{en-US,pt-BR,es-ES,ja-JP,zh-CN}.json`, `tools/make_ui_catalog.py` | 448 synchronized UI/overlay keys across 5 locales. | **Extend synchronously:** Add all new Game Mods, Conflict, Conversion, and Diagnostic strings to all 5 locale catalogs with automated key-parity verification. |

---

## 4. Critical Architectural Findings for Universal XC3 Mod Support

1. **Five-Archive Content Layout (`010074f013263009`):**
   - Verified in `M:\Nova pasta\boot.log` and disassembly of `main` NSO (`@0x133e0..0x134bc`): XC3 v3.0.0 mounts `aoc/010074f013263009/romfs` and opens `dlc04/bf3_dlc04.arh` through `dlc01/bf3_dlc01.arh`, plus `bf3.arh`.
   - Crucially, **`chr/ch/ch31021013.*` (Mio Nia outfit) resides exclusively in `dlc03/bf3_dlc03.arh/.ard` (`entry 102, 103` of 916 named paths), NOT `bf3.arh`**. And `aoc/010074f013263003/romfs/bf3_dlc03.*` is unused by the v3.0.0 Switch 2 process.
2. **Untouched ARH Decode Compatibility:**
   - Verified across all 5 XC3 `.arh` headers (`bf3.arh`: 158,208 table slots / 83,592 paths; `bf3_dlc01..04.arh`: 92 / 911 / 916 / 8,167 paths): `decode_arh_path_map()` in `fs_romfs.cpp` (`kTrieXor = 0x0C0CACACu`, `str ^ key ^ 0xF3F35353u`, bitwise-inverted trie nodes) matches `tools/audit_xc3_corpus.py`'s `ArchiveIndex` (`key ^ 0xF3F35353u`). Extending `apply_mods()` to iterate all 5 ARH/ARD pairs handles base game, DLC outfits (`dlc01`–`dlc04`), Expansion (`dlc04` Future Redeemed), and loose RomFS files uniformly.
3. **Immutable Base Installation Guarantee:**
   - All game mods live exclusively inside `<install>/mods/game/` (`catalog.json`, `packages/<mod_id>/...`, `shaders/spirv/`, `active/` or ordered layers). Neither `game-input/`, `shaders/`, `save/`, nor `mods/controller-prompts/` are mutated when importing, toggling, reordering, or removing game mods.
