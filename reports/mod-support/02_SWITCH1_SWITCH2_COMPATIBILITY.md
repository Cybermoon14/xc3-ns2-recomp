# Phase 2 — Switch 1 to Switch 2 Compatibility Verification

**Target Runtime:** Xenoblade Chronicles 3 Switch 2 Edition v3.0.0 (`main` NSO) + `NXRT v0.3.6` (`Ouroboros R3/R4/R5/R6`)

---

## 1. Why Previous Recompilations Broke Mio and Nia (Issue #4 Root Causes)

Issue #4 observed two distinct symptoms across community attempts with `nia_blade_cosplay.zip` and `mio_nia_blade_outfit_uncensored.zip`:
1. **"Mio's custom outfit is ignored, and the original model remains visible."**
2. **"Nia's custom model loads, but its textures apparently fail to load, resulting in a completely black character model."**

Our binary and disassembly verification established **two independent, concrete root causes**:

### Root Cause 1 — Multi-Archive Placement (`dlc03/bf3_dlc03.ard`)
- `chr/ch/ch31021013.wimdo` and `chr/ch/ch31021013.wismt` (Mio Nia Blade Outfit) are **absent from `bf3.arh/.ard`** and belong exclusively to **`aoc/010074f013263009/romfs/dlc03/bf3_dlc03.arh/.ard`**.
- Additionally, the extracted update content includes an unused `aoc/010074f013263003/romfs/bf3_dlc03.*`, while `main` (`@0x133e0..0x134bc` and `boot.log`) mounts ONLY `aoc/010074f013263009/romfs` and opens `dlc04` down through `dlc01` before `bf3.arh`.
- Any mod loader that overrides only `bf3.ard`, or places DLC overrides under `010074f013263003`, is silently bypassed for Mio while still overriding Nia (`bf3.ard`).

### Root Cause 2 — Embedded Switch 1 Maxwell `NVN1` Shaders (`CONTROL_ID == 1`)
Every Monolith Soft character `.wismt` embeds its own `HCPS`/`SPCH` shader container inside `ST[0]`:

| Asset | `HCPS` Slots | Shader Programs | `CONTROL_ID` | Ctrl Size | Overlap with NS2 `results.tsv` |
|---|---:|---:|---:|---:|---:|
| NS2 Base Nia (`ch03001010.wismt`) | 103 (`0x67`) | 218 | `201` (Switch 2 Ampere NVN2) | `0xd8` | 218 / 218 (100%) |
| **MOD Nia (`ch03001010.wismt`)** | **103 (`0x67`)** | **218** | **`1` (Switch 1 Maxwell NVN1)** | **`0x880`** | **0 / 218 (0%)** |
| NS2 Base Mio (`ch31021013.wismt`) | 23 (`0x17`) | 50 | `201` (Switch 2 Ampere NVN2) | `0xd8` | 50 / 50 (100%) |
| **MOD Mio (`ch31021013.wismt`)** | **23 (`0x17`)** | **50** | **`1` (Switch 1 Maxwell NVN1)** | **`0x880`** | **0 / 50 (0%)** |

#### Runtime Effect of Missing Shaders
- In `NXRT`'s `api_program.cpp`, `nvnProgramSetShaders()` hashes each stage via `ShaderCache::find(code, control)`. When ANY stage is absent from the offline SPIR-V cache (`shaders.preload.pack` / `results.tsv`), `p->linked` stays `false`.
- Without Ouroboros's R4 program-binding draw guard, binding an unlinked shader leaves the fragment/pipeline stage unbound (rendering **solid black geometry** — matching Issue #4's Nia symptom). With Ouroboros's R4 draw guard (`patch_r3_graphics_recovery.py`), unlinked draws are skipped completely (model disappears).

---

## 2. Empirical `DRSM rev=0x0f` Disassembly Check (`main` NSO)

To determine whether XC3 Switch 2 v3.0.0's own engine still supports Switch 1 `DRSM rev=0x0f` inline texture layout (`ST[1..N]` + `LBIM`), we disassembled all bit-6 checks on `DRSM+0x14` inside `M:\Nova pasta\game-input\prepared\exefs\main`:

- **`0x00fd6470..0x00fd6548`:** Loads `w9 = [x21, #4]` (`DRSM+0x14`) and tests bit 6 (`tbnz w9, #6, #0xfd6518`):
  - When bit 6 = `1` (`rev=0x67`, Switch 2): sets state flag `0x400` (`[x19, #0x80]`) and reads external Switch 2 `chr/tex/nx/{m,h}/` indices (`[x21, #0x44]`).
  - When bit 6 = `0` (`rev=0x0f`, Switch 1): keeps bit 10 clear and cleanly populates `[x19, #0x7a]` (`mid_tex` stream index) and `[x19, #0x7c]` (high-res inline stream limit) via `@0x00fd6538..0x00fd6548`.
- **`0x00fd7ee4..0x00fd7fd0`:** Resident/streamed texture fulfillment branches cleanly between bit 10 (external Switch 2 `.wismt`) and bits 6–7 (`rev=0x0f` inline `.wismt` texture slices).
- **Texture Pixel Formats (`LBIM`):** Observed `MOD Nia` (`48` footers) and `MOD Mio` (`16` footers) use standard Tegra block-linear BC1 (`66`), BC4 (`73`), BC5 (`75`), BC7 (`77`), version `0x2711`, which matches `NXRT`'s existing `gob_switch1=1` texture swizzle path in `nxrt.ini`.

**Conclusion:** Switch 2 XC3 v3.0.0 retains full engine support for `DRSM rev=0x0f` inline texture streaming once the Switch 1 `NVN1` shaders embedded inside `ST[0]` (`HCPS`) are offline-translated into Vulkan SPIR-V! *(Optional Switch 1 → Switch 2 `.wismt` container preservation with extracted offline SPIR-V shaders avoids lossy texture re-swizzling or fragile structural rewriting while preserving 100% of custom mesh/material shaders.)*

---

## 3. Offline `spirv_harness.exe` Translation Proof (`NVN1` -> Vulkan 1.3 SPIR-V)

Using `NXRT`'s `read_control()` offsets (`nvn_shaders.cpp` L137–144: `program_size=+0x6f8`, `const_size=+0x6fc`, `const_offset=+0x700`, `code_size=+0x704`, `program_start=+0x708`, `stage=+0x714`, `ctrl_size=0x880`), we extracted all `268` NVN1 shader entries (`189` distinct `sha1(code)[:16]` hashes: `92` vertex, `97` fragment) from `MOD Nia` and `MOD Mio` and translated them using the bundled portable toolchain:

```text
spirv_harness.exe --batch <dir> --out <out> --jobs 4 --spirv-val <portable>\spirv-val.exe
```

- **Elapsed Time:** `6 s`
- **Total Distinct NVN1 Blocks:** `189` (`92` vertex, `97` fragment)
- **Translated & `spirv-val --target-env vulkan1.3` Validated:** **`189 / 189` (`100% ok`, `0` invalid, `0` exceptions, `0` timeouts)**
- **Runtime Cache Integration:** Because `NXRT`'s `ShaderControl read_control()` (`nvn_shaders.cpp` L112–145) *already* decodes `NVN1` control headers natively, adding secondary read-only `[nvn] mod_shader_cache` lookup to `ShaderCache::open()` / `read_spv()` / `find()` enables Switch 1 custom shaders inside `MOD Nia`, `MOD Mio`, and future Switch 1 XC3 mods to load, reflect (`results.tsv`), and bind at full native speed without altering the immutable base `shaders.preload.pack`.
