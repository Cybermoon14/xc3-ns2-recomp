# Launcher updates, runtime migration, and recovery

## Check the launcher and runtime versions separately

**Home** and **Diagnostics** show three independent versions:

| Component | What it identifies | In [v0.2.5-preview](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/tag/v0.2.5-preview) |
| --- | --- | --- |
| Launcher | The portable Windows launcher, installer, and Smart Updater | `v0.2.5-preview` |
| Installed Runtime | The native `xc3.exe` built in your game folder | `v0.2.1-preview` after upgrading |
| Game | The supported Xenoblade Chronicles 3 Nintendo Switch 2 Edition game data | `3.0.0` |

Opening a new launcher does not change your installed runtime. Check the [release notes](https://github.com/Cybermoon14/xc3-ns2-recomp/releases) for the version pair and package type before updating:

- **Launcher-only update (`scope: "launcher"`):** Use **Updates** if it offers a signed incremental package for your current launcher. It updates the launcher without rebuilding `xc3.exe`. The signed full package remains available as a fallback.
- **Runtime upgrade (`scope: "launcher+runtime"`):** Use the signed full portable package, then run **Upgrade Runtime** for your existing game folder. An incremental launcher ZIP cannot update the native runtime. This is the path for `v0.2.5-preview`.

## Upgrade an existing installation to v0.2.5-preview

You do not need to reinstall the game. These steps apply to existing `v0.2.0-preview` runtimes and supported legacy `v0.1.x` installations.

1. **Close the game and the old launcher.** Keep the existing game installation and its `_toolchain` directory where they are.
2. From the [v0.2.5-preview release](https://github.com/Cybermoon14/xc3-ns2-recomp/releases/tag/v0.2.5-preview), download `xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip` and verify its SHA-256 against the `SHA256SUMS.txt` from the same release.
3. **Extract the full ZIP into a new, separate launcher folder.** Do not extract it over the game installation. Keep the old launcher folder until you have verified the upgrade.
4. Open the new `xc3-launcher.exe` and select your **existing game installation folder** if it was not detected. Use **Installation** to reselect it if needed.
5. On **Home**, click **Upgrade Runtime to v0.2.1-preview**. Wait for the upgrade to finish. The launcher verifies and reuses compatible prepared data, lifted CPU objects, the shader pack and pipeline caches. It rebuilds and relinks the native runtime without a full game reinstall. Saves, mods, controller artwork, NVIDIA dependencies, and settings are preserved.
6. In **Home** or **Diagnostics**, verify both versions: **Launcher `v0.2.5-preview`** and **Installed Runtime `v0.2.1-preview`**. Then launch the game. If the runtime still shows an older version, opening the new launcher alone did not finish the upgrade.

### Command-line alternative

From the extracted launcher directory, use the existing installation and its valid toolchain descriptor:

```powershell
.\toolchain\python\python.exe -B .\launcher\backend.py upgrade-runtime '<install-dir>' '<install-dir>\_toolchain\toolchain.local.json'
```

## Automatic notifications and signed packages

The launcher can check the official GitHub releases at startup without blocking the UI. You can change this setting in **Updates**. A check does not download or install anything without your confirmation.

The Smart Updater checks the publisher signature and SHA-256 digests before applying managed updates. For a manual full-package download, use the ZIP and `SHA256SUMS.txt` from the same official release.

## Recovery

- **The old updater says `unsafe_destination`, fails to restart, or refuses a modified managed file:** Keep your existing game installation intact and follow the full-package steps above. Do not delete `save/` or `save_backups/` or disable integrity checks to get past an update error.
- **The launcher does not reopen or Windows prompts for elevation:** In the newer launcher, use **Updates → Open helper log** or inspect `.ouroboros-update/helper.log`. The helper handles the `RUNASADMIN` / `WinError 740` restart path. Canceling the UAC prompt is recorded as `uac_cancelled`.
- **Launcher update rolled back:** Check the helper log and `.ouroboros-update/journal.json`. A rollback is not a successful update; confirm the installed launcher version before retrying.
- **Runtime upgrade was interrupted:** Keep `.runtime-upgrade-backup` intact. Rerun **Upgrade Runtime** from the new launcher; it checks for interrupted runtime swaps and restores the previous state before retrying. If it still fails, export diagnostics rather than deleting the game folder or build checkpoints.

See [Troubleshooting](TROUBLESHOOTING.md) for other installation or gameplay issues. Remove personal paths, usernames, and private information from diagnostics before sharing them. Never attach game files, keys, or saves.
