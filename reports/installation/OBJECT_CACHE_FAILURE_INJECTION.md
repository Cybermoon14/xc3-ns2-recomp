# Project Ouroboros — Object Cache & Failure-Injection Report

## 1. Synthetic 7-Object Reproduction Against Unpatched `7f5f4b4`

Before patching `scripts/build_lifted_r3.py`, an independent synthetic 153-shard reproduction (`main-lift`: 64, `sdk-lift`: 16, `subsdk0-lift`: 16, `subsdk1-lift`: 16, `subsdk2-lift`: 16, `subsdk3-lift`: 23, `rtld-lift`: 2) invoked a mocked compiler that deliberately wrote `CORRUPT_PARTIAL_OBJ` and exited `1` on 7 shards:

- **Run 1 (`build_lifted_r3.py` @ `7f5f4b4`):** `153` compiler invocations, exit code `1`, `7` nonempty corrupt `.cpp.obj` files left on disk.
- **Run 2 (`build_lifted_r3.py` @ `7f5f4b4`):** `0` compiler invocations, exit code `0`, `build_manifest.json` created, all `7` corrupt `.cpp.obj` files retained silently (`REPRO Run2: rc=0 calls=0 manifest=True corrupt_left=7`).

---

## 2. Corrected Transactional Cache & Failure-Injection Matrix

All failure-injection and reliability checks are codified in [tests/test_object_cache_and_pipeline.py](../../tests/test_object_cache_and_pipeline.py) and [tests/test_locale_and_portable.py](../../tests/test_locale_and_portable.py) (see `test_16`–`test_18`).

| Scenario | Verified Behavior After Fix | Test Case |
| --- | --- | --- |
| Nonzero exit + partial nonempty object (7/153) | Compiles to `.obj.tmp`; 0 corrupt `.cpp.obj` published; logs + `build_failures.json` written; retry without fixing retries only 7 & fails `!= 0`; retry after fixing rebuilds only 7 & produces `153/153` verified receipts | `test_01_seven_object_partial_failure_repro_and_recovery` |
| Nonzero exit without output | Fails cleanly with per-shard `.log` containing full untruncated stdout/stderr, command, cwd, compiler version, exit code, RAM, and free disk space | `test_02_nonzero_without_output_and_untruncated_diagnostics` |
| Crash signal (`-1073741819`), invalid COFF, 0-byte `rc=0` | Rejected before publishing; `.obj.tmp` cleaned up; `build_manifest.json` not written | `test_03_crash_bad_coff_and_zero_byte_outputs_rejected` |
| Post-build truncation, payload corruption, missing receipt | `validate_coff_x64` / `verify_cached_object` detects & cleans invalid files and recompiles only the 3 affected shards | `test_04_truncation_corruption_and_unreceipted_object_invalidated` |
| Source, module header (`funcs.h`), shared header, flags, compiler version change | Granular invalidation: 1 shard (`.cpp`), 16 shards (`sdk-lift/funcs.h`), 153 shards (shared `recomp_include`, flags, or compiler version) | `test_05_compiler_version_flags_source_and_header_invalidation` |
| Launcher update changing `profile.json` (`generator_sha256`) | `build_inputs.py` & `lift_profile.py` preserve compatible lifted source & verified objects (`0` unnecessary recompiles) and migrate `profile.json` atomically | `test_06_profile_migration_and_checkpoint_resume_without_crash` |
| Unicode/spaced paths, low RAM (`1.1 GiB`), low disk (`1 MiB`) | Works cleanly under Unicode+spaced directory names; dynamically throttles to 1 compiler job under low available RAM; aborts cleanly on insufficient disk | `test_07_unicode_and_spaced_paths_plus_insufficient_storage_and_low_mem` |
| Concurrent install lock & invalid cached dependency rejection | `clean_install.lock_directory` blocks concurrent writes; `Detect-HostTools` rejects fake/incomplete cached `nso-reader` & `winsdk` with explicit reasons | `test_08_concurrent_install_lock_and_isolated_toolchain_validation` |
| Broken/corrupt executables under isolated `PATH` | `verify_toolchain` isolates host `PATH` and rejects failing binaries with `Toolchain validation:` error | `test_09_verify_toolchain_rejects_broken_or_missing_tools` |
| HTTP 404 download, Python `-I -B` preflight, CMake relocation, RAM job scaling | Handled explicitly across `provision_dependencies.ps1`, `nxrecomp_bootstrap.py`, `build_native.ps1`, `clean_install.py` | `test_11`, `test_14`–`test_18` (`test_locale_and_portable.py`) |
