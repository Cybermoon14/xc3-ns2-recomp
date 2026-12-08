# Code Provenance

This document records the origin of first-party source code in `xc3-ns2-recomp`, how upstream code is referenced or integrated during local builds, and what is intentionally excluded from public distribution.

## First-Party Code in This Repository (GPL-3.0)

- **`launcher/`** — Native Windows WPF (.NET 10) graphical launcher (`App.xaml`, `MainWindow.xaml{,.cs}`, `Pages.cs`, `Icons.cs`, `Themes/{Colors,Typography,Controls}.xaml`, `RuntimeConfig.cs`, `Locale.cs`) and the Python local installation/preparation worker (`backend.py`, `clean_install.py`, `build_inputs.py`, `build_shaders.py`, `build_profile_variant.py`, `maintenance.py`, `build_native.ps1`, `build_translator.ps1`, `configure_toolchain.ps1`).
- **`runtime/first_boot/` & `runtime/windows_native/`** — XC3 3.0.0 Windows native entry point, relocation audit harness, `xc3_fast_hle` uncontended SDK mutex fast-paths, `controller_prompts` startup-scoped read-only ARH/ARD synthetic RomFS overlay, `xc3_play_ui` localized `F1` menu bridge, and CMake build integration (including `resources/windows/xc3.rc`).
- **`tools/` & `scripts/`** — NUP integrity verifier, archive/shader extractors, RELR generator, local runtime patch generators (`patch_r3_*`, `patch_r4_sured.py`, `patch_r5_stability.py`, `patch_r6_romfs.py`), controller WILAY prompt converter, BC7 bridge wrapper, branding icon generator, and selective lifted-shard build helpers.
- **`localization/`** — Shared UTF-8 JSON UI catalogs (`en-US`, `pt-BR`, `es-ES`, `ja-JP`, `zh-CN`) used by both the WPF launcher and the native `F1` menu.
- **`assets/branding/` & `resources/windows/`** — Project Ouroboros AI-generated fan artwork banner (`ouroboros-logo.png`), multi-resolution Windows icon (`ouroboros.ico`, `16..256 px`), and native Windows resource script (`xc3.rc`).
- **`tests/`** — Synthetic fixture tests and branding/localization/packaging regression tests requiring zero proprietary game data.

## External Upstream Dependencies (Not Vendored in This Repository)

Local native compilation combines this repository with explicitly pinned external upstream checkouts verified by commit hash or SHA-256:

| Component | Upstream Source | Pinned Revision / Identity | Integration Mechanism |
| :--- | :--- | :--- | :--- |
| `NXRT` runtime | `weile10000/xc2-ns2-recomp` (GPL-3.0) | `8f73e6044b2832d6418ec7a3a1552434c9d80c08` | Local checkout verified by `launcher/build_native.ps1` + runtime patch generators in `tools/patch_r*.py` |
| `nxrecomp` lifter | `weile10000/xc2-ns2-recomp` (GPL-3.0) | `80620fe41f735471f03b67b99972a6233fe43557` | Local checkout invoked by `launcher/build_inputs.py` |
| NSO reader | `leitoga/XC3-PC-PORT` / `jmars125/xc3-recomp` (GPL-3.0) | `3a3253024d68035a188cae7f6b7edd92df08d1c0` | Local source referenced during RELR generation |
| Graphics/compression sources | SDL3, ImGui, VMA, Vulkan-Headers, volk, zstd | 6 pinned URLs + SHA-256s in `tools/prepare_m6_deps.ps1` | Downloaded and hash-checked locally |
| Shader translator | Ryubing | `a82350bb774f70fcbd41c9987bf67a3775409963` | Downloaded, verified, and patched locally via `launcher/build_translator.ps1` |

## Strictly Excluded Content

This public repository is exported from an explicit positive allowlist with a fresh Git history. It intentionally excludes:

- Private development Git history, internal engineering handoff notes, and machine-specific logs.
- All proprietary game files (NUP, NSP, XCI, NCA, ExeFS, RomFS, NSO, NPDM, DLC, original textures/audio/video, keys).
- All game-derived artifacts (lifted C++, COFF `.obj` files, game-linked `xc3.exe`, translated SPIR-V shaders, `.pack` archives, PGO profiles).
- User saves, personal INI configs, and community controller artwork archives (`CC BY-NC-ND 4.0`).
