# Third-Party Notices

Project Ouroboros incorporates, interfaces with, or references the following third-party projects and dependencies. All upstream copyright notices and original license terms are preserved.

## Primary Upstream Projects & Recompilation Foundations

- **XC2 NS2 Recomp** by `weile10000` — **GPL-3.0**. Direct upstream runtime (`NXRT`) and static-lifter (`nxrecomp`) source dependency, as well as the primary Windows preparation pipeline reference. Pinned lifter checkout: `80620fe41f735471f03b67b99972a6233fe43557`; pinned `NXRT` runtime checkout: `8f73e6044b2832d6418ec7a3a1552434c9d80c08`. [Repository](https://github.com/weile10000/xc2-ns2-recomp)
- **fefw-recomp (`NXRT` / `nxrecomp`)** by `Goldoire` and contributors — Upstream static-lifting and runtime architecture embedded inside the pinned `XC2 NS2 Recomp` source tree. Retain all nested notices from the exact pinned checkout. [Repository](https://github.com/Goldoire/fefw-recomp)
- **XC3 PC Port for Linux** by `leitoga` — **GPL-3.0**. Game-specific XC3 input layout, shader investigation, and NSO reader reference (pinned at `e25c12c1c7f0fbf98f9b8224419447e228e2e3a0` / NSO reader witness `3a3253024d68035a188cae7f6b7edd92df08d1c0`). [Repository](https://github.com/leitoga/XC3-PC-PORT)
- **XCDE NS2 Recomp** by `Duck912` — Windows architecture and launcher design reference (`63afb42235dfdf97eaa6dea01046b469712804d8`). [Repository](https://github.com/Duck912/xcde-ns2-recomp)
- **XC3 Recomp** by `jmars125` — Referenced for compatible NSO reader behavior during local RELR generation (`3a3253024d68035a188cae7f6b7edd92df08d1c0`). Not bundled directly in this repository. [Repository](https://github.com/jmars125/xc3-recomp)

## Graphics, Input, Compression & Shader Tooling (Acquired Locally via Build Scripts)

The build scripts (`tools/prepare_m6_deps.ps1` and `launcher/build_translator.ps1`) download and hash-verify official upstream source archives rather than vendoring them directly in Git:

- **SDL3 (`3.4.18`)** — **zlib License**. Cross-platform windowing and gamepad input. [Repository](https://github.com/libsdl-org/SDL)
- **Vulkan-Headers (`vulkan-sdk-1.4.363.0`)** — **Apache-2.0 / MIT**. Official Khronos Vulkan API headers. [Repository](https://github.com/KhronosGroup/Vulkan-Headers)
- **volk (`vulkan-sdk-1.4.363.0`)** — **MIT**. Vulkan meta-loader. [Repository](https://github.com/zeux/volk)
- **VulkanMemoryAllocator (`v3.4.0`)** — **MIT**. GPU memory allocator by AMD GPUOpen. [Repository](https://github.com/GPUOpen-LibrariesAndSDKs/VulkanMemoryAllocator)
- **Dear ImGui (`v1.92.9b`)** — **MIT**. In-game `F1` settings menu and `F10` telemetry overlay UI. [Repository](https://github.com/ocornut/imgui)
- **Zstandard (`1.5.7`)** — **BSD-3-Clause / GPL-2.0**. Decompression of `xbc1 v3` archives and shader packs. [Repository](https://github.com/facebook/zstd)
- **bc7enc_rdo** (via pinned `NXRT` tools) — **Apache-2.0 / Public Domain**. Used locally for BC7 texture encoding in the optional controller-artwork bridge (`tools/r6_bc7_bridge.cpp`).
- **Ryubing Shader Translator** (`a82350bb774f70fcbd41c9987bf67a3775409963`) — **MIT**. Downloaded and patched locally by `launcher/build_translator.ps1` (`tools/patch_r4_sured.py`) to build the offline Maxwell/Ampere-to-SPIR-V translator harness.
- **Khronos SPIRV-Tools (`spirv-val`)** — **Apache-2.0**. External Vulkan 1.3 SPIR-V validator required locally during shader preparation. [Repository](https://github.com/KhronosGroup/SPIRV-Tools)

## Media Libraries (Supplied Locally by User / Build Environment)

- **FFmpeg** (`avcodec`, `avutil`, `swresample`) — **LGPL-2.1+ / GPL-3.0+** depending on the user's selected build configuration. Not redistributed in this source repository. [Project](https://ffmpeg.org/)
- **libvpx** — **BSD-3-Clause**. VP8/VP9 decoding support. [Repository](https://chromium.googlesource.com/webm/libvpx)
- **dav1d** — **BSD-2-Clause**. AV1 decoding support. [Repository](https://code.videolan.org/videolan/dav1d)
- **libvorbis & libogg** (Xiph.Org Foundation) — **BSD-3-Clause**. Audio decoding support. [Project](https://xiph.org/)

## Launcher Runtime & Fonts

- **.NET 10 / WPF** by Microsoft and contributors — **MIT**. Required to build and run the Windows graphical launcher. See [licenses/dotnet-LICENSE.txt](licenses/dotnet-LICENSE.txt) and [licenses/dotnet-ThirdPartyNotices.txt](licenses/dotnet-ThirdPartyNotices.txt). [WPF Repository](https://github.com/dotnet/wpf)
- **Source Han Sans** (optional CJK font staged locally for native overlay rendering) — **SIL Open Font License 1.1 (OFL-1.1)**. Not bundled in this source repository.

## Optional Upscaler Runtimes (Not Redistributed)

- **NVIDIA Streamline / DLSS** — Proprietary NVIDIA SDK license. Users who enable DLSS must acquire the official runtime DLLs from authorized distributors and retain NVIDIA's original license notices.
- **AMD FidelityFX FSR 3** — **MIT** (FidelityFX SDK). Users who enable FSR 3 supply the official `amd_fidelityfx_upscaler_vk.dll` runtime locally with its applicable notices.

## Community Controller Button Prompt Artwork (Not Redistributed)

- **PlayStation 4 & PlayStation 5 Button Prompts** by **gaun217** — **CC BY-NC-ND 4.0**. [GameBanana](https://gamebanana.com/mods/645044)
- **Xbox Button Prompts** by **mega pilk** — **CC BY-NC-ND 4.0**. [GameBanana](https://gamebanana.com/mods/640770)

Because these archives are licensed under **CC BY-NC-ND 4.0** (NoDerivatives), **neither the original archives nor converted overlays are included in this repository or in any release package**. Users who wish to use them must download the original unmodified archives directly from their authors and import them locally via the launcher's **Mods** tab.

## Portable Toolchain Components Bundled in Windows Release Packages

The downloadable Windows preview ZIP (for example, `xc3-ns2-recomp-v0.1.2-preview-windows-x64.zip`) bundles legally redistributable open-source build tools under `toolchain\` (not committed to Git) so end users do not need to install developer environments manually. Full component versions, official URLs, SHA-256 hashes, and licenses are recorded in `DEPENDENCIES.json` inside the release package:

- **Python 3.11.9 Embeddable** — **PSF-2.0**. [python.org](https://www.python.org/)
- **Pillow 12.1.1** (`MIT-CMU`), **zstandard 0.23.0** (`BSD-3-Clause`), **capstone 5.0.9** (`BSD-3-Clause`), **lz4 4.4.4** (`BSD-3-Clause`).
- **LLVM 19.1.7 (`clang-cl`, `lld-link`, `llvm-lib`, `llvm-ar`, `llvm-rc`, `llvm-mt`, `llvm-cvtres`)** — **Apache-2.0 WITH LLVM-exception**. [llvm.org](https://llvm.org/)
- **CMake 3.31.6** — **BSD-3-Clause**. [cmake.org](https://cmake.org/)
- **Ninja 1.12.1** — **Apache-2.0**. [ninja-build.org](https://ninja-build.org/)
- **NASM 2.16.03** — **BSD-2-Clause**. [nasm.us](https://www.nasm.us/)
- **Khronos glslang 16.7.0 (`glslangValidator`)** — **BSD-3-Clause / Apache-2.0**. [KhronosGroup/glslang](https://github.com/KhronosGroup/glslang)
- **MinGW-w64 / GCC Runtime Libraries (`libstdc++-6.dll`, `libgcc_s_seh-1.dll`, `libwinpthread-1.dll`)** — **GPL-3.0 WITH GCC-exception-3.1** / **MIT** (required by MSYS2 UCRT64 `spirv-val.exe` and media codecs).
- **Precompiled Generic SURED Shader Translator (`spirv_harness.exe`)** — Built solely from pinned open-source upstream components (Ryubing `MIT` + `xc2-ns2-recomp` `GPL-3.0/MIT` + `tools/patch_r4_sured.py`) with zero game-derived inputs.

Proprietary Microsoft components (**Windows SDK C++** and **Visual C++ CRT headers/libraries**) are **not** bundled in the release ZIP and are acquired only directly from official Microsoft servers (`api.nuget.org` / `download.visualstudio.microsoft.com`) after explicit user consent.

## Project Branding Artwork

- `assets/branding/ouroboros-logo.png` and the derived `assets/branding/ouroboros.ico` are AI-generated fan artwork created for Project Ouroboros. They are not official Nintendo or MONOLITH SOFT promotional assets.
