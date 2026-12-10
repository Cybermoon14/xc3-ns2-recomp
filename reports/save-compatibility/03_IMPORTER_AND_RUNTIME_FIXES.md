# Phase 3 — Universal Save Importer, Account Mapping & Runtime Diagnostics

**Modified / Added Files:**
- [launcher/save_manager.py](file:///M:/Project%20Ouroboros/Development/launcher/save_manager.py) *(new)*
- [launcher/maintenance.py](file:///M:/Project%20Ouroboros/Development/launcher/maintenance.py)
- [launcher/backend.py](file:///M:/Project%20Ouroboros/Development/launcher/backend.py)
- [launcher/Pages.cs](file:///M:/Project%20Ouroboros/Development/launcher/Pages.cs) (`BuildSaves`)
- [runtime/first_boot/boot.cpp](file:///M:/Project%20Ouroboros/Development/runtime/first_boot/boot.cpp)
- [localization/en-US.json](file:///M:/Project%20Ouroboros/Development/localization/en-US.json), [pt-BR.json](file:///M:/Project%20Ouroboros/Development/localization/pt-BR.json), [es-ES.json](file:///M:/Project%20Ouroboros/Development/localization/es-ES.json), [ja-JP.json](file:///M:/Project%20Ouroboros/Development/localization/ja-JP.json), [zh-CN.json](file:///M:/Project%20Ouroboros/Development/localization/zh-CN.json)

---

## 1. Universal Untrusted Save Discovery & Validation ([launcher/save_manager.py](file:///M:/Project%20Ouroboros/Development/launcher/save_manager.py))

1. **Supported Input Formats:**
   - Plain extracted folders, `.zip` (Python `zipfile` bounded streaming), `.rar` and `.7z` (list-before-extract validation via `tar.exe` / `bsdtar 3.8.9` with `7z.exe` fallback and reparse/symlink re-verification).
   - Untrusted path & security guards: blocks `..` traversal, leading `/`, UNC paths, drives, ADS `:streams`, Windows reserved DOS names, symlinks/reparse points (`plain()`), POSIX symlink ZIP attrs (`0o120000`), executable payloads (`.exe`, `.dll`, `.bat`, `.ps1`, `.nso`, `.nro`, `.kip`, `.ips`, `.pchtxt`), PE/ELF disguised headers (`MZ`/`ELF`), duplicate case-insensitive entries, and decompression bombs (`MAX_ARCHIVE_BYTES = 128 MiB`, `MAX_EXTRACTED_BYTES = 96 MiB`, `MAX_ARCHIVE_ENTRIES = 512`, `MAX_SINGLE_SAVE_BYTES = 16 MiB`).
2. **Layout Normalization & Autosave Support:**
   - Recognizes `bf3game\d{2}[a-z]?\.(sav|tmb)` (`bf3game00a.sav/.tmb` autosave + `bf3game01..99`) and `bf3system\d{2}\.sav`.
   - Discovers `flat`, `nested-wrapper`, `root-with-empty-account` (ignoring empty `account/<uid>` directories when saves live in the parent root, as in `save.rar`), `account-mapped`, and `emulator-account-tree` roots, enumerating multiple roots separately when present.
3. **Binary Inspection (`inspect_save_binary`):**
   - Validates `bf3game*.sav` magic `0xB368FA6A` and versions `4` (`0x192000`), `6` (`0x1BE000`), `9`/`10` (`0x1C7000`), `11` (`0x1C7000..0x1C8000`), `bf3system00.sav` magic `0xE6AB6074`, and `172,800`-byte `.tmb` thumbnails, rejecting empty (`0`-byte), truncated, or corrupted payloads.
4. **Runtime Account Mapping, Atomic Swap & Rollback (`import_saves`):**
   - Resolves active runtime UID from `nxrt.ini` `[account] uid`, defaulting to `0100000000000000726573757472786e` (`DEFAULT_RUNTIME_UID`).
   - Automatically backs up existing saves under `save-backups/<timestamp>-<hex>/`, stages normalized lowercase files in `.staging-<hex>/`, checks staged SHA-256 digests, atomically swaps files into `save/account/<target_uid>/` with automatic rollback on any failure, and synthesizes `<target_uid>.meta` (`size=20971520`, `journal=10485760`, `owner=10074f013262000`) ONLY when absent.

---

## 2. Backend CLI, Redaction & WPF Saves Redesign

- **[backend.py](file:///M:/Project%20Ouroboros/Development/launcher/backend.py):** Added `save-inspect`, `save-import`, `save-list`, and `save-restore` commands (`check_idle()` enforced on all mutations) plus `redacted_save_diagnostics()` appended inside `export_diagnostics()`.
- **[maintenance.py](file:///M:/Project%20Ouroboros/Development/launcher/maintenance.py):** Updated `SAVE` regex for autosaves, aligned `save_files()` / `manage_saves()` with `save_manager` while keeping legacy unit-test compatibility, and extended `redact()` to scrub Windows `\Users\<name>` paths and 32-hex account UIDs (`account/<account-uid>`, `<account-uid>.meta`, `uid=<account-uid>`).
- **[Pages.cs](file:///M:/Project%20Ouroboros/Development/launcher/Pages.cs) & Localization (`505` Keys / 5 Locales):**
  - Added archive import (`*.zip;*.rar;*.7z`), folder import, drag-and-drop support, pre-import preview card with format/version badges, multi-root & destination account selectors, orphaned root-save detection banner (`Inspect & Map Root Saves`), and per-slot header/account status badges (`Save v9 · NS1 v1.3.0 / DLC3 (Auto-migrates)`).

---

## 3. Targeted Native Runtime Save Trace ([runtime/first_boot/boot.cpp](file:///M:/Project%20Ouroboros/Development/runtime/first_boot/boot.cpp))

- Added dedicated `save:` tracing (`traced_save_files < 128`, unaffected by the `100`-file general RomFS cap) logging the active `[fs] save_dir` + `[account]` UID directory/meta presence once per boot and recording `OpenSaveFile 'save:/...' mode=... result=0x... host_size=... resolved='account/<uid>/<rel>'` on every save open/check.
- Rebuilt incrementally via Ninja (`boot.cpp.obj` + link `xc3.exe`, leaving lifted CPU modules and base shader packs untouched).
