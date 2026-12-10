# Mod Support Security Review

**Module Scope:** `launcher/mod_formats.py`, `launcher/mod_manager.py`, `launcher/mod_converter.py`, `launcher/backend.py`, `tools/patch_r6_romfs.py`

---

## Implemented Threat Mitigations

1. **Path Traversal, Drive Roots, UNC, and ADS Blocking:**
   - `split_untrusted_path()` rejects `..`, `.`, leading `/` or `\`, UNC prefixes `\\`, drive letters (`C:`), colons/Alternate Data Streams (`:`), ASCII control characters, Windows reserved characters (`<>:"|?*`), trailing dots/spaces, and Windows DOS device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1–9`, `LPT1–9`).
2. **Symlinks and Windows Reparse Points:**
   - ZIP extraction checks external POSIX attributes `(external_attr >> 16) & 0o170000 == 0o120000` before extracting.
   - Folder scans and staging roots verify `is_plain_path()` (`FILE_ATTRIBUTE_REPARSE_POINT` clear + `lstat()` check) on every directory and file.
   - Runtime C++ `overlay_dir()` and `apply_mods()` reject symlinks via `std::filesystem::symlink_status()`.
3. **Executable / ExeFS Modification Prevention:**
   - Rejects any member inside `exefs/`, `exefs_patches/`, matching `main`, `main.npdm`, `rtld`, `sdk`, `subsdk*`, or carrying `.ips`, `.pchtxt`, `.nso`, `.nro`, `.kip`.
   - Core executables (`xc3.exe`) and verification hashes inside `ouroboros-install.json` remain immutable; RomFS mods cannot alter native code.
4. **Archive Bomb & Resource Exhaustion Bounds:**
   - Enforces `MAX_MOD_ENTRIES = 8192`, `MAX_SINGLE_FILE_BYTES = 512 MiB`, `MAX_TOTAL_EXTRACTED_BYTES = 2 GiB` checked both on entry metadata AND streaming decompression byte counts, `MAX_ARCHIVE_FILE_BYTES = 2 GiB`, and `MAX_PREVIEW_BYTES = 8 MiB`.
5. **Case-Insensitive Duplicate Collisions:**
   - Rejects archives/folders containing multiple normalized resources colliding under case-insensitive NTFS semantics.
6. **Runtime Process Guard & Atomic Staging:**
   - Mutating backend operations enforce `backend.check_idle()` (`CreateToolhelp32Snapshot` blocking changes while `xc3.exe` is running).
   - Staging uses temp directories inside `<install>/mods/game/packages` followed by atomic directory rename and atomic `.tmp -> target` writes for `catalog.json`, `results.tsv`, and `nxrt.ini`.
7. **Privacy Redaction in Diagnostics:**
   - `redacted_mod_diagnostics()` reports IDs, file counts, archive names, shader conversion summaries, and normalized RomFS overlap paths; passed through `maintenance.redact()` so user home directories, drive letters, and sensitive tokens are masked.
