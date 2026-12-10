# Phase 4 — Validation, Regression Results & Security Checks

**Verified Branch:** `feature/general-romfs-mod-support` (checkpoint commit `0da904df1cd91bbae3d13293f2053b8ea3ddc941` + save compatibility changes)  
**Test Module:** [tests/test_universal_save_support.py](file:///M:/Project%20Ouroboros/Development/tests/test_universal_save_support.py)

---

## 1. Automated Python Regression Suite

Executed after all final Python, C#, C++, and localization edits via `M:\Project Ouroboros\Toolchain\Portable\python\python.exe -B -m unittest discover -s tests -v`:

- **Total Discovered & Executed:** `130` tests in `99.009s` (`RC=0`)
- **Passed:** `124`
- **Failed / Errored:** `0`
- **Skipped:** `6` (explicitly listed below; skipped cases are NOT counted as passed)

### Exact Skipped Cases (6)
1. `test_cpp20_compile_and_link_in_unicode_path_with_contaminated_parent` (`test_community_installation.RealPortableCompilerRegression`) — `Portable Windows toolchain fixture not configured`
2. `test_real_clang_surfaces_sdk_stl_and_linker_failures` (`test_community_installation.RealPortableCompilerRegression`) — `Portable Windows toolchain fixture not configured`
3. `test_real_archive_inventory` (`test_controller_prompts.ControllerPromptTests`) — `Private mod archives unavailable`
4. `test_end_to_end_synthetic_portable_pipeline_isolated_path` (`test_object_cache_and_pipeline.PortablePipelineSyntheticIntegrationTest`) — `Portable toolchain or test Windows SDK/MSVC cache not staged locally`
5. `test_published_launcher_and_native_exe_have_embedded_icons` (`test_premium_launcher.PremiumLauncherTests`) — `Published executables not staged locally`
6. `test_published_launcher_starts_in_english_and_switches_locale` (`test_premium_launcher.PremiumLauncherTests`) — `Published Windows launcher not present`

### Save Compatibility & Regression Coverage (`9/9` Passed, `0` Skipped)
- `test_validates_game_system_and_thumbnail_headers`: validates v4 (`0x192000`), v9 (`0x1C7000`), v11 (`0x1C8000`) game saves, `bf3system00.sav` (`0x8A0`), and `172,800`-byte `.tmb` thumbnails.
- `test_rejects_corrupted_empty_truncated_and_executable_saves`: blocks 0-byte, PE/ELF disguised headers, truncated payloads, invalid magic (`0xDEADBEEF`), and invalid `.tmb` sizes.
- `test_rejects_untrusted_archive_traversal_symlinks_ads_and_executables`: blocks traversal, UNC/drive paths, `:ads`, DOS reserved names, POSIX ZIP symlinks (`0o120000`), embedded `.exe` payloads, and malformed archives.
- `test_flat_nested_empty_account_and_foreign_account_mapping`: validates flat dirs + `bf3game00a.sav` autosave, nested emulator trees (`nand/user/save/.../<uid>/`), foreign-to-active UID mapping, and empty `account/` directories with root saves across Unicode paths (`Instalação Espaço 日本語`).
- `test_multiple_save_roots_and_custom_ini_account`: verifies multiple-root discovery, explicit `root_id` selection, and `nxrt.ini` `[account] uid` resolution.
- `test_rollback_on_mid_import_failure_and_interrupted_cancel`: injects a mid-commit disk error confirming atomic rollback preserves original slots cleanly, plus `backend.check_cancel()` interruption.
- `test_privacy_redaction_strips_paths_homes_and_account_uids`: confirms `redact()` and `redacted_save_diagnostics()` mask usernames, drive paths, and 32-hex UIDs.
- `test_real_v130_zip_inspect_and_import`: tests real `100% XBC3 Save (V1.3.0 03-10-23).zip` -> `5` slots (`v9`) + `5` `.tmb` + `bf3system00.sav` + `.meta`.
- `test_real_save_rar_inspect_and_import`: tests real `save.rar` (`tar.exe` extraction) -> `root-with-empty-account`, `3` slots (`v4`) + `3` `.tmb` + `bf3system00.sav` mapped cleanly to active runtime UID.
- **Preserved Existing Suites:** [test_universal_mod_support.py](file:///M:/Project%20Ouroboros/Development/tests/test_universal_mod_support.py) (`13/13` including 5-locale `505`-key parity) and [test_launcher_r7.py](file:///M:/Project%20Ouroboros/Development/tests/test_launcher_r7.py) (`10/10`) all pass.

---

## 2. Build, Diagnostics & Footprint Verification

- **WPF Launcher:** `dotnet build Ouroboros.csproj -c Release` (`0` warnings, `0` errors) and `dotnet publish -r win-x64 --self-contained false` (`RC=0`); `--qa-capture` verified [10_SAVES.png](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/launcher/xc3-launcher.exe) visually with all active slots and badges rendered cleanly.
- **Native Incremental Rebuild:** Ninja compiled `boot.cpp` + linked `xc3.exe` (`181,160,448` B, SHA-256 `e3ac0a4115be849370d1f663785b1c31792d2b966688592b24842dc082db6acb`, `RC=0`).
- **Redacted Diagnostics Export (`backend.py diagnostics`):** Returned `RC=0` with `CONTAINS_USER_HOME = False`, `CONTAINS_RAW_UID = False`, and full `[Save Diagnostics]` inventory.
- **Isolated Candidate Budget:** `531` files, `305,092,663` bytes (`290.96 MiB` total — `< 1 GiB`).
- **Remaining Unverified Gate:** Live in-game execution of `xc3.exe` to confirm Continue/Load Game screen, in-engine v9→v11 migration, save-and-reload roundtrip, and custom Mio/Nia mod rendering remains pending owner gameplay testing.
