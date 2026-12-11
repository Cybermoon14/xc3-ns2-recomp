# Build from Source

Project Ouroboros does not distribute proprietary game binaries, lifted game code, translated shaders, or restricted SDKs. Everything game-specific is built locally on your machine from your verified game input and official external tools.

## 1. Building the Windows Launcher (.NET 10)

Requirements: Windows 10/11 (`x64`) and the **.NET 10 SDK**.

```powershell
# Standard release build
dotnet build launcher/Ouroboros.csproj -c Release --nologo

# Self-contained Windows x64 publish
dotnet publish launcher/Ouroboros.csproj -c Release -r win-x64 --self-contained true -o release-launcher
```

`launcher/Ouroboros.csproj` automatically embeds `assets/branding/ouroboros-logo.png` and the 8-resolution `assets/branding/ouroboros.ico` icon into `xc3-launcher.exe`.

## 2. Host Build Prerequisites (Native Game Runtime)

Install the following official tools on Windows `x64`:

- **Python 3.11+** with packages from `launcher/requirements.txt`:
  ```powershell
  python -m pip install -r launcher/requirements.txt
  ```
- **Git**, **CMake**, **Ninja**, **PowerShell 7 (`pwsh`)**, **NASM**, and Windows `tar`.
- **Visual Studio Build Tools (C++ x64)**, **Windows 10/11 SDK**, and **LLVM `clang-cl`** (LLVM 19 family tested).
- **Khronos SPIRV-Tools (`spirv-val.exe`)** supporting Vulkan 1.3 validation (e.g., from the official Vulkan SDK).

## 3. Automated Dependency Detection & Provisioning

Check which host build prerequisites are already installed:

```powershell
pwsh -File launcher/provision_dependencies.ps1 -CheckOnly
```

Automatically install Python requirements, download/verify the 6 pinned graphics/compression source archives (`SDL3`, `Dear ImGui`, `VulkanMemoryAllocator`, `Vulkan-Headers`, `volk`, `Zstandard`), check out the exact pinned upstream revisions (`NXRT`, `nxrecomp` lifter, NSO reader), and build the SURED-capable shader translator (`spirv_harness.exe`):

```powershell
pwsh -File launcher/provision_dependencies.ps1 -DepsRoot <deps-dir>
```

If you already have a local FFmpeg/libvpx/libvorbis/libogg media development kit, pass `-Media <media-kit-dir> -OutputDescriptor toolchain.local.json` to generate the verified descriptor in the same step.

### Manual Upstream Pins (Reference)

1. **NXRT runtime (`weile10000/xc2-ns2-recomp`):** checkout commit `8f73e6044b2832d6418ec7a3a1552434c9d80c08` with its nested `third_party/fefw-recomp` submodule populated.
2. **Static lifter (`weile10000/xc2-ns2-recomp`):** checkout commit `80620fe41f735471f03b67b99972a6233fe43557` with `nxrecomp` built.
3. **NSO reader (`jmars125/xc3-recomp`):** verified `recomp` source at `3a3253024d68035a188cae7f6b7edd92df08d1c0`.
4. **Graphics & compression source archives:** run the hash-verified downloader:
   ```powershell
   pwsh -File tools/prepare_m6_deps.ps1 -Output <graphics-deps-dir>
   ```
   This downloads and SHA-256 verifies `SDL3`, `Dear ImGui`, `VulkanMemoryAllocator`, `Vulkan-Headers`, `volk`, and `Zstandard`.
5. **Media development kit:** supply a local FFmpeg development bundle (`avcodec`, `avutil`, `swresample`) plus `libvpx`, `libvorbis`, and `libogg` headers/import libraries (retaining their original license notices).
6. **Shader translator harness:** build locally with the SURED patch applied:
   ```powershell
   pwsh -File launcher/build_translator.ps1 -NxrtCheckout <nxrt-checkout> -Output <translator-dir>
   ```
   Pass `-RyubingCheckout <dir>` or `-RyubingArchive <archive>` for offline provisioning; otherwise the script downloads and SHA-256 verifies the pinned Ryubing archive (`a82350bb774f70fcbd41c9987bf67a3775409963`).
7. **Optional upscalers:** if enabling NVIDIA DLSS or AMD FSR 3, obtain the official runtime DLLs from their authorized distributors and retain their original licenses.

## 4. Generating Your Local Toolchain Descriptor

Generate a local `toolchain.json` pointing to your installed tools and checked-out dependencies:

```powershell
pwsh -File launcher/configure_toolchain.ps1 `
  -Lifter <lifter-dir> `
  -Nxrt <nxrt-checkout> `
  -Media <media-kit-dir> `
  -Graphics <graphics-deps-dir> `
  -NsoReader <nso-reader-dir> `
  -Translator <translator-dir>\spirv_harness.exe `
  -Validator <path-to>\spirv-val.exe `
  -Output toolchain.local.json
```

For nonstandard MSVC or Windows SDK layouts, copy `launcher/toolchain.example.json` and fill in explicit paths and SHA-256 hashes. Keep `toolchain.local.json` private (it is excluded by `.gitignore`).

## 5. Running Local Game Preparation

Use the launcher's **Installation -> Build from Source** flow, or run the worker directly from the CLI:

```powershell
python -B launcher/backend.py build-install <authorized-nup-or-dump> <install-dir> toolchain.local.json
```

What the pipeline performs:
- Authenticates Program ID `040074F013262001` (`3.0.0`) and all seven NSOs (`main`, `sdk`, `subsdk0`–`subsdk3`, `rtld`).
- Auto-detects host CPU ISA (`x86-64-v3` when AVX2/FMA/BMI2/F16C/LZCNT/MOVBE are present, otherwise safe `x86-64` fallback).
- Lifts and compiles all 153 CPU shards (selective `/O2` on the 25 ETW-hot shards + `/O1` on the 128 cold shards) plus the 16 SDK libjpeg-turbo NEON extra entries.
- Compiles `NXRT` and links `xc3.exe` with P1/P2/P3 performance optimizations (`OUROBOROS_P1_PERFORMANCE=ON`, `OUROBOROS_P3_PERFORMANCE=ON`, `OUROBOROS_SCENE_RESOLUTION=ON`) and `resources/windows/xc3.rc` (embedding `assets/branding/ouroboros.ico`).
- Audits all `121,042` RELR relocations (`0` unhandled).
- Extracts, translates, and validates the offline Vulkan 1.3 shader corpus (`30,776` required program pairs) and builds `shaders.preload.pack`.

Re-running with the same installation directory and descriptor resumes from the last completed checkpoint. Pass `--stop-after-link` to stop after native linking without generating shaders. To upgrade an existing `v0.1.x` installation in place without re-extracting the NUP or regenerating shaders, run:

```powershell
python -B launcher/backend.py upgrade-runtime <install-dir> toolchain.local.json
```

## 6. Optional Local LLVM PGO Variant (Experimental)

Game-derived `.profdata` profiles are not redistributed. To train and apply a local LLVM 19 PGO profile (`/O2` + `-fprofile-instr-use` on the 25 hottest lifted shards) on top of a verified standard installation, see `launcher/build_profile_variant.py`, `scripts/build_lifted_r3.py`, and `scripts/train_r3_pgo.py`. Keep PGO builds separate from the standard installation until validated on your system.
