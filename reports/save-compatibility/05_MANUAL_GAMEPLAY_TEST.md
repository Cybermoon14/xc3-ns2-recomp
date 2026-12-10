# Phase 5 — Isolated Test Launcher & Manual Gameplay Acceptance Guide

**Isolated Launcher Path:** [M:\Project Ouroboros\Builds\mod-support-candidate\launcher\xc3-launcher.exe](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/launcher/xc3-launcher.exe)  
**Isolated Native Executable:** [M:\Project Ouroboros\Builds\mod-support-candidate\link\native\xc3.exe](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/link/native/xc3.exe) (`181,160,448` B, SHA-256 `e3ac0a4115be849370d1f663785b1c31792d2b966688592b24842dc082db6acb`)  
**Updated Launcher Digest:** `318,464` B, SHA-256 `faecfad1aef7111fb14bc1b4143139499859e1f7bc03e5b4e4e80e1518ca9738`  
**Production Installation (`M:\Nova pasta`):** Untouched (`mods/game` absent, original saves untouched)

---

## 1. Pre-Staged Completed Save & Reference Mods in Isolated Sandbox

The completed Switch 1 `v1.3.0` / DLC Wave 3 save (`100% XBC3 Save (V1.3.0 03-10-23).zip`) has been imported cleanly via `backend.py save-import` into the active runtime account of [sandbox](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/sandbox):

- **Target Account Directory:** `sandbox\save\account\0100000000000000726573757472786e` (`.meta` present: `191` bytes, `20 MiB` quota / `10 MiB` journal)
- **Imported Files (`11` total):**
  - `bf3game00a.sav` + `bf3game00a.tmb` (`Auto-Save Slot`, Save `v9`)
  - `bf3game01.sav`–`bf3game04.sav` + `bf3game01.tmb`–`bf3game04.tmb` (`Save v9`, `1,863,680` B each)
  - `bf3system00.sav` (`System Settings & Global Data`, `2,208` B)
- **Pre-Staged Mods (Active):**
  - `#1` `mio_nia_blade_outfit_uncensored` (`dlc03`, `47/47` NVN1 SPIR-V)
  - `#2` `nia_blade_cosplay` (`bf3`, `158/158` NVN1 SPIR-V)
  - Merged mod shader cache: `189` unique SPIR-V modules (`mods/game/shaders/spirv`)
- **Preserved Original Archives (Unmodified):**
  - `C:\Users\User\Downloads\100% XBC3 Save (V1.3.0 03-10-23).zip` (SHA-256 `323678019a8e282c46b7f54106a121bb2d64e941cc72d81b9e6b6d2ad1c68e05`)
  - `M:\Project Ouroboros\Builds\mod-support-candidate\sandbox\save.rar` (SHA-256 `35542bfc49bc972890ee10b77fc0d69a792909d729c696b27cb364bc83c0df57`; prior loose root files archived under `sandbox\save-backups\prior-loose-root-v4`)

---

## 2. Manual Gameplay Acceptance Checklist (Pending Owner Execution)

Because `xc3.exe` was **not** launched automatically for gameplay, confirm the following in-game:

1. Open [xc3-launcher.exe](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/launcher/xc3-launcher.exe).
2. On the **Saves** page, confirm all `6` `.sav` entries (`bf3game00a`, `bf3game01..04`, `bf3system00`) and thumbnails show `Active Account` and `Save v9 · NS1 v1.3.0 / DLC3 (Auto-migrates)`.
3. Click **Play** to launch `xc3.exe`.
4. Confirm the title screen enables **Continue** and **Load Game** (rather than showing only New Game and Options).
5. Load a slot and confirm:
   - Native v9 → v11 save migration preserves progression, outfits, and DLC Wave 3 access.
   - **Mio** (`ch31021013`) and **Nia** (`ch03001010`) render cleanly with their custom modded outfits/textures/shaders.
   - Saving inside the game creates/updates a slot and reloads cleanly on restart.
6. Optionally test importing [save.rar](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/sandbox/save.rar) (`Save v4`) directly through the launcher **Saves → Import Save (.zip / .rar / .7z)** UI to verify automatic backup + `v4 → v11` migration end-to-end.
