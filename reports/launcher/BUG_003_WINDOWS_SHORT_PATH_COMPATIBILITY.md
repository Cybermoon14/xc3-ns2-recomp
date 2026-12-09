# BUG-003 — Windows 8.3 short-path compatibility

## Confirmed root cause

GitHub Actions `Public Source Verification` run [`48215468663`](https://github.com/Cybermoon14/xc3-ns2-recomp/actions/runs/48215468663) on `6cea6bc07c4df61c300d8e0a4fcd78dfc8273355` reported 4 failures and 14 errors (`Ran 101 tests in 37.055s — FAILED (failures=4, errors=14, skipped=6)`), all raising `qol_update.UpdateError: Unexpected canonical path` at `launcher/qol_update.py:129`.

In the prior implementation, `canonical(path)` normalized input with `Path(os.path.abspath(path))`, checked ancestors with `reject_link()`, and then rejected any path where `path != path.resolve()`. On Windows volumes with 8.3 short filenames enabled (such as `C:\Users\RUNNER~1\AppData\Local\Temp` on GitHub Actions `windows-latest`, `C:\PROGRA~1`, `C:\PROGRA~2\Steam`, or abbreviated Windows user profile folders), `os.path.abspath()` kept the 8.3 alias while `Path.resolve()` expanded it to the long NTFS path, triggering false rejection on symlink-free directories. Local `M:` testing did not expose this because `M:\Project Ouroboros\Temp` had no 8.3 alias.

## Correction and preserved security boundaries

- **Long-path expansion without relaxing containment (`launcher/qol_update.py`):**
  - Rejects UNC/network/device paths (`\\server\share`, `\\?\`, `\\.\`) upfront.
  - Continues checking `reject_link()` across every ancestor down to the target leaf before any filesystem resolution, blocking NTFS junctions and symbolic links even under 8.3 prefixes.
  - Finds the deepest existing directory ancestor, validates any nonexistent trailing segments with `safe_path()`, expands the existing ancestor through Win32 `GetLongPathNameW`, and verifies `_win32_long_path(existing) == existing.resolve()` (rejecting hidden redirection such as `subst` drives or unflagged reparse layers while accepting genuine Windows 8.3 aliases and case differences).
  - Re-validates the resolved path and reconstructs nonexistent children safely.
- **Callers audited:**
  - `launcher/qol_cli.py`: moved `release.canonical(args.root)` inside `try:` so invalid roots emit structured `UpdateError` JSON cleanly.
  - `launcher/package_qol.py`: `author()` resolves input and output paths through `U.canonical()` before recording archive names so 8.3 aliases cannot leak into manifest asset names.
  - `launcher/App.xaml.cs`: `CanonicalBaseDirectory()` expands short paths via `GetLongPathNameW` before computing the GUI single-instance mutex key.
  - Audited `launcher/qol_steam.py`, `launcher/qol_transaction.py`, and `scripts/signing/release_assets.py`.
