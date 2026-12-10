# Conflict Resolution, Diagnostics & Privacy Architecture

**Related Source:**
- [launcher/mod_manager.py](file:///M:/Project%20Ouroboros/Development/launcher/mod_manager.py)
- [launcher/backend.py](file:///M:/Project%20Ouroboros/Development/launcher/backend.py)
- [launcher/maintenance.py](file:///M:/Project%20Ouroboros/Development/launcher/maintenance.py)
- [launcher/Pages.cs](file:///M:/Project%20Ouroboros/Development/launcher/Pages.cs)

---

## 1. Deterministic Mod Priority & Conflict Resolution

1. **Priority Ordering (`#1` Highest -> `#N` Lowest):**
   - Catalog entries in `<install>/mods/game/catalog.json` list mods from `#1` (top) to `#N` (bottom).
   - When multiple enabled mods override the same normalized RomFS resource path (case-insensitive comparison on Windows), the lowest index (`#1`) always wins.
2. **Runtime Alignment (`nxrt.ini` <-> `fs_romfs_r6.cpp`):**
   - `sync_runtime_state()` synchronizes `[fs] mods = mods/game/packages`, `[mods] order = <comma-separated IDs highest->lowest>`, `[mods] disabled = <comma-separated disabled IDs>`, and `[nvn] mod_shader_cache = mods/game/shaders/spirv` atomically.
   - `apply_mods()` reverses `[mods] order` internally (`std::reverse`) so lowest-priority layers apply first and highest-priority (`#1`) writes last (last-writer wins) for both loose RomFS files and virtual `.ard` tail entries across all 5 XC3 archives.
3. **Shader Merge Consistency (`mod_converter.py`):**
   - Merged active shaders under `mods/game/shaders/spirv/` are rebuilt atomically from enabled mods in `#1..#N` order (`first writer wins` per `sha1(code)[:16]`), ensuring disabled or removed mods are cleanly pruned without touching base game shader packs.

---

## 2. Launcher Conflict Visibility & Integrity Repair

- **Live Overlap Tracking:** Both `mod_manager.list_mods()` and the WPF `BuildGameModsTab()` compute per-file ownership maps dynamically, surfacing:
  - Total active conflicts in the summary bar.
  - Per-mod conflict badges (`Wins N overlap(s)` vs `Overridden on N file(s)`).
  - Exact conflicting path lists and winning mod labels inside the **Mod Details & Conflicts** inspector.
- **Verification & Repair (`repair_mods`):**
  - Verifies every staged mod directory (plain folder / no reparse points), validates SHA-256 digests of every file under `romfs/`, re-verifies or rebuilds Switch 1 SPIR-V translations (`by-mod/<id>` cache hit if unchanged), automatically quarantines/disables broken packages, and re-syncs `nxrt.ini`.
  - Crucially, `backend.check_installation()` (`Verify installation` and `Repair missing files`) checks immutable core files (`xc3.exe`, `shaders.preload.pack`, base `results.tsv`, `relr.tsv`, `bf3.arh`) completely unaffected by active or inactive RomFS mods.

---

## 3. Privacy-Safe Diagnostics Export

- `backend.export_diagnostics()` appends `redacted_mod_diagnostics(root)` processed through `maintenance.redact()`.
- Recorded diagnostics include:
  - Total / enabled mod counts, per-mod sanitized ID, category, target archives (`bf3`, `dlc01..04`, `loose`), shader translation counts (`converted(158/158)`), health status, active overlap paths, and installed controller prompt profile names.
- Masked / Excluded automatically:
  - User home paths (`C:\Users\<name>` -> `<user-home>`), arbitrary local paths (`M:\...` -> `<local-path>`), download URLs, credentials/tokens, save filenames/contents, and personal Steam IDs.
