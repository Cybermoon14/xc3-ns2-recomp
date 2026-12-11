# Launcher updates, runtime migration, and recovery

## Independent Launcher & Runtime Versioning

Starting in `v0.2.3-preview`, Project Ouroboros tracks three version numbers independently:

- **Launcher version** (currently `v0.2.4-preview`): WPF UI, installer scripts, Smart Updater, and packaging.
- **Installed Runtime version** (currently `v0.2.0-preview`): the locally compiled native `xc3.exe` runtime.
- **Game version** (`3.0.0`): Xenoblade Chronicles 3 — Nintendo Switch 2 Edition.

Because `v0.2.1-preview` through `v0.2.4-preview` are **launcher-only** (`scope: "launcher"`) releases, updating from `v0.2.0`–`v0.2.3` to `v0.2.4-preview` does **not** recompile `xc3.exe` or touch your game data, saves, mods, or shader pack.

## Upgrade from v0.1.0-preview, v0.1.1-preview, or v0.1.2-preview to `v0.2.4-preview` (Runtime `v0.2.0-preview`)

The `v0.2.x` series introduces major native runtime improvements (P3 performance optimizations, fixed native `1920×1080` policy, universal RomFS mods, external save migration, and the integrated NVIDIA dependency manager). A launcher-only incremental update from `v0.1.x` is **not** sufficient because the native `xc3.exe` executable must be rebuilt locally to `v0.2.0-preview`.

Your existing prepared game data, saves, mods, controller prompts, verified `30,776`-entry shader pack, and `128` verified `/O1` cold CPU objects are reused automatically — you do **not** need to re-extract your NUP or regenerate shaders.

### Recommended upgrade steps

1. **Close Xenoblade Chronicles 3 (`xc3.exe`) and your previous launcher.** Keep your existing game folder and `_toolchain` directory in place.
2. **Download and verify the full `xc3-ns2-recomp-v0.2.4-preview-windows-x64.zip` package** against `SHA256SUMS.txt`.
3. **Extract the complete ZIP into a separate portable launcher folder.** Keep your previous launcher folder until the upgraded installation is verified.
4. **Open the new `xc3-launcher.exe`.** It automatically picks up your previously selected installation folder (or re-select it under **Installation**).
   - **Diagnostics** and **Home** distinguish your **Launcher version (`v0.2.4-preview`)**, **Installed Runtime version (`Legacy (< v0.2.0-preview)` → `v0.2.0-preview`)**, and **Game version (`3.0.0`)**. The launcher will never claim you are running the `v0.2.0-preview` runtime until the local runtime upgrade completes.
5. **Click `Upgrade Runtime to v0.2.0-preview`** on the **Home** page (or run via CLI: `toolchain\python\python.exe -B launcher\backend.py upgrade-runtime "<install-dir>" "<install-dir>\_toolchain\toolchain.local.json"`).
   - Verifies existing game files and shader pack integrity.
   - Reuses all `128` verified `/O1` cold CPU objects and recompiles only the `25` hot lifted shards at `/O2` using automatic `x86-64-v3` / `x86-64` host detection.
   - Compiles, links, and `--link-audit`s the new `v0.2.0-preview` `xc3.exe` in an isolated staging directory before modifying live files.
   - Safely merges P3 defaults (`gpl_cold = 0`, `mirror_granule_mb = 128`, `mirror_max_bind_mb = 256`, `p3_rec_dedup = 1`, `mirror_valid_s = 20`, `shader_pack_write = 0`, `mod_vs_zprepass_align = 1`) into `nxrt.ini` while preserving your language, upscaler, audio, controller, and mod settings.
   - Updates `ouroboros-install.json` (`"runtime_version": "0.2.0-preview"`) only after post-upgrade verification passes.
6. **Automatic rollback on failure:** If the upgrade is canceled or fails at any step, the previous `xc3.exe`, `nxrt.ini`, `relr.tsv`, and `ouroboros-install.json` are restored automatically from `.runtime-upgrade-backup`.

## Automatic Notifications & Signed Updates

Starting in `v0.2.2-preview`, the launcher performs a lightweight, non-blocking update check against official GitHub Releases at startup (enabled by default; can be toggled off anytime on **Updates**) and displays an inline notification banner on **Home** when a newer signed release is available. Checking never requires a GitHub account, and downloading or applying an update always requires your explicit confirmation.

- **Launcher-scoped releases (`compatibility.scope = "launcher"`):** Signed releases offer a small incremental changed-file ZIP (~2.56 MB for `v0.2.4-preview`) and a full ZIP fallback. Both verify the RSA-3072 publisher signature (`43d15f7e6d803843131bc6805c68294a3a0ff547a63d1f2678269350e87d5ab0`) and SHA-256 digests before applying.
- **Runtime-upgrade releases (`compatibility.scope = "launcher+runtime"`):** Releases that change the native runtime (such as `v0.2.0-preview`) declare `launcher+runtime` scope and publish only the full ZIP. The updater blocks automatic launcher-only replacement and directs you to download the full package and run **Upgrade Runtime**.

## Recovery

- **Launcher update diagnostics & hand-off (`v0.2.4-preview`):** The updater writes a persistent log to `.ouroboros-update/helper.log` (click **Open helper log** on **Updates** to inspect it) and uses an asynchronous readiness handshake (`.ouroboros-update/helper.ready.json`) before closing the launcher. If `xc3-launcher.exe` is flagged to run as Administrator (`RUNASADMIN` / `WinError 740`), the helper automatically falls back to Win32 `ShellExecuteExW("runas")`; canceling the UAC prompt is reported explicitly as `uac_cancelled`.
- **Legacy `save/` folders in the launcher root:** In `v0.2.4-preview`, harmless leftover `save/` and `save_backups/` folders inside the launcher directory are preserved untouched instead of blocking updates with `unsafe_destination`.
- **Recovering from an older `v0.2.0`–`v0.2.3` launcher that cannot self-update:** Download and extract the full `xc3-ns2-recomp-v0.2.4-preview-windows-x64.zip` into a separate portable launcher folder, open `xc3-launcher.exe`, and point it at your existing game installation. Your game data, saves, mods, and `v0.2.0-preview` runtime are preserved without recompilation.
- **Launcher update rollback:** The updater keeps a durable journal in `.ouroboros-update/journal.json` and backs up changed managed files. Close other launcher windows and the game before applying or recovering. If applying or starting the replacement fails, the helper restores the previous files automatically.
- **Runtime upgrade recovery:** If power loss or termination interrupts a runtime upgrade mid-swap, re-running `upgrade-runtime` automatically detects `.runtime-upgrade-backup/state.json` and restores the previous working installation before retrying.
- Use **Diagnostics** to verify installation health or export sanitized diagnostics. Keep your game folder, saves, mods, and `_toolchain` files intact during recovery.
