# Game Mods & Controller Artwork

Project Ouroboros separates **Game Mods** (general RomFS overrides) from **Controller Artwork** (native button-prompt overlays) under the launcher's **Mods** tab. Original game archives remain untouched and read-only.

## 1. Universal RomFS Game Mods

Compatible community Xenoblade Chronicles 3 mods (such as loose-file and supported `ARH`/`ARD` character models, outfits, textures, and materials) can be imported locally through **Mods -> Game Mods**:

1. Close `xc3.exe` before importing, enabling, reordering, or removing mods.
2. Click **Import Mod** and select a mod ZIP archive or extracted folder containing a `romfs/` layout.
3. Project Ouroboros validates archive paths safely (blocking ExeFS binary patches `.nso`/`.ips`/`.pchtxt` and path traversal), routes overrides across base and DLC `ARH`/`ARD` archives, detects file conflicts, and converts compatible Switch 1 `NVN1` shaders into a separate secondary mod shader cache (`mods/game/shaders/spirv`) with `gl_Position` Z-prepass alignment.
4. Enable/disable mods and adjust load order directly in the **Mods** page, then launch or restart the game.

> [!NOTE]
> Compatibility is **not guaranteed for every third-party Xenoblade Chronicles 3 mod**. Some Switch 1 outfit mods (such as Nia's custom cosplay during camera-proximity fading) remain experimental and may exhibit flickering or visual incompatibilities.

## 2. Controller Button-Prompt Artwork (Local User Import Only)

Because community button-prompt mods are licensed under **CC BY-NC-ND 4.0**, **Project Ouroboros does not bundle or redistribute these archives or converted textures**. Download the original unmodified archives directly from their authors and import them locally under **Mods -> Controller Artwork**:

- **PlayStation 4 & PlayStation 5 (`ps4buttons.7z`, `ps5buttons.7z`)** by **gaun217** — [GameBanana Mod #645044](https://gamebanana.com/mods/645044)
- **Xbox (`xc3_xbox_button_prompts.zip`)** by **mega pilk** — [GameBanana Mod #640770](https://gamebanana.com/mods/640770)

### How Controller Artwork Import Works

1. Close the game before importing or toggling controller artwork.
2. Open **Mods -> Controller Artwork** and select the original downloaded archive.
3. The local worker (`tools/prepare_controller_prompts.py`) verifies the archive SHA-256, converts the WILAY atlas entries locally using the built BC7 encoder bridge, and stores the generated overlay inside `mods/controller-prompts/`.
4. Select `Auto`, `Xbox`, `PS4`, `PS5`, or `Nintendo` on the **Controls** tab (or via `F1`) and **restart the game** for the mounted overlay to take effect.

## Current Limitations

- Switching button prompt overlays or toggling game mods requires restarting the game (live GPU atlas/resource eviction is not supported).
- Some in-game tutorial illustrations still display original Nintendo diagrams.
- If a primary controller overlay bundle is missing or invalid, the runtime falls back cleanly to original Nintendo resources.
