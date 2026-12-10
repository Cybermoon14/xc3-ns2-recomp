# Phase 1 — Universal XC3 Multi-Archive RomFS Overlay & Shader Cache Extensions

**Modified / Added Files:**
- [tools/patch_r6_romfs.py](file:///M:/Project%20Ouroboros/Development/tools/patch_r6_romfs.py)
- [tools/patch_nvn_shaders.py](file:///M:/Project%20Ouroboros/Development/tools/patch_nvn_shaders.py)
- [runtime/windows_native/CMakeLists.txt](file:///M:/Project%20Ouroboros/Development/runtime/windows_native/CMakeLists.txt)

---

## 1. Multi-Archive XC3 Virtualization (`fs_romfs_r6.cpp`)

Upstream `NXRT` `fs_romfs.cpp` previously patched only `/bf2.arh` + `/bf2.ard` and skipped controller prompt overlays whenever `is_blob` was already set. Our updated `tools/patch_r6_romfs.py` transforms `fs_romfs.cpp` into `fs_romfs_r6.cpp` with:

1. **Five-Archive XC3 Spec Table:** Iterates `/bf3.arh+.ard`, `/dlc01/bf3_dlc01.arh+.ard`, `/dlc02/bf3_dlc02.arh+.ard`, `/dlc03/bf3_dlc03.arh+.ard`, and `/dlc04/bf3_dlc04.arh+.ard` (plus `/bf2.arh+.ard` if present in synthetic fixtures). Each archive maintains its own independent virtual `ArchiveTailLayout` and mutated `arh` buffer (`L.blobs`).
2. **Co-Existent Controller Prompts + Game Mods:** Removes the mutual exclusion when both `controller_prompts::load_archive()` and general game mods patch `/bf3.ard`: controller prompt blobs (`TailSlice::Kind::PromptBlob`) are appended first at vanilla EOF without rewriting prompt offsets, and higher-priority loose game mod overrides append cleanly afterward.
3. **Arbitrary File Size Overrides:** Loose game mod files matching any decoded `arh1` path (`decode_arh_path_map`) append to that archive's virtual tail (`RawFile` for uncompressed/raw `flags == 0` entries or pre-wrapped `xbc1` blobs; `StoredXbc1` with computed Adler-32 trailer for compressed `flags & 2` entries) with updated 64-bit offsets and 32-bit packed/unpacked sizes in `L.blobs`.
4. **Windows `OsWriteScope` Safety:** Wraps `ReadFile()` inside `read_rec()` with `mem::ww::OsWriteScope` so virtual `.ard` tail reads into write-watched guest buffers never fail with `ERROR_NOACCESS`.
5. **Isolated Mod Root + UTF-8 Wide Path Conversion:** Defaults `[fs] mods` to `mods/game/packages` (leaving `mods/controller-prompts` strictly isolated), skips utility folders (`controller-prompts`, `cache`, `quarantine`, `staging`, `game`) if pointed at legacy `mods/`, and uses `to_wide()` consistently so Unicode install and mod folder names do not depend on Windows ACP.

---

## 2. Secondary Mod Shader Cache (`nvn_shaders_mod.cpp`)

To allow Switch 1 `NVN1` (`CONTROL_ID == 1`) and custom mod shaders to load without mutating or invalidating `shaders/shaders.preload.pack` and `results.tsv`:

- `tools/patch_nvn_shaders.py` generates `nvn_shaders_mod.cpp` overriding `nxrt_gfx.lib`'s `nvn_shaders.cpp.obj` directly in `xc3.exe`.
- A file-static `ModShaderStore` singleton preserves 100% binary ABI compatibility with `nvn_shaders.h` (no struct layout changes).
- Opens `[nvn] mod_shader_cache` (default `mods/game/shaders/spirv`) automatically alongside the primary `ShaderCache::open()` call and acts as a read-only fallback inside `ShaderCache::find()` and `read_spv()`.

---

## 3. Native C++ Verification

- Compiled `fs_romfs_r6.cpp` and `nvn_shaders_mod.cpp` cleanly with `clang-cl /std:c++20` (zero errors).
- Executed a compiled native x64 C++ harness verifying:
  - `/bf3.arh+.ard` (`chr/ch/ch03001010.wimdo` `flags=2` `StoredXbc1`, `chr/ch/ch03001010.wismt` `flags=0` `RawFile`)
  - `/dlc03/bf3_dlc03.arh+.ard` (`chr/ch/ch31021013.wimdo`, `chr/ch/ch31021013.wismt`)
  - Co-existent `controller_prompts` override on `/bf3.ard` (`menu/image/font_icon.wilay`)
  - Loose file addition (`/loose/added.bin`), priority override (`/loose/prio.txt`), disabled mod isolation (`/loose/from_disabled.bin`)
  - Real `ShaderCache::find()` resolution of a Switch 1 `NVN1` shader (`3717` SPIR-V words) from `mod_shader_cache`.
