# Phase 5 — Redesigned WPF Mods UI & Localization Parity

**Modified Files:**
- [launcher/Pages.cs](file:///M:/Project%20Ouroboros/Development/launcher/Pages.cs)
- [launcher/MainWindow.xaml.cs](file:///M:/Project%20Ouroboros/Development/launcher/MainWindow.xaml.cs)
- [localization/en-US.json](file:///M:/Project%20Ouroboros/Development/localization/en-US.json)
- [localization/pt-BR.json](file:///M:/Project%20Ouroboros/Development/localization/pt-BR.json)
- [localization/es-ES.json](file:///M:/Project%20Ouroboros/Development/localization/es-ES.json)
- [localization/ja-JP.json](file:///M:/Project%20Ouroboros/Development/localization/ja-JP.json)
- [localization/zh-CN.json](file:///M:/Project%20Ouroboros/Development/localization/zh-CN.json)

---

## 1. UI Redesign (`BuildMods` in `Pages.cs`)

The **Mods** page now presents two clearly separated views:

1. **Game Mods (Default View):**
   - **Drag-and-Drop Dropzone + Toolbar:** Accepts dropped `.zip`, `.7z`, and unpacked RomFS folders, alongside explicit buttons (`Import Mod (.zip / .7z)`, `Import Mod Folder`, `Verify & Repair Mods`, `Open Mods Folder`).
   - **Live Summary Pills:** Shows `Installed`, `Enabled`, `Conflicts`, and `Translated Shaders` counts.
   - **Search & Category Filtering:** Case-insensitive filtering by mod name, ID, target archive, or asset path plus category filter chips (`All`, `Character`, `UI`, `Visuals`, `Gameplay`, `Audio`, `General`).
   - **Priority-Ordered Mod Cards (`#1` wins conflicts):** Thumbnail preview (`BitmapCacheOption.OnLoad` to prevent Windows file locking on removal), archive tags (`bf3`, `dlc03`), Switch 1 shader conversion count (`Switch 1 SPIR-V: 158/158`), conflict badges (`Wins N overlap(s)` / `Overridden on N file(s)`), Enable/Disable toggle, Priority Up (`▲`) / Down (`▼`), Details inspector, and Remove button.
   - **Details & Conflict Inspector:** Displays exact relative RomFS paths, sizes, archive routing, `DRSM` revision, and conflict winners.
   - **Cheats Scope Separation Notice:** Explicitly states that ExeFS binary patches are blocked and memory cheats are excluded/kept separate from RomFS mods in v0.2.0.
2. **Controller Prompts:** Preserves the three PS4/PS5/Xbox controller prompt cards, coverage notes, `Enable Profile`, and `Import local artwork` workflow untouched.

## 2. Localization & Build Verification

- Added 37 new localization entries synchronized across all 5 language catalogs (`485` keys per JSON file, verified 100% key parity and non-empty strings via `test_localization_key_parity`).
- Built `launcher/Ouroboros.csproj` (`Release`, `net10.0-windows`, `x64`) with **0 warnings, 0 errors**.
