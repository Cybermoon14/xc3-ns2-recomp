# Controller Artwork & Mods

Project Ouroboros includes a native read-only synthetic `ARH`/`ARD` overlay system that lets you use **Xbox**, **PlayStation 4 (DualShock 4)**, or **PlayStation 5 (DualSense)** button prompts in-game while keeping your original game files untouched.

## Supported Community Archives (Local User Import Only)

Because the community button-prompt mods are licensed under **CC BY-NC-ND 4.0**, **Project Ouroboros does not bundle or redistribute these archives or converted textures**. Download the original unmodified archives directly from their authors and import them locally in the launcher's **Mods** tab:

- **PlayStation 4 & PlayStation 5 (`ps4buttons.7z`, `ps5buttons.7z`)** by **gaun217** — [GameBanana Mod #645044](https://gamebanana.com/mods/645044)
- **Xbox (`xc3_xbox_button_prompts.zip`)** by **mega pilk** — [GameBanana Mod #640770](https://gamebanana.com/mods/640770)

## How Local Import Works

1. Close the game before importing or toggling controller artwork.
2. Open the **Mods** tab in the launcher and select the original downloaded archive.
3. The local worker (`tools/prepare_controller_prompts.py`) verifies the archive SHA-256, converts the WILAY atlas entries locally using the built BC7 encoder bridge, and stores the generated overlay inside your installation directory.
4. Select `Auto`, `Xbox`, `PS4`, `PS5`, or `Nintendo` on the **Controls** tab (or via `F1`) and **restart the game** for the mounted overlay to take effect.

## Current Limitations

- Switching button prompt overlays requires restarting the game (live GPU atlas eviction is not supported).
- Some in-game tutorial illustrations still display original Nintendo diagrams.
- If a primary overlay bundle is missing or invalid, the runtime falls back cleanly to original Nintendo resources.
