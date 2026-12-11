# Troubleshooting

## Input Verification Fails
- Confirm your game input is **Xenoblade Chronicles 3 — Nintendo Switch 2 Edition `3.0.0`** (`Program ID 040074F013262001`).
- For extracted dumps, select the parent folder containing both `exefs/` and `content/` (all 7 NSOs and `main.npdm` must match expected SHA-256 digests).
- Wrong versions, encrypted packages without authorized plaintext preparation, or partial dumps fail intentionally before staging.

## Play Button Remains Disabled
- Open **Installation** and run **Verify Installation** to see which required artifact (native executable, RELR table, or validated shader pack) is missing or incomplete.
- If a configuration file or relocation table was deleted, run **Repair** to recreate missing files without overwriting your saves or existing INI preferences.
- If the native executable or shader pack is missing or corrupted, re-run **Build from Source** with your verified `toolchain.json`.

## `VK_ERROR_DEVICE_LOST` / GPU Freeze During Gameplay (Open Issue #10 — Temporary Workaround)
- **Status:** Under investigation ([Issue #10](https://github.com/Cybermoon14/xc3-ns2-recomp/issues/10)) — **not yet fixed**.
- **Symptom:** After stable gameplay, the window freezes while audio/heartbeats continue, and `boot.log` records `VK_ERROR_DEVICE_LOST` at `nvn wait_serial(vkWaitSemaphores)` when `p3_rec_dedup = 1` is active.
- **Temporary workaround:** Open `nxrt.ini` in your game installation directory and set:
  ```ini
  p3_rec_dedup = 0
  ```
  Save the file and relaunch the game. Keep `p3_rec_dedup = 0` until an official runtime fix is published.

## Stuttering or FPS Drops Below 60 FPS
- **Disable VSync (`vsync = 0`) while keeping `fps_limit = 60`:** In heavy real-time cutscenes, VSync FIFO quantization can turn a slight CPU dip (e.g., 18 ms) into a 33–56 ms stutter spike.
- **First-run shader/pipeline warmup:** Cold runs build Vulkan graphics pipelines into `pipeline_cache.bin`; performance stabilizes after the first pass through an area.
- **Verify `render_quality = native` and `vamm_lazy_commit = 1`:** Check `nxrt.ini` or the launcher's **Graphics** and **Performance** tabs.
- **CPU headroom:** Standard standalone builds compile lifted shards at `/O1`. If CPU frame prep remains the bottleneck on heavy scenes, see the experimental PGO tooling in [docs/BUILD.md](BUILD.md).

## Controller Prompts Did Not Change
- Button prompt overlays mount at startup. **Restart the game** after changing the profile in the launcher or `F1` menu.
- Confirm the corresponding community archive was imported cleanly on the **Mods** page. Note that some in-game tutorial diagrams still use original Nintendo artwork.

## Exporting Diagnostics Safely
- Use the launcher's **Diagnostics** page to export a local report.
- Always inspect exported logs before attaching them to a GitHub Issue and remove personal paths, usernames, or private details. Never attach saves, keys, or game binaries.

## Portable Python dependencies

The portable installer checks its bundled Python libraries and the pinned nxrecomp source before preparing game data. If a preview reports a missing Python dependency, extract the entire updated full ZIP into a launcher directory. In Installation, select the same game source and installation destination. The installer reuses a matching verified game-data checkpoint and the existing toolchain descriptor. Keep the existing installation data and the `_toolchain` directory in place.

## Smart Updater Failures, `WinError 740`, or `unsafe_destination`
- **Inspect `.ouroboros-update/helper.log`:** In `v0.2.4-preview`, click **Open helper log** on the **Updates** page to view exact hand-off, elevation, and rollback diagnostics.
- **Launcher marked "Run this program as an administrator" (`RUNASADMIN`):** `v0.2.4-preview` automatically handles `WinError 740` via `ShellExecuteExW("runas")`. If you cancel the UAC prompt (`uac_cancelled`), re-run the update and accept the prompt, or remove the `RUNASADMIN` compatibility flag if not required.
- **Upgrading from an older `v0.2.0`–`v0.2.3` launcher that blocks with `unsafe_destination` or fails to restart:** Extract the full `xc3-ns2-recomp-v0.2.4-preview-windows-x64.zip` into a separate portable launcher folder and select your existing game folder. Your `v0.2.0-preview` runtime, saves, and mods are preserved without recompilation. See [Updates and Recovery](UPDATING.md).

## Steam Direct Launch & Windows Short Paths

- Ensure an installation is marked **Ready** in the launcher before clicking Play in Steam.
- Use **Add to Steam** on the **Home** page to repair a broken or outdated shortcut while preserving existing shortcuts.
- Check `steam-launch.log` in your installation logs folder if a direct Steam launch fails; Windows 8.3 short paths (such as `C:\PROGRA~2\Steam`) are handled automatically in `v0.1.2-preview` and newer.
- For launcher update rollback or migration issues, see [Updates and Recovery](UPDATING.md).
