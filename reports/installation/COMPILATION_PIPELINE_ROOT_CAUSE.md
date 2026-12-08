# Project Ouroboros — Compilation Pipeline Reliability Audit: Root Cause Report

## 1. Audited Release Package & Environment Identity

- **Audited Package:** `C:\Users\User\Downloads\xc3-ns2-recomp-v0.1.0-preview-windows-x64 (3).zip`
- **Package Size / Digest:** `318,813,229` bytes, SHA-256 `85c180153244a3fb566a5975941d61cad4754e3cbe32f61286490d0d33c82b4f`
- **Audited Public Commit (`BUILD_INFO.json`):** `7f5f4b4207495fd09db73352e630fbc63ee4717d` (`https://github.com/Cybermoon14/xc3-ns2-recomp`)
- **Host Target Context:** Windows x64 (`pt-BR` display locale), Intel i5-10400 (6C/12T), `15.9 GiB` physical RAM, NVIDIA GeForce RTX 3060, VS 2022 BuildTools MSVC `14.44.35207` (without host `rc.exe` / Windows SDK Kits binaries), user destination `M:\Nova pasta`.

---

## 2. Latest Actual User Installation Errors Observed in `M:\Nova pasta\logs\install-diagnostics.log`

1. **`2026-12-08 16:45:41` — UI Activity Log truncation freeze (`MainWindow.xaml.cs:798` / `InstallationFlow.cs:518`):**
   - `if (log.Length < 60000) log.AppendLine(line);` stopped updating the visible Activity Log after 60,000 characters around Ninja `[146/570]`, making active compilation and Stage 5 shader batch execution appear hung to the user (`[Batch 50]` was running normally in the background until canceled at `17:26:56`).
2. **`2026-12-08 17:27:54` — CMake cache directory mismatch on launcher switch (`launcher/build_native.ps1:86`):**
   - Re-running from an alternate/older launcher directory (`M:\xc3 recomp`) against existing `M:\Nova pasta\link\native` failed with:
     `CMake Error: The source "M:/xc3 recomp/runtime/windows_native/CMakeLists.txt" does not match the source "M:/Ouroboros-Public-Preview-Test/runtime/windows_native/CMakeLists.txt" used to generate cache.`
3. **`2026-12-08 17:40:48` — Legacy package HTTP 404 regression (`M:\xc3 recomp\launcher\provision_dependencies.ps1`):**
   - Launching an older preview folder (`B08DB68C665E...`) after `M:\Nova pasta\_toolchain` was cleared hit the legacy `.nupkg.sha512` 404 probe (`curl: (22) The requested URL returned error: 404` / `You cannot call a method on a null-valued expression`).

---

## 3. Confirmed Pipeline & Compilation-Cache Root Causes (`7f5f4b4`)

### Root Cause 1 — Invalid Object Reuse Without Verification (`scripts/build_lifted_r3.py:105-107, 147`)
- **Affected code:**
  - Line `106-107`: `if not obj.is_file() or obj.stat().st_size == 0:` accepted any existing nonempty `.cpp.obj` without checking exit status, COFF structure, SHA-256 output digest, source hash, header hashes, compiler binary/version, compiler flags, SDK/CRT identity, or lifter revision.
  - Line `147`: passed the final `/Fo{obj}` path directly to `clang-cl`, allowing crashes, interruptions, or partial compiler failures to leave corrupt/incomplete nonempty `.cpp.obj` files under final filenames.
- **Impact:** Re-running after partial failures skipped broken objects (`calls=0`), returned exit code `0`, and published `build_manifest.json` over corrupt objects.

### Root Cause 2 — Incoherent Profile/Checkpoint Invalidation (`launcher/build_inputs.py:25-26`, `tools/lift_profile.py:58-61`, `launcher/clean_install.py:360-394`)
- `launcher/build_inputs.py:25-26` raised `ValueError("Build output was initialized with different tool or source identities.")` whenever `profile.json` differed (including any launcher update touching `generator_sha256`), breaking resume of valid `cpu/` directories.
- `tools/lift_profile.py:58-61` crashed on missing/changed manifests instead of atomically regenerating only incompatible modules, and did not bind ExeFS module SHA-256 + `nxrecomp_commit` inside `generated-files.json`.
- `launcher/clean_install.py:360-370` checked `object_outputs=True` by existence of 153 `.cpp.obj` files rather than COFF + receipt + `build_manifest.json` verification.

### Root Cause 3 — Truncated Compiler Diagnostics (`scripts/build_lifted_r3.py:161-162`)
- Compiler failure messages were truncated (`msg[:400]` and `msg[:240]`), discarding multi-line clang errors, exact command lines, working directory, compiler version, RAM, and free disk space, with no per-shard log files on disk.

### Root Cause 4 — Provisioning Detection & Tool Execution Bugs (`launcher/provision_dependencies.ps1`, `launcher/clean_install.py:135, 287-305`)
- **Presence-only cache trust:** `Detect-HostTools` previously trusted `$Root\nso-reader\recomp` solely by directory existence (`-PathType Container`), `$Root\nxrt` by `CMakeLists.txt` presence, `$Root\lifter` by `__main__.py` presence, and `$Root\translator` without execution probes—preferring stale/unverified `$DepsRoot` folders over verified bundled `toolchain\` tools.
- **Host PATH leakage & missing LLVM link/lib checks:** `clean_install.py:135` appended raw host `env.get("PATH", "")`, and `verify_toolchain` did not probe `lld-link.exe`, `llvm-lib.exe`, `rc.exe`, `mt.exe`, or `link.exe` functionality.
- **Live PowerShell 5.1 findings during audit:**
  1. Redirecting stderr (`2>&1`) with `$ErrorActionPreference = "Stop"` causes PowerShell 5.1 to raise terminating `NativeCommandError` on native CLI help banners.
  2. Hex literals `>= 0x80000000` in PowerShell are signed negative `Int32` (`0xC0000000 == -1073741824`), which caused `$rc -ge 0xC0000000` to evaluate true for `rc = 0` until corrected to `[int64]$rc -ge 0x80000000L`.
  3. MSVC `link.exe /?` returns exit code `1100` (`LNK1100`), while `llvm-lib.exe /?` returns `-1`; probing must validate banner tokens and reject OS crash/DLL-missing NTSTATUS codes rather than assuming exit `0`.

### Root Cause 5 — Memory & Stage Throughput Gaps (`launcher/clean_install.py`, `tools/translate_r4_incremental.py`, `scripts/build_lifted_r3.py`)
- `clean_install.py` previously checked only total RAM once and did not inspect live available RAM during concurrent heavy CPU shard builds.
- `translate_r4_incremental.py` hardcoded `--jobs 2` for `spirv_harness` and ran 256 sequential `spirv-val.exe` subprocesses per batch (`~17.21s/batch`), while `build_native.ps1` hardcoded `--parallel 2` for lightweight generic `nxrt`/`SDL3`/`dav1d` builds.

---

## 4. Architectural Remediations Implemented

1. **Transactional x86-64 COFF Builder (`scripts/build_lifted_r3.py`):**
   - Compiles every shard to a unique `.obj.tmp` file; validates `rc == 0`, nonzero size, and structural x86-64 COFF / `/bigobj` headers (`validate_coff_x64`); atomically `os.replace`s the `.cpp.obj` and writes `<shard>.cpp.obj.receipt.json` containing all 12 provenance fields (`source_sha256`, `header_hashes`, `compiler_sha256`, `compiler_version`, `compiler_args`, `target_arch`, `opt_flags`, `sdk_crt_identity`, `lifter_revision`, `generated_source_identity`, `output_sha256`, `exit_code`).
   - Preserves valid prior objects until atomic replacement succeeds, quarantines/removes invalid unreceipted/corrupt objects, checks free storage (`>= 64 MiB`), throttles live concurrency to 1 job when `avail_ram_gib < 2.0`, and writes untruncated per-shard logs under `<out>/logs/` plus `<out>/build_failures.json`.
2. **Coherent Resume & Launcher Update Migration (`tools/lift_profile.py`, `launcher/build_inputs.py`, `launcher/clean_install.py`, `launcher/build_native.ps1`):**
   - `lift_profile.generate` binds `module_sha256` and `nxrecomp_commit` in `generated-files.json` and atomically regenerates only stale/corrupt modules.
   - `build_inputs.build` migrates `profile.json` across launcher updates without rejecting valid `cpu/` outputs or valid `.cpp.obj` receipts.
   - `build_native.ps1` clears only mismatched `CMakeCache.txt`/`CMakeFiles` on launcher relocation via `Clear-StaleCMakeCacheIfRelocated`.
   - `clean_install.py` verifies COFF + receipts for Stage 3 checkpoints and checks all required artifacts before writing `.ouroboros-installed.json`.
3. **Unified Toolchain Validation & PATH Isolation (`launcher/provision_dependencies.ps1`, `launcher/configure_toolchain.ps1`, `launcher/clean_install.py`):**
   - Prefers verified bundled components over unverified `$DepsRoot` caches, validates pinned manifests and tool execution (`clang-cl`, `lld-link`, `llvm-lib`, `rc.exe`, `mt.exe`, `link.exe`, `cmake`, `ninja`, `nasm`, `spirv-val`, `glslangValidator`, `spirv_harness`, `python` + `nxrecomp`), reports per-component rejection reasons, and isolates `PATH` in `native_environment` to resolved tool directories plus Windows system directories.
4. **Rolling UI Log & Safe Stage 4/5 Parallelism (`launcher/InstallationFlow.cs`, `launcher/MainWindow.xaml.cs`, `tools/translate_r4_incremental.py`):**
   - Replaced 60 KB UI log cutoff with rolling tail retention (`AppendUiLogLine`), added `Batch X/Y:` progress reporting, and parallelized batch `spirv-val` + `--jobs` scaling (`2.56x` speedup on 256-shader batch benchmark with `0/256` SHA-256 differences).
