# Phase 7 — Regression Tests & Verification Evidence

**Verified Branch:** `feature/general-romfs-mod-support` (based on `main` @ `e97dceab504cdafe50fb8dd12262d3e122707cd2`)
**Verification Test Suite:** [tests/test_universal_mod_support.py](file:///M:/Project%20Ouroboros/Development/tests/test_universal_mod_support.py)

---

## 1. Automated Python Suite (`unittest discover`)

Executed after all final code and localization edits using the bundled portable Python interpreter (`M:\Project Ouroboros\Toolchain\Portable\python\python.exe -B -m unittest discover -s tests -v`):

- **Total Discovered & Executed:** `121` tests in `97.329s` (`RC=0`)
- **Passed:** `115`
- **Failed / Errored:** `0`
- **Skipped:** `6` (explicitly listed below; skipped tests are NOT counted as passed)

### Exact Skipped Cases (6)
1. `test_cpp20_compile_and_link_in_unicode_path_with_contaminated_parent` (`test_community_installation.RealPortableCompilerRegression`) — `Portable Windows toolchain fixture not configured`
2. `test_real_clang_surfaces_sdk_stl_and_linker_failures` (`test_community_installation.RealPortableCompilerRegression`) — `Portable Windows toolchain fixture not configured`
3. `test_real_archive_inventory` (`test_controller_prompts.ControllerPromptTests`) — `Private mod archives unavailable`
4. `test_end_to_end_synthetic_portable_pipeline_isolated_path` (`test_object_cache_and_pipeline.PortablePipelineSyntheticIntegrationTest`) — `Portable toolchain or test Windows SDK/MSVC cache not staged locally`
5. `test_published_launcher_and_native_exe_have_embedded_icons` (`test_premium_launcher.PremiumLauncherTests`) — `Published executables not staged locally`
6. `test_published_launcher_starts_in_english_and_switches_locale` (`test_premium_launcher.PremiumLauncherTests`) — `Published Windows launcher not present`

### Universal Mod Support Coverage (`tests/test_universal_mod_support.py`)
All new regression tests passed cleanly (`0` skipped inside this suite when local reference mods + `M:\Nova pasta` are present):
- `PatchersTests`:
  - `test_patch_r6_romfs_handles_real_nxrt_source_when_present` (verifies multi-archive `/bf3.arh`, `/dlc03/bf3_dlc03.arh`, `/dlc04/bf3_dlc04.arh`, XC3 title IDs `040074f01326`, `mods/game/packages`, `TailSlice::Kind::PromptBlob`, and UTF-8 `to_wide(dir_s, dir_w)`).
  - `test_patch_nvn_shaders_handles_real_nxrt_source_when_present` (verifies `ModShaderStore`, `[nvn] mod_shader_cache`, and explicit anchor guard).
- `ModSecurityAndFormatsTests`:
  - `test_reject_path_traversal_absolute_ads_reserved_exefs_and_duplicates` (`../`, `romfs/../../`, `/abs`, `C:\`, `:ads`, `CON`/`NUL`, trailing `.`, `exefs/main`, `main.npdm`, `subsdk1`, `.ips`, `.pchtxt`, case-insensitive duplicates).
  - `test_reject_oversized_or_bomb_archives` (`MAX_SINGLE_FILE_BYTES`, `MAX_MOD_ENTRIES`).
  - `test_layout_normalization_variants` (`<wrap>/romfs/`, `contents/040074F013262001/romfs/`, `atmosphere/contents/010074f013262000/romfs/`, direct top-level `chr/`, nested packs, and non-XC3 title ID rejection).
  - `test_zip_symlink_member_rejected` (rejects POSIX `0o120000` ZIP symlink entries).
  - `test_wismt_nvn1_inspection_and_shader_extraction` (synthetic `DRSM rev=0x0f` container, `HCPS` extraction, `NVN1` `cid=1`, `LBIM` footer inspection).
- `ModManagerWorkflowTests`:
  - `test_import_priority_conflicts_toggle_reorder_repair_remove_and_unicode` (Unicode install & mod paths `Instalação Espaço` / `Mod Águia 日本語.zip`, arbitrary file size growth, conflict winner `#1`, duplicate rejection, `nxrt.ini` sync, reorder, disable/enable, SHA-256 tamper repair, redacted diagnostics, removal).
  - `test_controller_artwork_importer_rejects_game_mods_cleanly` (fixes Issue #4 `not enough values to unpack` and guides user to **Game Mods**).
  - `test_mod_importer_rejects_controller_artwork_cleanly` (guides controller artwork to **Controller Prompts**).
  - `test_synthetic_shader_translation_cache_reuse_and_pruning` (fingerprint cache hit on repair, pruning on disable, instant restore on enable, immutable base `results.tsv`).
- `RealReferenceArchivesTests`:
  - `test_real_nia_and_mio_inspection_import_conversion_and_dlcs` (exercises real `nia_blade_cosplay.zip` -> `bf3` and `mio_nia_blade_outfit_uncensored.zip` -> `dlc03`, plus real `spirv_harness.exe` + `spirv-val.exe` translation yielding `189` active deduplicated SPIR-V modules with `0` failures).
- `LocalizationTests`:
  - `test_all_five_locale_catalogs_have_identical_nonempty_keys` (`en-US`, `pt-BR`, `es-ES`, `ja-JP`, `zh-CN` — `485` identical non-empty keys each).

---

## 2. Native Runtime & WPF Launcher Verification

- **Native C++ Build & Link:** `build_native.ps1` compiled `fs_romfs_r6.cpp` and `nvn_shaders_mod.cpp` cleanly via `clang-cl /std:c++20` and linked `M:\Project Ouroboros\Builds\mod-support-candidate\link\native\xc3.exe` (`181,147,648` bytes, `RC=0`).
- **Native Runtime Harness (`native_test.exe`):** Compiled and executed standalone native x64 C++ tests covering all 5 XC3 ARH/ARD pairs (`/bf3`, `/dlc03/bf3_dlc03`, etc.), arbitrary replacement sizes, `controller_prompts` + game mod co-existence, priority ordering, disabled mod isolation, and real `ShaderCache::find()` loading a `3717`-word Switch 1 `NVN1` SPIR-V module (`RC=0`).
- **WPF Launcher Build (`dotnet build`):**
  - Command: `dotnet build "M:\Project Ouroboros\Development\launcher\Ouroboros.csproj" -c Release --no-restore`
  - Result: `0 Aviso(s)` (warnings), `0 Erro(s)` (errors).
- **WPF Visual UI Verification (`--qa-capture`):** Rendered `09_MODS.png` (`171,381` B) and `11_DIAGNOSTICS.png`; visual inspection verified `Translated Shaders: 189`, `#1 mio_nia_blade_outfit_uncensored (Archives: dlc03, Switch 1 SPIR-V: 47/47)`, and `#2 nia_blade_cosplay (Archives: bf3, Switch 1 SPIR-V: 158/158)` with zero clipping or missing labels.
- **Isolated Candidate CLI Health:**
  - `backend.py verify`: `{"health": "ready", "failures": [], "repaired": []}` (`RC=0`)
  - `backend.py mod-repair`: `{"checked": 2, "repaired": 0, "faults": [], "shader_cache": {"active_shaders": 189, "enabled": true}}` (`RC=0`)
