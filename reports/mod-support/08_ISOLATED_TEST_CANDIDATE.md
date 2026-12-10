# Phase 8 — Isolated Mod Support Test Candidate

**Candidate Directory:** `M:\Project Ouroboros\Builds\mod-support-candidate`  
**Total Candidate Footprint:** `283,506,701` bytes (`270.37 MiB`, `503` files — within the permanent `< 1 GiB` limit)  
**Production Installation Status:** `M:\Nova pasta` (`mods/game` absent, `nxrt.ini` untouched, core files unmodified)

---

## 1. Staged Executables & Digests

| Artifact | Path | Size (Bytes) | SHA-256 |
|---|---|---:|---|
| Native Recompiled Runtime | [xc3.exe](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/link/native/xc3.exe) | `181,147,648` | `1e1bab0ca971a60a1f132b62ab7653ac058ce61291620bac404983997b0d5fd2` |
| WPF Launcher | [xc3-launcher.exe](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/launcher/xc3-launcher.exe) | `318,464` | `4ecc1094b146d431c5ec7245fd90746e15a834823a6765c0af165843235b177a` |
| Texture BC7 Encoder | [r8_bc7.dll](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/link/texture-tools/r8_bc7.dll) | `196,096` | `ca63e7229daac416debe08b728785d7fea2d8f1a6ec2662f581732bbeb384d4d` |

The launcher directory configures isolated [launcher.paths.json](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/launcher/launcher.paths.json) and [launcher.user.json](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/launcher/launcher.user.json) pointing to [sandbox](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/sandbox), which references `M:\Nova pasta` content, media, and base shaders read-only while isolating mod packages, shader translations, logs, and configuration under the sandbox.

---

## 2. Pre-Staged Community Mods Inside Sandbox

| Priority | Mod ID | Status | Target Archive | Switch 1 SPIR-V Shaders | Staged RomFS Payloads |
|---:|---|---|---|---|---|
| `#1` | `mio_nia_blade_outfit_uncensored` | Enabled | `dlc03` | `47 / 47` (`0` failed) | `chr/ch/ch31021013.wimdo` (`39,896` B), `chr/ch/ch31021013.wismt` (`8,997,584` B) |
| `#2` | `nia_blade_cosplay` | Enabled | `bf3` | `158 / 158` (`0` failed) | `chr/ch/ch03001010.chr` (`34,816` B), `chr/ch/ch03001010.wimdo` (`102,920` B), `chr/ch/ch03001010.wismt` (`9,856,368` B) |

- **Merged Active Mod Shader Cache:** `189` unique translated SPIR-V shaders stored under [sandbox/mods/game/shaders/spirv](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/sandbox/mods/game/shaders/spirv) (`189` unique modules across both mods after deduplication).
- **Runtime Configuration (`sandbox/nxrt.ini`):**
  - `[nvn] shader_cache = M:\Nova pasta\shaders\shaders`
  - `[nvn] mod_shader_cache = mods/game/shaders/spirv`
  - `[fs] mods = mods/game/packages`
  - `[mods] order = mio_nia_blade_outfit_uncensored,nia_blade_cosplay`

---

## 3. Owner Live Gameplay Acceptance Checklist (Pending User Execution)

Per safety constraints, `xc3.exe` was **not** launched automatically for gameplay during this milestone. To test Issue #4 in live gameplay without affecting `M:\Nova pasta`:

1. Launch [xc3-launcher.exe](file:///M:/Project%20Ouroboros/Builds/mod-support-candidate/launcher/xc3-launcher.exe).
2. Confirm the **Mods -> Game Mods** view displays `#1 mio_nia_blade_outfit_uncensored` (`dlc03`, `47/47`) and `#2 nia_blade_cosplay` (`bf3`, `158/158`) with `189` translated shaders.
3. Click **Play** inside the isolated launcher and load a save/scenario featuring **Mio** (`ch31021013`, wearing the Nia Blade outfit) and **Nia** (`ch03001010`).
4. Verify in-game that:
   - Mio displays the custom outfit geometry and textures cleanly (not reverted to vanilla).
   - Nia displays custom textures and shaders cleanly (not solid black or invisible).
   - Controller button prompts and existing saves load without regressions.
5. Optionally test disabling/re-enabling or reordering a mod from the **Mods** page and re-launching to confirm dynamic overlay toggling.
