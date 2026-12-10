# Phase 3 & 4 — Mod Importer, Safety Validation & Switch 1 Compatibility Pipeline

**Added / Modified Modules:**
- [launcher/mod_formats.py](file:///M:/Project%20Ouroboros/Development/launcher/mod_formats.py)
- [launcher/mod_converter.py](file:///M:/Project%20Ouroboros/Development/launcher/mod_converter.py)
- [launcher/mod_manager.py](file:///M:/Project%20Ouroboros/Development/launcher/mod_manager.py)
- [launcher/backend.py](file:///M:/Project%20Ouroboros/Development/launcher/backend.py)

---

## 1. Untrusted Mod Source Inspection & Layout Normalization (`mod_formats.py`)

- **Archive & Folder Readers:** Supports `.zip` (Python stdlib streaming decompression), `.7z`/`.tar` (via `tar.exe`), and unpacked mod directories (`os.walk(..., followlinks=False)`).
- **Root Normalization:** Automatically resolves common mod layouts:
  - `<wrapper>/romfs/...` (e.g., `Nia blade cosplay/romfs/...`, `Mio Nia blade outfit uncensored/romfs/...`)
  - `romfs/...`
  - `contents/<title_id>/romfs/...` & `atmosphere/contents/<title_id>/romfs/...` (validated against XC3 title IDs `010074F01326*` / `040074F01326*`)
  - Nested `<pack>/<variant>/romfs/...`
  - Direct top-level RomFS trees (`chr/`, `menu/`, `bdat/`, `sound/`, etc.)
- **Preview Image Staging:** Extracts safe root/pack preview images (`Screenshot_*.png`, `preview.*` <= 8 MiB) without mixing them into game RomFS assets.

---

## 2. Offline Switch 1 -> Switch 2 Compatibility Converter (`mod_converter.py`)

- Scans `.wismt` `DRSM` containers, decompresses `xbc1` (both ver 1 zlib and ver 3 zstd), parses `HCPS` (`SPCH`) blocks, and extracts Switch 1 `NVN1` (`CONTROL_ID == 1`, `0x880` control header) and `NVN2` (`CONTROL_ID == 201`) blocks not already present in `<install>/shaders/{shaders,compiled}/results.tsv`.
- Invokes the bundled portable `spirv_harness.exe --batch ... --spirv-val spirv-val.exe` into an isolated staging directory.
- Fingerprints each mod's translated shaders by SHA-256 of input `.wismt`, translator binary digests, and validator digest under `mods/game/shaders/by-mod/<mod_id>/translation.json`.
- Atomically merges active enabled mods' translated shaders into `mods/game/shaders/spirv/` (`results.tsv` + `<hash>.spv`), leaving base game shaders untouched.

---

## 3. Clean Separation from Controller Artwork (`backend.py`)

- Fixed `import_art()` (`backend.py`): removed the unhandled single-tuple unpack (`profile, = [...]`) that produced `not enough values to unpack (expected 1, got 0)` in Issue #4.
- `artwork` now detects general RomFS game mod archives and raises an explicit message guiding the user to **Mods -> Game Mods -> Import Mod**.
- Conversely, `inspect_mod_source()` and `import_mod()` detect the 3 verified controller artwork archives (`ps4buttons.7z`, `ps5buttons.7z`, `xc3_xbox_button_prompts.zip`) and direct users to the **Controller Prompts** tab.
- All mutating mod CLI actions (`mod-import`, `mod-toggle`, `mod-reorder`, `mod-remove`, `mod-repair`) enforce `check_idle()` before modifying files or `nxrt.ini`.
