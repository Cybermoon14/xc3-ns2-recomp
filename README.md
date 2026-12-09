<p align="center">
  <img src="assets/branding/ouroboros-logo.png" alt="Project Ouroboros — Xenoblade Chronicles 3 Nintendo Switch 2 Edition" width="760">
</p>

<h1 align="center">Project Ouroboros</h1>

<p align="center">
  <strong>Xenoblade Chronicles 3 — Nintendo Switch 2 Edition</strong><br>
  <em>Beyond the limits of Aionios.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%20x86--64-0A66C2?style=flat-square" alt="Platform: Windows x86-64">
  <img src="https://img.shields.io/badge/Release-v0.1.1--preview%20(Prerelease)-1F6FEB?style=flat-square" alt="Release: v0.1.1-preview (Prerelease)">
  <img src="https://img.shields.io/badge/Target%20Version-3.0.0%20(040074F013262001)-8B1E3F?style=flat-square" alt="Target Version: 3.0.0">
  <img src="https://img.shields.io/badge/License-GPL--3.0-2E7D32?style=flat-square" alt="License: GPL-3.0">
</p>

<p align="center">
  <strong><a href="https://github.com/Cybermoon14/xc3-ns2-recomp/releases/tag/v0.1.1-preview">Download Project Ouroboros v0.1.1-preview (Windows x64 Prerelease)</a></strong><br>
  <sub><code>xc3-ns2-recomp-v0.1.1-preview-windows-x64.zip</code> · SHA-256: <code>70c713c56682e18d6915b78cb0a756a74c7d1f4b0c45bbc7671346d83de6e041</code></sub>
</p>

<p align="center">
  <sub>Header artwork is AI-generated fan artwork created for Project Ouroboros and is not official Nintendo or MONOLITH SOFT artwork.</sub>
</p>

---

> ### IMPORTANT — BRING YOUR OWN GAME
>
> **Project Ouroboros does not provide Xenoblade Chronicles 3, game dumps, ROMs, encryption keys, or original game assets.**
>
> Users must provide their own legally acquired and authorized game data. Game-specific executable and shader artifacts are prepared locally on the user's computer from verified user input.
>
> **Do not request or share copyrighted game files, encryption keys, or derived game binaries through GitHub Issues or Pull Requests.**

---

## About

**Project Ouroboros** (`xc3-ns2-recomp`) is an independent native Windows port of **Xenoblade Chronicles 3 — Nintendo Switch 2 Edition**, built through static recompilation of the original ARM64 game code into native x86-64 code.

Powered by a Vulkan and SDL3 runtime, the project aims to provide a polished PC experience with modern graphics options, configurable performance, native controller support, and a streamlined local installation process.

- **Target game version:** `3.0.0` (Nintendo Switch 2 Edition)
- **Program ID:** `040074F013262001`
- **Platform:** Windows 10 / 11 (`x86-64`)
- **Latest public release:** [`v0.1.1-preview` (Prerelease)](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/tag/v0.1.1-preview) *(interactive graphical NUP installation and game launch completed by the user on the development system; independent clean-host Windows acceptance and full campaign playthrough remain open)*

---


The **v0.1.2-preview candidate** adds an Updates page and standard non-Steam shortcuts. Release discovery is optional at startup. The candidate can verify and stage incremental updates and recover failed launcher replacements after publisher signing is configured. Current users can migrate using a separate portable launcher folder and keep their existing game installation. [Updates and migration](docs/UPDATING.md) · [Add to Steam](docs/STEAM.md)

## Features

| Feature | Status | Notes |
| :--- | :--- | :--- |
| Native ARM64-to-x86-64 static recompilation (`153` lifted objects, `121,042` RELR) | **Implemented** | Verified on development host via authorized NUP and extracted-dump inputs |
| Vulkan rendering & persistent pipeline caches | **Implemented** | Native Win32 swapchain, Vulkan 1.3 SPIR-V validation |
| Up to ~60 FPS in tested gameplay areas | **Partial** | Measured on i5-10400 + RTX 3060 in opening & Everblight Plain; not guaranteed across all scenes or GPUs |
| Built-in TAAU temporal upscaling | **Implemented** | Default upscaler (`frame_gen = off`) |
| NVIDIA DLSS & AMD FidelityFX FSR 3 | **Experimental** | Supported when official runtime DLLs are supplied locally; clean fallback to TAAU |
| Offline shader extraction & Vulkan 1.3 validation | **Implemented** | Reconciles `30,784` reference identities (`30,776` required valid program pairs locally validated on dev host) |
| Optimized guest memory management (`R5-LAZY-VAMM`) | **Implemented** | Demand-committed 10.5 GiB Switch 2 address space for 16 GB RAM hosts |
| SDL3 controller support & native ARH/ARD prompt overlays | **Implemented** | Automatic Xbox, DualShock 4, DualSense, and Nintendo layouts (restart required for overlay switch) |
| Local community controller artwork import | **Implemented** | Imports original archives locally without redistributing third-party artwork |
| In-game `F1` settings menu & `F10` telemetry HUD | **Implemented** | Shared `nxrt.ini` / `controls.ini` persistence across launcher and runtime |
| Native WPF graphical launcher (.NET 10) | **Implemented** | Dark-themed 11-screen launcher with unified Windows icon branding |
| Authorized plaintext NUP & extracted-dump installation | **Partial** | Both routes verified on development host; independent clean-host Windows acceptance pending |
| Local save management (backup, export, import) | **Implemented** | Byte-identical round-trip verified across 6 save slots |
| Multilingual launcher & F1 interface (5 languages) | **Implemented** | English (`en-US`) default; optional `zh-CN`, `ja-JP`, `pt-BR`, `es-ES` |
| Full campaign & DLC playthrough compatibility | **Partial / Open** | Early chapters and tested areas verified; full campaign soak remains open |
| Optional LLVM PGO optimized native variant | **Experimental** | Tooling included; matched benchmark acceptance pending |
| Built-in mod support | **Implemented** | Manage compatible game mods directly through the dedicated Mods page in the launcher |
| Integrated Smart Updater | **Implemented** | Signed incremental launcher updates, integrity verification, and automatic rollback |
| Steam library integration | **Implemented** | Direct game launching, shortcut repair, and duplicate prevention |

---

## Launcher Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/images/launcher-home.png" alt="Project Ouroboros Launcher — Home"><br><sub><strong>Home</strong> — Direct play, status summary, and quick controls</sub></td>
    <td width="50%"><img src="docs/images/launcher-graphics.png" alt="Project Ouroboros Launcher — Graphics"><br><sub><strong>Graphics</strong> — Unified resolution, upscaler cards, and display controls</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/launcher-controls.png" alt="Project Ouroboros Launcher — Controls"><br><sub><strong>Controls</strong> — SDL3 input profiles and native button prompt overlays</sub></td>
    <td width="50%"><img src="docs/images/launcher-installation.png" alt="Project Ouroboros Launcher — Installation"><br><sub><strong>Installation</strong> — Authorized NUP and extracted-dump local preparation</sub></td>
  </tr>
</table>

---

## Download & Installation

> **[Download Project Ouroboros v0.1.1-preview — Windows x64 (`xc3-ns2-recomp-v0.1.1-preview-windows-x64.zip`)](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/tag/v0.1.1-preview)**
> Verify archive SHA-256 against [`SHA256SUMS.txt`](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/download/v0.1.1-preview/SHA256SUMS.txt): `70c713c56682e18d6915b78cb0a756a74c7d1f4b0c45bbc7671346d83de6e041`

1. **Download and extract the Windows package** (`xc3-ns2-recomp-v0.1.1-preview-windows-x64.zip`) to a folder of your choice.
2. **Open `xc3-launcher.exe`** (English by default; switchable across 5 languages under **Language**).
3. **Select your authorized Xenoblade Chronicles 3 Switch 2 Edition 3.0.0 NUP** (`Select NUP`, or choose an authorized extracted `exefs + content` folder via `Select folder`).
4. **Choose the installation destination** (~40 GiB free for NUP preparation, ~8 GiB free for an extracted dump).
5. **Click `Install Game`** and grant consent if prompted for any missing Microsoft Windows SDK / MSVC CRT downloads.
6. **Launch the game** from the launcher once preparation completes cleanly.

### Bundled Toolchain & External Microsoft Dependencies

- **Already bundled inside `toolchain\` (no manual developer setup required):** Portable Python `3.11.9` (`Pillow`, `zstandard`, `capstone`, `lz4`), `LLVM 19.1.7` (`clang-cl`, `lld-link`, `llvm-lib`), `CMake 3.31.6`, `Ninja 1.12.1`, `NASM 2.16.03`, Khronos `SPIRV-Tools 1.4.363.0` + `glslangValidator 16.7.0`, precompiled generic `spirv_harness.exe`, FFmpeg + `libvpx`/`libvorbis`/`libogg` media kit, 6 graphics source archives (`SDL3`, `ImGui`, `VMA`, `zstd`, `Vulkan-Headers`, `volk`), and pinned upstream `NXRT`/`nxrecomp`/`nso-reader` sources.
- **Automatic official Microsoft downloads (only if absent on your PC, after explicit user consent):**
  - **Microsoft Windows SDK C++ (`10.0.26100.4948`)** via official NuGet (~65 MiB) — headers, x64 import libraries, `rc.exe`, and `mt.exe`.
  - **Microsoft Visual C++ `14.44` CRT & Linker** via official Visual Studio channel VSIX packages (~77 MiB) — CRT headers, x64 static libraries, and `link.exe`.

For full dependency manifests and notices, inspect `DEPENDENCIES.json` inside the release package, [docs/QUICKSTART.md](docs/QUICKSTART.md), and [docs/BUILD.md](docs/BUILD.md).

---

## Supported Game Version

- **Title:** Xenoblade Chronicles 3 — Nintendo Switch 2 Edition
- **Display Version:** `3.0.0`
- **Program ID:** `040074F013262001`

Other game versions, base Switch 1 builds, or modified dumps are **not tested** and fail input verification before staging.

---

## Hardware Requirements

### Tested Hardware (Development System)

The figures reported in this repository were measured on a single development machine:

- **CPU:** Intel Core i5-10400 (`6C / 12T`, `x86-64-v3`)
- **GPU:** NVIDIA GeForce RTX 3060 12 GB (Vulkan 1.3 driver)
- **RAM:** 16 GB
- **Storage:** SSD (~32.2 GB required for NUP preparation plus working build/shader space)
- **OS:** Windows 11 x64
- **Controller:** Sony PlayStation DualSense (wired USB)

In tested areas (opening sequence and Everblight Plain at `1920x1080`, Native render quality, TAAU, 60 FPS cap, frame generation off), the standard R8 build reached `59.4–59.7 FPS` average in warm-cache benchmarks on this system. Heavy real-time cutscenes and unoptimized `/O1` builds can dip into the 45–55 FPS range.

### Preliminary Requirements

- 64-bit Windows 10 or Windows 11
- CPU with `x86-64-v3` (AVX2 / FMA) support
- Vulkan 1.3 capable GPU with up-to-date drivers
- 16 GB RAM recommended (with `R5-LAZY-VAMM` enabled)
- SSD with sufficient space for local compilation and shader caching

### Untested Hardware

- **AMD Radeon and Intel Arc GPUs** have not yet been validated.
- **Other CPU architectures** and lower-RAM configurations have not been validated.
- **60 FPS is not guaranteed** across all hardware configurations or all game areas.

---

## Controller Support

- Native **SDL3** gamepad support for Xbox, PlayStation DualShock 4, PlayStation DualSense, and Nintendo controllers.
- **Native button prompt overlays** (`Nintendo`, `Xbox`, `PS4`, `PS5`, `Auto`) mounted through a read-only synthetic ARH/ARD overlay at startup (changing artwork profiles requires restarting the game).
- Wired DualSense automatic PS5 prompt selection has been verified locally. **Bluetooth controller transport** and full physical button-matrix testing remain open.
- Community button prompt archives are **not redistributed** in this repository; users import original archives locally through the **Mods** page. See [docs/MODS.md](docs/MODS.md).

---

## Controls and Shortcuts

| Shortcut | Action |
| :--- | :--- |
| `F1` | Open / close the in-game settings menu |
| `F10` | Toggle the performance telemetry & frametime graph HUD |

Keyboard and gamepad bindings are configurable through the launcher and `controls.ini`. See [docs/SETTINGS.md](docs/SETTINGS.md).

---

## Language Support

- **English (`en-US`)** is the official project language and the default on every fresh installation regardless of Windows display language.
- Optional interface languages available in both the launcher and native `F1` menu:
  - English (`en-US`)
  - Simplified Chinese (`zh-CN`)
  - Japanese (`ja-JP`)
  - Brazilian Portuguese (`pt-BR`)
  - Spanish (`es-ES`)
- Application UI language is stored independently from in-game text and voice settings. See [docs/LANGUAGES.md](docs/LANGUAGES.md).

---

## Known Limitations

- **Clean-host Windows acceptance remains pending:** Interactive NUP installation through `xc3-launcher.exe` and launching the installed game were completed successfully on the development system (`153` verified objects, `30,776` validated shaders); independent clean-host Windows testing is still open.
- **Full campaign and DLC playthrough compatibility** has not yet been tested end-to-end.
- **AMD and Intel GPUs** and **Bluetooth controllers** are not yet validated.
- **Performance parity across all scenes** (including heavy cutscenes and optional LLVM PGO promotion) remains under active work.
- **Some in-game tutorial illustrations** still display original Nintendo controller diagrams even when Xbox or PlayStation overlays are active.
- **External build toolchain required:** Building from source requires user-installed MSVC/Windows SDK, LLVM (`clang-cl`), pinned upstream `NXRT`/`nxrecomp` checkouts, FFmpeg/codec libraries, and `SPIRV-Tools`.

See [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) and [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) for details.

---

## Credits and Acknowledgments

### Primary Projects & Technical Foundations

- **[weile10000 — XC2 NS2 Recomp](https://github.com/weile10000/xc2-ns2-recomp):** Direct upstream runtime (`NXRT`) and static-lifting (`nxrecomp`) source dependency, and primary Windows architectural reference.
- **[leitoga — XC3 PC Port for Linux](https://github.com/leitoga/XC3-PC-PORT):** XC3 input layout, NSO reader reference, and shader investigation reference.
- **[Duck912 — XCDE NS2 Recomp](https://github.com/Duck912/xcde-ns2-recomp):** Windows architecture and launcher reference.
- **[Goldoire — fefw-recomp](https://github.com/Goldoire/fefw-recomp):** Upstream static-lifting and `NXRT` runtime foundation.
- **[jmars125 — xc3-recomp](https://github.com/jmars125/xc3-recomp):** Compatible NSO reader reference for local RELR generation.

*(External project maintainers are not affiliated with and did not personally work on Project Ouroboros.)*

### Community Controller Artwork (Local User Import Only — Not Redistributed)

- **gaun217** — [PlayStation 4 & PlayStation 5 Button Prompts](https://gamebanana.com/mods/645044) (`CC BY-NC-ND 4.0`)
- **mega pilk** — [Xbox Button Prompts](https://gamebanana.com/mods/640770) (`CC BY-NC-ND 4.0`)

### AI-Assisted Development

Project Ouroboros was developed with engineering assistance from **OpenAI Codex** and **Google Antigravity**.

For full dependency attributions, commit pins, and license notices, see [CREDITS.md](CREDITS.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), and [CODE_PROVENANCE.md](CODE_PROVENANCE.md).

---

## License

Project Ouroboros first-party source code is licensed under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](LICENSE).

Third-party libraries, upstream components, and runtime notices retain their respective licenses and copyright notices. See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and `licenses/`.

---

## Legal Notice

Project Ouroboros is an independent, unofficial project focused on interoperability and game preservation. It is not affiliated with, endorsed by, or sponsored by **Nintendo** or **MONOLITH SOFT**.

All game titles, characters, trademarks, and original game assets belong to their respective rights holders. Users are solely responsible for obtaining and using their own game data in compliance with applicable laws.
