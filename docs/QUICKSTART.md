# Quick Start

This guide covers installing **Xenoblade Chronicles 3 — Nintendo Switch 2 Edition (`3.0.0`, Program ID `040074F013262001`)** using the self-contained Project Ouroboros Windows preview package.

## Prerequisites

You only need:

1. Your own legally acquired and authorized **plaintext NUP** or **extracted game directory** (`exefs` + `content`) for version `3.0.0` (`040074F013262001`).
2. **Windows 10 or Windows 11 (x64)** (any Windows display language / locale is supported — no `chcp 65001` or system locale change required).
3. Sufficient SSD free space:
   - **Plaintext NUP route:** ~40 GiB recommended (~34.4 GiB measured during isolated end-to-end validation).
   - **Extracted directory route:** ~8 GiB recommended (game files remain in place, read-only).

You do **not** need to manually install Python, .NET SDK, CMake, Ninja, NASM, Git, LLVM, PowerShell 7, or Vulkan SDK when using the downloadable Windows preview ZIP — all legally redistributable open-source tools are bundled under `toolchain\`.

Only proprietary **Microsoft Windows SDK C++** (~200 MiB compressed, official NuGet) and **Microsoft Visual C++ 14.44 CRT/Linker** (~77 MiB, official Visual Studio VSIX) are excluded from the ZIP due to Microsoft license restrictions. If not already present on your PC, the launcher requests your explicit consent and downloads them automatically into `<Destination>\_toolchain`.

## Step-by-Step Setup

1. **Extract `xc3-ns2-recomp-v0.1.2-preview-windows-x64.zip`** to a clean folder (for example, `C:\Games\ProjectOuroboros`). Do not download the small `launcher-update` ZIP for a fresh install or manual upgrade.
2. **Launch `xc3-launcher.exe`** (English default; 5 languages available under **Language**) and open **Installation**.
3. **Select your game source & destination:**
   - Choose either **Install from NUP** (`Select NUP`) or **Use Extracted Game Files** (`Select folder`).
   - Choose a clean or resumable destination folder.
4. **Click `Install Game`:**
   - The launcher verifies Program ID `040074F013262001` (`3.0.0`), checks disk space across affected drives, verifies bundled portable tools, reuses any already-provisioned dependencies under `<Destination>\_toolchain`, requests explicit consent if Microsoft SDK/CRT downloads are needed, prepares game data, compiles all 153 CPU objects (memory-safe parallelism), links `xc3.exe`, audits `121,042` RELR entries, and prepares/validates `30,776` Vulkan 1.3 shaders.
   - Keep `xc3.exe` closed during installation, shader generation, controller artwork import, and save operations.
5. **Play:**
   - Once verified, **Play** unlocks automatically on the **Home** screen (`F1` opens in-game settings; `F10` toggles telemetry HUD).
   - Individual manual steps remain available under **Advanced Preparation Tools**.
