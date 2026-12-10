# Phase 0 — Save Pipeline Architecture Audit

**Branch:** `feature/general-romfs-mod-support` (`M:\Project Ouroboros\Development`)  
**Target Runtime:** Xenoblade Chronicles 3 Switch 2 Edition v3.0.0 (`040074F013262001`) + `NXRT v0.3.6`  
**Audit Date:** 2026-12-10  

---

## 1. Audited Components Across the Complete Save Stack

| Layer | Component | Audited Behavior |
|---|---|---|
| **WPF UI** | [launcher/Pages.cs](file:///M:/Project%20Ouroboros/Development/launcher/Pages.cs) (`BuildSaves`) | Previously offered folder-only picker (`SelectDirectory`), lacked archive `.zip/.rar/.7z` support, lacked import preview/format inspection/root selector/account target selector, and enumerated all `*.sav` recursively under `save/` indiscriminately (including unrecognized loose files outside `save/account/<uid>/`). |
| **Backend CLI** | [launcher/backend.py](file:///M:/Project%20Ouroboros/Development/launcher/backend.py) | Exposed `saves` subcommand forwarding `"list"`, `"backup"`, `"export"`, `"import"`, `"restore"` directly to `maintenance.manage_saves()`. |
| **Legacy Maintenance** | [launcher/maintenance.py](file:///M:/Project%20Ouroboros/Development/launcher/maintenance.py) (`save_files`, `copy_saves`, `manage_saves`, `redact`) | Strictly required `<src>/account/<32-hex>/`, matched only `bf3game\d{2}\.(sav\|tmb)` (excluding `bf3game00a.sav/.tmb`), preserved foreign 32-hex UID folders blindly, and `redact()` did not strip 32-hex account identifiers. |
| **NXRT Account Service** | `nxrt/.../services/acc.cpp` & `common.cpp` | Serves **one** local user: `profile().user_uid_hi` / `user_uid_lo`, configured via `nxrt.ini` `[account] uid`, defaulting to `0100000000000000726573757472786e` (`user_uid_hi = 1`, `user_uid_lo = 0x6e78727475736572`, `"nxrtuser"`). |
| **NXRT Save Mount** | `nxrt/.../services/fs.cpp` & `services/fs_volume.cpp` | Maps `SaveDataType::Account` (`type == 1`) exclusively to `<save_dir>/account/<32-hex-uid>/` paired with `<save_dir>/account/<32-hex-uid>.meta` (`save_exists()` checks both directory and `.meta`). Uses copy-on-write `.work.<pid>` + `.journal.<pid>` with atomic commit and automatic `save_backups` snapshots (`backed_up`: `account/` tree). |
| **First-Boot Probe** | [runtime/first_boot/boot.cpp](file:///M:/Project%20Ouroboros/Development/runtime/first_boot/boot.cpp) | `trace_open_file()` capped general `OpenFile` logs after `100` calls, cutting off or obscuring `save:/` open/read diagnostics once RomFS boot opens exceeded 100 files. |

---

## 2. Observed Runtime Traces (`sandbox\boot.log`)

Before our fixes, running `xc3.exe` against the isolated `sandbox` (where `save.rar` had been extracted so `.sav`/`.tmb` files resided directly inside `sandbox\save\` next to an empty `save\account\0100000000000000726573757472786e\`) logged:

```text
[  0.435284 I t30280 -] fs: fsp-srv: RomFS from 'M:\Nova pasta\game-input\prepared\content\aoc/010074f013263009/romfs', save data in 'M:\Project Ouroboros\Builds\mod-support-candidate\sandbox\save'
[  0.439341 I t30280 -] ouroboros: application display version='3.0.0' save owner=0x010074f013262000
[ 20.145568 I t30280 xc3 main] fs: OpenSaveDataFileSystem account/0100000000000000726573757472786e: creating the account save data of the starting user
[ 20.149060 I t30280 xc3 main] fs: save data created: account/0100000000000000726573757472786e (20971520 bytes, journal 10485760)
[ 21.859096 I t30280 xc3 main] ouroboros: OpenFile 'save:/bf3game00a.sav' mode=0x1 caller=0x710144a9a0
[ 21.859326 I t30280 xc3 main] ouroboros: OpenFile 'save:/bf3game00a.sav' result=0x202
[ 21.861438 I t30280 xc3 main] ouroboros: OpenFile 'save:/bf3game01.sav' mode=0x1 caller=0x710144a9a0
[ 21.861481 I t30280 xc3 main] ouroboros: OpenFile 'save:/bf3game01.sav' result=0x202
```

Every `OpenFile 'save:/bf3game*.sav'` call failed with Horizon OS result `0x202` (`ResultPathNotFound`) because the `.sav` files were not inside `account\0100000000000000726573757472786e`.
