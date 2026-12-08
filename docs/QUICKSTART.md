# Quick Start

This guide covers preparing a local Windows installation of **Xenoblade Chronicles 3 — Nintendo Switch 2 Edition (`3.0.0`, Program ID `040074F013262001`)** using the Project Ouroboros launcher.

## Prerequisites

Before running **Build from Source**, ensure you have:

1. Your own legally acquired and authorized **plaintext NUP** or **extracted game directory** (`exefs` + `content`) for version `3.0.0` (`040074F013262001`).
2. A prepared local build toolchain descriptor (`toolchain.json`) pointing to the documented external build prerequisites (MSVC Build Tools, Windows SDK, `clang-cl`, `CMake`, `Ninja`, `Python 3.11+`, pinned `NXRT`/`nxrecomp` sources, FFmpeg/codec dev kit, and `SPIRV-Tools`). See [Build from Source](BUILD.md).
3. Sufficient SSD free space:
   - **Plaintext NUP route:** ~32.2 GB for verified staging plus working space for CPU compilation and shader generation.
   - **Extracted directory route:** Game files remain in place (read-only); only working build and shader space is used in the target installation folder.

## Step-by-Step Setup

1. **Extract the Windows preview ZIP** (`xc3-ns2-recomp-v0.1.0-preview-windows-x64.zip`) to a clean folder (for example, `C:\Games\ProjectOuroboros`). No manual launcher compilation is required.
2. **Launch `xc3-launcher.exe`** and open the **Installation** tab.
3. **Select your game source & destination:**
   - Choose either **Install from NUP** (`Select NUP`) or **Use Extracted Game Files** (`Select folder`).
   - Choose a clean destination folder with sufficient free space (~40 GiB for NUP, ~8 GiB for extracted dump).
4. **Click `Install Game`:**
   - The launcher automatically verifies Program ID `040074F013262001` (`3.0.0`), checks disk space across affected drives, detects installed Windows build tools, and asks for your explicit authorization before downloading any missing official build dependencies into `<Destination>\_toolchain`.
   - Once authorized, it automatically provisions missing official dependencies, prepares game data, lifts and compiles all 153 CPU objects (memory-safe parallelism), links `xc3.exe` with the embedded Ouroboros icon, audits all `121,042` RELR entries, and prepares/validates the `30,776` required Vulkan 1.3 shaders.
   - Keep the game closed during installation, shader generation, controller artwork import, and save operations.
5. **Play:**
   - Once verified, **Play** unlocks automatically on the **Home** screen (`F1` opens in-game settings; `F10` toggles telemetry HUD).
   - Individual manual steps (`Inspect source`, `Prepare game data`, `Build with Custom Toolchain JSON…`) remain available under **Advanced Preparation Tools**.
