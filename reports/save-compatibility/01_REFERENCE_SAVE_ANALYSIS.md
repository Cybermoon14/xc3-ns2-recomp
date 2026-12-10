# Phase 1 — Reference Save Archives & Switch 2 Native Migration Analysis

**Switch 2 Target Executable Audited:** `M:\Nova pasta\game-input\prepared\exefs\main` (`NSO0`, v3.0.0, `040074F013262001`)  
**Tooling Used:** Portable Python `lz4.block`, `capstone`, and read-only binary inspection (`tar.exe` / `zipfile`)  

---

## 1. Preserved Reference Save Archives

Both user-supplied archives remain completely unmodified on disk with verified digests:

| Archive | Location | Size (Bytes) | SHA-256 |
|---|---|---:|---|
| `100% XBC3 Save (V1.3.0 03-10-23).zip` | `C:\Users\User\Downloads\100% XBC3 Save (V1.3.0 03-10-23).zip` | `1,337,694` | `323678019a8e282c46b7f54106a121bb2d64e941cc72d81b9e6b6d2ad1c68e05` |
| `save.rar` | `M:\Project Ouroboros\Builds\mod-support-candidate\sandbox\save.rar` | `323,885` | `35542bfc49bc972890ee10b77fc0d69a792909d729c696b27cb364bc83c0df57` |

### Archive A — `100% XBC3 Save (V1.3.0 03-10-23).zip`
- **Archive Tree Layout:** Nested wrapper directories (`Xenoblade Chronicles 3/100 percent save file, DLC Wave 3/`) with flat `.sav` / `.tmb` members and no `account/` subdirectory.
- **Contents (`11` save files, `10,184,608` bytes total — within NXRT `20,971,520`-byte account quota):**
  - `bf3game00a.sav` (autosave) & `bf3game01.sav`–`bf3game04.sav`: `1,863,680` bytes (`0x1c7000`) each.
  - `bf3game00a.tmb` & `bf3game01.tmb`–`bf3game04.tmb`: `172,800` bytes (`0x2a300`) each.
  - `bf3system00.sav`: `2,208` bytes (`0x8a0`).
- **Observed Header Values:**
  - `bf3game*.sav` `+0x00`: magic `0xB368FA6A` (LE `6a fa 68 b3`), `+0x04`: format version **`9`** (`v1.3.0` / DLC Wave 3).
  - `bf3system00.sav` `+0x00`: magic `0xE6AB6074`, `+0x04`: version `2`, `+0x08`: `13` (`0x0d`).

### Archive B — `save.rar`
- **Archive Tree Layout (`root-with-empty-account`):**
  - Progress files reside directly under `save/` with timestamps `Aug 9–10, 2022`:
    - `save/bf3game00a.sav`, `bf3game01.sav`, `bf3game02.sav`: `1,646,592` bytes (`0x192000`) each.
    - `save/bf3game00a.tmb`, `bf3game01.tmb`, `bf3game02.tmb`: `172,800` bytes each.
    - `save/bf3system00.sav`: `2,208` bytes (`0x8a0`).
  - Alongside an empty NXRT runtime folder `save/account/0100000000000000726573757472786e/` + `.meta` + empty `.work.39052/` directory.
- **Observed Header Values:**
  - `bf3game*.sav` `+0x00`: magic `0xB368FA6A`, `+0x04`: format version **`4`** (`0x192000` bytes — Switch 1 launch era `v1.0.x–v1.1.x`, matching the August 2022 file timestamps).
  - `bf3system00.sav` `+0x00`: magic `0xE6AB6074`, `+0x04`: version `2`, `+0x08`: `13`.

---

## 2. Disassembly Proof of Native Cross-Version Migration in Switch 2 `main` (v3.0.0)

Decompressing `M:\Nova pasta\game-input\prepared\exefs\main` (`NSO0` `.text = 0x1494790`) and disassembling the save manager vtable methods (`0x1a32f10..0x1a32f50`) around `bf3game%02d` (`0x35fc40`) and `bf3system%02d` (`0x3600fc`) proved that **Switch 2 v3.0.0 already implements complete native in-memory save migration**, removing any need for a custom binary save converter:

1. **Slot Validation (`0x360250`, vtable `+0x48`):**
   - For `bf3system00.sav` (`type == 1`): checks `magic == 0xE6AB6074` (`0x360270..0x36027c`) and `version == 2` (`0x360280..0x360288`). Both v1.0/v1.1 and v1.3.0 system saves satisfy this check identically.
   - For `bf3game*.sav` (`type == 2`): checks `magic == 0xB368FA6A` (`0x360294..0x3602a0`) and `version == 0x0b` (`11`, Switch 2 native version) at `0x3602a8`. If `version != 11`, `0x35ffac` triggers `vtable + 0x50` (`0x3602e0`) and re-validates!
2. **In-Memory Migrator Dispatch (`0x3602e0`, vtable `+0x50`):**
   - Allocates a `0x1c7000`-byte migration workspace and dispatches cleanly by on-disk version `[x8 + 4]`:
     - **`version == 4` (`0x360324`):** Copies `0x192000` (`1,646,592`) bytes -> executes migrator **`0x358720`** (upgrading **`save.rar`** directly to v11).
     - **`version == 6` (`0x36032c`):** Copies `0x1be000` (`1,826,816`) bytes -> executes migrator **`0x359220`**.
     - **`version == 9` (`0x36037c`):** Copies `0x1c7000` (`1,863,680`) bytes -> executes migrator **`0x35a280`** (upgrading **`100% XBC3 Save (V1.3.0 03-10-23).zip`** directly to v11).
     - **`version == 10` (`0x360384`):** Copies `0x1c7000` bytes -> executes migrator **`0x35b300`**.
3. **DLC Content Verification:**
   - `M:\Nova pasta` serves `aoc/010074f013263009/romfs` (`Boot.log`: `OpenFile 'aoc9:/dlcver.bin' -> 0x0`) including `dlc01` through `dlc04`, satisfying Wave 3 saves (`100% XBC3 Save`) without content gaps.
