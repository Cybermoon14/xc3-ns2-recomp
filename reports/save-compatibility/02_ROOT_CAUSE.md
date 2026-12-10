# Phase 2 — Confirmed Root Causes ("New Game Only" Symptom)

Both reference save archives failed for **directory/account-mapping and importer-discovery reasons**, NOT binary format incompatibility:

---

## 1. Why `100% XBC3 Save (V1.3.0 03-10-23).zip` Failed to Import in Launcher

1. **Folder-only UI:** [Pages.cs](file:///M:/Project%20Ouroboros/Development/launcher/Pages.cs) `BuildSaves()` previously invoked `SelectDirectory()` only and could not open `.zip`, `.rar`, or `.7z` archives.
2. **Rigid Account Folder Assumption:** [maintenance.py](file:///M:/Project%20Ouroboros/Development/launcher/maintenance.py) `save_files()` required `<selected>/account/<32-hex-uid>/`, rejecting flat saves inside nested wrapper directories (`Xenoblade Chronicles 3/100 percent save file, DLC Wave 3/`).
3. **Autosave Regex Exclusion:** Legacy regex `bf3(?:game\d{2}\.(?:sav|tmb)|system\d{2}\.sav)` failed to match `bf3game00a.sav` and `bf3game00a.tmb` due to the trailing `a` autosave suffix.

---

## 2. Why `save.rar` Showed Only "New Game" and "Options" After Extraction

1. **Wrong Target Directory vs. NXRT Virtual Save Root:**
   - As observed in `M:\Project Ouroboros\Builds\mod-support-candidate\sandbox\boot.log`, `NXRT` opens `SaveDataType::Account` for the configured single local user (`0100000000000000726573757472786e` — ASCII `"nxrtuser"` paired with `hi = 1`), mapping `save:/` exclusively to:
     `sandbox\save\account\0100000000000000726573757472786e\`
   - Inside `save.rar`, `bf3game00a.sav`, `bf3game01.sav`, `bf3game02.sav`, and `bf3system00.sav` sat directly in `save/`, while `save/account/0100000000000000726573757472786e/` was **empty**.
   - Every lookup by `main` (`OpenFile 'save:/bf3game00a.sav'`, `bf3game01.sav`, etc.) therefore returned Horizon OS `0x202` (`ResultPathNotFound`), causing the title screen to treat the account as having zero saves (`New Game` / `Options` only).
2. **Foreign Account UID Copying Bug:**
   - Even for emulator exports containing `nand/user/save/.../<32-hex-uid>/`, legacy `copy_saves()` preserved the foreign `<32-hex-uid>` directory instead of mapping imported files to NXRT's active runtime account UID.

---

## 3. Resolution Summary

Fixing save discovery (flat, nested wrapper, root-with-empty-account, `.zip`/`.rar`/`.7z`, `bf3game\d{2}[a-z]?` autosave support) and mapping validated saves atomically into `<install>/save/account/<active_uid>/` (ensuring `<active_uid>.meta` is present) enables Xenoblade Chronicles 3 Switch 2 Edition v3.0.0's own native in-memory migrators (`v4`/`v6`/`v9`/`v10` -> `v11`) to load imported saves cleanly.
