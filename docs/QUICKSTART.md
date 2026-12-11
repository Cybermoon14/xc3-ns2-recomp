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

1. **Extract `xc3-ns2-recomp-v0.2.4-preview-windows-x64.zip`** to a clean folder (for example, `C:\Games\ProjectOuroboros`). Unicode folder names are supported.
2. **Launch `xc3-launcher.exe`** (English default; 5 languages available under **Language**) and open **Installation**.
3. **Select your game source & destination:**
   - Choose either **Install from NUP** (`Select NUP`) or **Use Extracted Game Files** (`Select folder`).
   - Choose a clean or resumable destination folder.
4. **Click `Install Game`:**
   - The launcher verifies Program ID `040074F013262001` (`3.0.0`), checks disk space across affected drives, verifies bundled portable tools, detects host CPU capabilities (`x86-64-v3` or safe `x86-64` fallback), reuses any already-provisioned dependencies under `<Destination>\_toolchain`, requests explicit consent if Microsoft SDK/CRT downloads are needed, prepares game data, compiles all 153 CPU objects (selective `/O2` on 25 hot shards + `/O1` on 128 cold shards, memory-safe parallelism), links `xc3.exe`, audits `121,042` RELR entries, and prepares/validates `30,776` Vulkan 1.3 shaders.
   - Keep `xc3.exe` closed during installation, runtime upgrades, shader generation, mod/controller artwork import, and save operations.
5. **Upgrading an existing `v0.1.0` / `v0.1.1` / `v0.1.2-preview` installation:**
   - Extract `xc3-ns2-recomp-v0.2.4-preview-windows-x64.zip` into a separate launcher folder, open `xc3-launcher.exe`, select your existing game folder, and click **Upgrade Runtime to v0.2.0-preview**. Prepared game data, saves, mods, controller prompts, verified shaders, and 128 cold CPU objects are reused automatically. *(If you already upgraded your runtime to `v0.2.0-preview`, updating the launcher to `v0.2.4-preview` does not recompile `xc3.exe`.)* See [docs/UPDATING.md](UPDATING.md).
6. **Play:**
   - Once verified, **Play** unlocks automatically on the **Home** screen (`F1` opens in-game settings; `F10` toggles telemetry HUD).
   - Individual manual steps remain available under **Advanced Preparation Tools**.
