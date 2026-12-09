# Steam integration

Open the **Home** page and choose **Add to Steam**. Select a local account if Steam has more than one. Close Steam cleanly when prompted, then confirm adding, repairing, or removing the shortcut. Restart Steam to reload your library.

The shortcut launches Project Ouroboros through its verified `--steam-play` direct-launch mode, even when the launcher UI is already open. It uses the installation already selected in the launcher, verifies the native executable hash, and passes your saved graphics, content, media, controller, and mod settings through the existing launch pipeline. Ensure an installed destination is ready before launching from Steam. Direct-launch issues are written to `steam-launch.log` beside your diagnostics logs.

Shortcut creation repairs duplicate or broken Project Ouroboros entries while preserving the shortcut identity and unrelated Steam shortcuts. A local backup named `shortcuts.ouroboros-backup.vdf` is stored beside the account's `shortcuts.vdf`. Damaged or unsupported VDF files are left untouched, and Steam login records or authentication credentials are never read.

The standard non-Steam shortcut adds the game to Steam with the embedded Project Ouroboros icon (no external artwork service is queried). Shortcut creation and direct game launching passed owner-operated Windows validation in `v0.1.2-preview`, including Steam installations under `Program Files (x86)` and Windows 8.3 short paths (`PROGRA~2`). Full Steam Input profile and Big Picture validation across diverse setups still remains open. [Manual release checklist](STEAM_MANUAL_VALIDATION.md)
