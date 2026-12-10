# Phase 2A — Xenoblade Chronicles 3 Resource & Reference Mod Format Analysis

**Program ID:** `040074F013262001` (Switch 2 Edition v3.0.0)  
**Primary Content Mount:** `aoc/010074f013263009/romfs`

---

## 1. Archive & RomFS Container Topology (`arh1` + `.ard`)

XC3 v3.0.0 distributes its RomFS across **five indexed archive pairs** plus loose stream files (`sound/*.pck`, `movie/*.webm`, etc.) inside `aoc/010074f013263009/romfs/`:

| Archive Pair | Slot Capacity | Named Entries | Notable Contents |
|---|---:|---:|---|
| `bf3.arh` / `bf3.ard` | 158,208 | 83,592 | Base game models (`chr/ch/ch03001010.*`), textures (`chr/tex/nx/{m,h}/`), UI (`.wilay`), scripts, maps, base shaders |
| `dlc01/bf3_dlc01.arh` / `.ard` | 512 | 92 | DLC Wave 1 assets & UI |
| `dlc02/bf3_dlc02.arh` / `.ard` | 3,072 | 911 | DLC Wave 2 assets & UI |
| `dlc03/bf3_dlc03.arh` / `.ard` | 3,072 | 916 | DLC Wave 3 assets including **Mio outfit (`chr/ch/ch31021013.wimdo`, `chr/ch/ch31021013.wismt`)** |
| `dlc04/bf3_dlc04.arh` / `.ard` | 18,688 | 8,167 | Future Redeemed DLC Wave 4 assets |

### Observed `arh1` Entry & Compression Formats
- Header magic `arh1`, version `1`, followed by obfuscated path string blob (`xor = (key1 - key2) ^ 0xF3F35353`), trie node pairs, and 24-byte `ARH_ENTRY` records (`<QQIII`: `offset`, `size`, `compressed_flag_or_size` / `decoded_size`, `flags`, `index`).
- Entries with `flags == 0` hold raw uncompressed bytes directly inside `.ard`.
- Entries with `flags & 2` store an **`xbc1` container**:
  - Switch 1 (`xbc1` version `1`): `0x30`-byte header (`xbc1`, `ver=1`, `dec_sz`, `comp_sz`, `crc32_or_hash`, internal chunk name) + **zlib (`0x78...`)** compressed payload.
  - Switch 2 v3.0.0 (`xbc1` version `3`): `0x30`-byte header + **Zstandard (`0x28b52ffd`)** compressed payload.

---

## 2. Reference Community Mod Archives

Both locally supplied archives (`C:\Users\User\Downloads\`) were verified read-only:

### Test Case A — Nia Blade Cosplay
- **Archive:** `nia_blade_cosplay.zip`
- **Size:** `10,270,328` bytes
- **SHA-256:** `4b1d899c72e8acb20ca29fc8140854d3d5f0472b687fb669112c4dc1b2808dc1`
- **Observed ZIP Members:**
  - `Nia blade cosplay/Screenshot_20260502_173154.png` — `501,661` B (preview image)
  - `Nia blade cosplay/romfs/chr/ch/ch03001010.wimdo` — `102,920` B (original NS2 inside `bf3.ard`: `111,576` B uncompressed — **size differs: -8,656 B**)
  - `Nia blade cosplay/romfs/chr/ch/ch03001010.chr` — `34,816` B (matches original NS2 uncompressed size `34,816` B; animation/skeleton container)
  - `Nia blade cosplay/romfs/chr/ch/ch03001010.wismt` — `9,856,368` B (original NS2 inside `bf3.ard`: `1,626,176` B — **size differs: +8,230,192 B** due to Switch 1 inline textures!)
- **Executable / Patch Files:** None (`exefs` absent).

### Test Case B — Mio Nia Blade Outfit (Uncensored)
- **Archive:** `mio_nia_blade_outfit_uncensored.zip`
- **Size:** `9,768,336` bytes
- **SHA-256:** `1be9a5dde3bd3544e6b71f478d8ceb4367f0acded9b162260e876a68accfd862`
- **Observed ZIP Members:**
  - `Mio Nia blade outfit uncensored/Screenshot_20260426_175610.png` — `437,492` B (preview image)
  - `Mio Nia blade outfit uncensored/Screenshot_20260426_175602.png` — `426,189` B (preview image)
  - `Mio Nia blade outfit uncensored/romfs/chr/ch/ch31021013.wimdo` — `39,896` B (original NS2 inside `dlc03/bf3_dlc03.ard`: `42,696` B uncompressed — **size differs: -2,800 B**)
  - `Mio Nia blade outfit uncensored/romfs/chr/ch/ch31021013.wismt` — `8,997,584` B (original NS2 inside `dlc03/bf3_dlc03.ard`: `474,208` B — **size differs: +8,523,376 B** due to Switch 1 inline textures!)
- **Executable / Patch Files:** None (`exefs` absent).

### Implication for Overlay Packaging
Both mods replace entries inside ARH/ARD archives whose **uncompressed and compressed sizes differ dramatically** from the original entries. Therefore, overlay construction MUST support arbitrary payload lengths via virtual `.ard` tail appending (`fs_romfs.cpp` `TailSlice::RawFile` for uncompressed entries `flags=0` and `TailSlice::StoredXbc1` with valid CRC/length or uncompressed `flags=0` fallback for `flags & 2` entries), never assuming in-place size parity.

---

## 3. Binary Structure of `.wimdo` (`MXMD`) and `.wismt` (`DRSM`)

### `.wimdo` (`MXMD` Model Descriptor)
- Magic: `MXMD` (`0x4d584d44`), version `0x2780` (`10112`) on BOTH Switch 1 mods and Switch 2 v3.0.0 base files.
- Header pointers inspected:
  - `ch03001010.wimdo` (MOD Nia vs NS2 Nia): Section table offsets scale proportionally (`0x8790` / `0x18270` / `0x1769c` vs `0xac00` / `0x1a440` / `0x19b0c`), structural `MXMD` version `0x2780` is identical.
  - `ch31021013.wimdo` (MOD Mio vs NS2 Mio): `MXMD` version `0x2780` identical; section offsets reflect modified mesh/material counts (`0x56f0` / `0x9100` vs `0x62d0` / `0x9bf0`).

### `.wismt` (`DRSM` Stream Resource Container)
Both Switch 1 and Switch 2 use `DRSM` (`ver = 0x2711`), followed by **`xbc1`** zlib chunks (`ver=1` inside MOD `.wismt`):
- **`DRSM+0x14` (`rev`):**
  - Switch 1 mods: `rev = 0x0f` (bit 6 clear: inline streamed textures packed directly inside `ST[1..N]` of the same `.wismt` file).
  - Switch 2 base files: `rev = 0x67` (bit 6 set: only vertex/morph/shader `ST[0]` lives in `.wismt`; textures live externally in `chr/tex/nx/m/<id>.wismt` and `chr/tex/nx/h/<id>.wismt`).
- **Stream Chunk 0 (`ST[0]`):** Decompresses to vertex/index geometry + **`HCPS` (`SPCH` little-endian magic `0x53504348`)** embedded shader container:
  - `MOD Nia`: `ST[0]` = `0x41a000` bytes, `HCPS` @ `0x298000`, containing `218` NVN shader programs (`hdr[3]=0x67` = 103 shader slots, `ctrl_bytes = 0x73d00 = 218 * 0x880`).
  - `MOD Mio`: `ST[0]` = `0x17f000` bytes, `HCPS` @ `0x125000`, containing `50` NVN shader programs (`hdr[3]=0x17` = 23 shader slots, `ctrl_bytes = 0x1a900 = 50 * 0x880`).
- **Texture Chunks (`ST[1..N]` in Switch 1 mods):**
  - `ST[1]` holds `mid_tex` (`0x55d000` bytes in Nia with `48` `LBIM` footers; `0x372000` bytes in Mio with `16` `LBIM` footers).
  - Remaining chunks `ST[2..49]` (Nia) / `ST[2..17]` (Mio) hold high-res base mip surfaces (`BC1=66`, `BC4=73`, `BC5=75`, `BC7=77`, `LBIM` version `0x2711`).
