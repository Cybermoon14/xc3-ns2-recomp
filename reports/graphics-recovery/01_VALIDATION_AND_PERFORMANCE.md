# Graphics recovery — validation and performance

## R4.1 NVIDIA dependency manager

The Graphics page integrates the existing Streamline 2.14.16 backend for download, verified local ZIP import, repair and rollback. The official x64 archive SHA-256 is `32041e51db0cab709a271b72a352281b690c2abbd669a827809401a5dd23956b`. The manager verifies the production DLLs and accompanying notices before switching the local configuration. The candidate uses the byte-identical R4 runtime. Frame generation stays off in the candidate configuration.

The previously completed targeted checks passed for the live official download, archive and payload integrity, corrupt ZIP rejection, repair, rollback and verified reuse, plus missing-DLL fallback, preservation of FSR selection and rendered-mode parsing. The installer source matches that tested checkpoint byte for byte. This follow-up rebuilt the launcher and verified its actual Graphics page on RTX 3060 with the dependencies present. The DLAA shortcut drafts Fixed 1080p. Quality, Balanced and Performance explicitly draft Dynamic plus the corresponding attachment profile. The SDK chooses the compatible mode from the actual dimensions. The ordinary DLSS tile preserves the resolution policy.

The existing F10 panel continues to show measured scene input, output and effective reconstruction. The Graphics page indicates missing-dependency fallback and shows the last rendered provider. There is no separate native F10 fallback label in the reused R4 runtime. Real DLAA and DLSS evaluation, visual quality, frame pacing and performance remain owner gameplay checks. The R4.1 camera-fade pass lacks a trace of the exact black frame. Nia remains experimental.

## R4.1 paused investigation checkpoint (`experimental` Mod Nia)

| Item | Result |
| --- | --- |
| Preserved R4 candidate & commit | `4baf99fd523a66ffeac03742d29a9a6eb77926a2` / `M:\Project Ouroboros\Builds\graphics-recovery-r4-candidate` (`xc3.exe` SHA-256 `c7ede3a0e870600a2eb85bf5b56bca0c9ecb77e6f6637bb921a44976f41ac4f3`) |
| R4.1 build / code fix status | **None** — no runtime, shader, or `.wimdo` fix implemented; no experimental R4.1 build created |
| Nia custom outfit classification | **`experimental`** (renders cleanly outside camera-near fade in R4 owner testing; black 8×8 Bayer screen-door pattern persists inside camera-near fade) |
| Owner R4 gameplay feedback | Fixed `1920×1080` verified, graphics clarity improved, performance satisfactory; persistent Mod Nia flicker captured in `C:\Users\User\Videos\Gravando 2026-12-10 133139.mp4` |
| Targeted verification budget | No new verification test runs executed during this paused read-only video/trace/NSO investigation; existing R4 5/5 checks remain valid for `4baf99f` |

### Investigation summary before pause

- Confirmed all `79` staged Mod Nia VSs in `graphics-recovery-r4-candidate` already carry the R4 offline `(y, x, z, w)` alignment (`chg=0`).
- Correlated consecutive frames from `Gravando 2026-12-10 133139.mp4`: Mod Nia renders cleanly outside camera-near fade, turns pitch black `(0,0,0)` on surviving 8×8 Bayer pixels inside camera-near fade (while killed pixels reveal background sand/Noah and Vanilla Mio renders dithered bright/grey), and shows a temporary `12.0px` host Bayer LOD fade-in band on a Kilmarris Highlands hillside right after fast travel (`t=107.50–109.00s`, cleared by `109.25s`).
- Documented exact `boot.log` `depth_func` IDs (`f2=LESS`, `f3=EQUAL`, `f4=LEQUAL`), F2419/F2708 draw sequences, byte-for-byte Vanilla vs Mod `ch03001010.wimdo` diffs, and NSO fade updater `0x0121d8f0` / `cmd->vfunc_0xc0` (`0x011d7c60`).
- Paused before completing `[cmd+0x618..0x624]` reader scan (`0x011e5000..0x01208000`) and camera-near-fade draw capture to prioritize the integrated NVIDIA DLSS/DLAA dependency manager.

## R4 scoped verification

| Item | Result |
| --- | --- |
| Starting checkpoint | `df2f0a38cec662ca8160dc8be3b5d259b3b90b82` (atop diagnostic checkpoint `8f49992171af8f344824852907f7e9ed96883845` and R3 reference `99efd3526cceb2dd443d1c8f6c85da318ac71614`) |
| R4 branch | `feature/graphics-fidelity-r4` |
| R4 candidate | `M:\Project Ouroboros\Builds\graphics-recovery-r4-candidate` (`582,759,489` bytes / `555.76 MiB` < 1 GiB) |
| R4 runtime SHA-256 | `c7ede3a0e870600a2eb85bf5b56bca0c9ecb77e6f6637bb921a44976f41ac4f3` (`181,200,896` bytes, incremental Ninja link reusing lifted objects and R3 diagnostic hooks) |
| Sealed base shader pack | Unchanged `30,776` entries, SHA-256 `de4e80e45b13bbab32c1982e3efa8b3e0d9c707eaf5ab5d0d14f708260f7d18a`, `shader_pack_write = 0` |
| Protected rollbacks | R3 ref `f7961b73d39df6eb9d07304452eb20f5d5c4fd48cad6548436fafb1e7a0885a4`, R3 diagnostics `b8b073d16dbaa9984761c79322d248c7199356bbe41cebaade93e87fd188125e`, and `M:\Nova pasta` verified untouched |

Five targeted checks ran (within the 4–6 R4 verification budget; no full regression suite or automated gameplay launch was run):

| Case | Result |
| --- | --- |
| 1. Offline SPIR-V alignment & validation | `align_nvn1_vs_glpos_fma_order()` aligned **103/103** Switch 1 mod vertex shaders (79 Nia + 24 Mio; all 10 active Origin Nia VSs = exact 7 swaps: 4 VP + 3 skinning). **103/103** passed `spirv-val --target-env vulkan1.3`, **100%** idempotent on re-run, **102** non-VS mod modules untouched, and **4/4** Vanilla Switch 2 `NVN2` VSs (`dd7552fe43e1c68d`, `a3535b19ac95d148`, `5d18695729559a44`, `6b8d8ee253ed0840`) untouched (`0` swaps). |
| 2. Exact IEEE-754 `float32 + fmaf` equivalence | Over `100,000` Origin Interior perspective/bone transforms (`±200 m`), unaligned `NVN1` diverged from `NVN2` on `27,541/100,000` vertices (`27.54%`, max `271 ULP`); aligned `NVN1` diverged on **`0/100,000` (`0.000%`, `0 ULP`)**. |
| 3. C++ runtime `align_nvn1_mod_vs_glpos()` parity | Compiled the exact function extracted from generated `nvn_shaders_mod.cpp` with `clang-cl` C++20 and verified **103/103 byte-identical** outputs vs Python `mod_converter.py`, 100% idempotence (also catching and fixing an initial live-mutation DFS traversal defect via deferred `PendingSwap`), and `0` swaps on Vanilla `NVN2` `dd7552fe43e1c68d`. |
| 4. Mod shader isolation & toggle | Verified `from_mod && !read_control(control).nvn2 && mod_vs_zprepass_align_enabled()` guard and `[nvn] mod_vs_zprepass_align` config key in `nvn_shaders_mod.cpp`; verified Nia ON (`158` aligned active shaders) → OFF (`0` active shaders, merged cache removed) in an isolated temp sandbox without touching the base pack. |
| 5. Candidate & protected reference integrity | Verified R4 receipt, `xc3.exe` digest, sealed base pack, `internal_resolution = fixed_1080p`, `button_prompts = ps5`, `mod_vs_zprepass_align = 1`, both reference mods staged and disabled at start (`0` active mod shaders), size `< 1 GiB`, and unchanged digests on R3 ref, R3 diagnostics, and `M:\Nova pasta`. |

Owner gameplay validation of Nia and Mio custom outfits in Origin Interior (and any distant Dannagh terrain capture under the owner's framing) remains the next acceptance gate.

## R3 scoped verification

| Item | Result |
| --- | --- |
| Runtime source | 63edbf261ac51fe994a3cbbe76603ab658edf2bf on feature/graphics-fidelity-recovery |
| Runtime SHA-256 | 703718245b57d53b646c2cfa0ebdf72eb3adb242d3feabaa5efc333b70c633f0 |
| R2 rollback | acaa94ae47e1105ad3a756b3d0cc79235555d819 and the existing graphics-recovery-r2-candidate |
| R3 launcher | M:\Project Ouroboros\Builds\graphics-recovery-r3-candidate\launcher\xc3-launcher.exe |
| Base resources | Identical sealed 30,776-entry pack, matching catalog, RELR manifest and both pretranslated mod caches |
| Isolated state | Copied all 12 save files and the R2 PS5, PS4 and Xbox artwork bundles. Both general game mods start disabled. |
| Build | Incremental Windows link with existing lifted objects and pinned libraries. WPF Release publish passed using a clean temporary source copy on M:. |

| Case | Result |
| --- | --- |
| 1. Fixed 1080p boot policy | Link-only audit applied both tables and the DRS-only threshold. The audit matched 121,042 guest relocations and ended before gameplay. |
| 2. Dynamic boot policy | Link-only audit retained the default. |
| 3. Incompatible attachment profile | Link-only audit reported the configuration requirement and fell back to dynamic. |
| 4. Scene telemetry transition | Native fixture reported unavailable, Spatial 960×540, TAAU 1920×1080 and expiration of stale data. |
| 5. Trace occlusion scope | Native fixture verified three matching query begin/end indices and the disabled case. |
| 6. Automatic sampler-bias transition | Existing R2 native fixture passed the dynamic-only sampler case. |
| 7. PS5 and RomFS mod coexistence | Existing native fixture mounted 12 base and two DLC04 PS5 records and validated Nia's base and Mio's DLC03 extents against the staged assets. |
| 8. Candidate integrity | Launcher backend returned ready. Byte checks matched the base pack, catalog, RELR, copied save, controller art and both packages and shader caches. |

The owner confirmed R2 PlayStation prompts and satisfactory gameplay performance. R3 gameplay, effective fixed resolution across a field route, matched Spatial/TAAU clarity, Nia flicker and performance remain owner acceptance checks. Neither a gameplay session nor the full regression suite ran from automation. No NUP extraction, shader-corpus regeneration or reinstall was needed. The R3 candidate reads the prepared inputs in M:/Nova pasta and writes to its own sandbox.

Local evidence is in Documentation/Evidence/graphics-recovery/r3 and Temp/graphics-recovery-r3 on M:.

## R2 — scoped verification

- **Runtime SHA-256** `bd18bad97ae4abc8e76b231b53b6795455aa0862cae2d2811979a0d598401804`. Incremental Ninja configuration recompiled the replay and six generated host units, then linked using the same lifted game objects and pinned libraries. The WPF launcher, 30,776-module base pack, mod reflection fix and RELR table came from the verified checkpoint. R2 occupies about 515 MiB before use.
- **Three sampler cases passed.** The harness exercised the generated replay's sampler snapshot with stand-in handles. It confirmed handle reuse at stable settings, reproduced the previous stale handle when only auto bias changed, verified refresh on successive bias transitions, and covered a partial pool revision concurrent with a bias change.
- **Five native prompt cases passed** against real isolated bundles and read-only archive inputs. PS5 with PC and Nintendo face layouts and PS4 each mounted 12 base and two DLC04 records. Xbox mounted three base and one DLC04 record. Nintendo used original artwork. The fixture used explicit profile selection with both game mods disabled. Wired DualSense detection is confirmed by the owner's existing logs, while live post-restart display of the converted artwork remains to be checked.
- **Two delivery checks passed.** The R2 receipt reported ready and the comparison help path returned normally without starting a profile. The restored base pack and prior runtime hashes were confirmed. These ten cases preceded the two coexistence cases below. No game or full suite was run for this increment.
- **Two native RomFS coexistence cases passed.** With both reference mods enabled and then both disabled, the R2 objects composed the prepared, read-only archives and returned identical expected PS5 bytes for 12 base and two DLC04 PromptBlob records. Nia's base and Mio's DLC03 WISMT bytes matched the staged replacements when enabled. Both original ARH rows and sampled ARD bytes were preserved when disabled. These cases bring R2 to 12, its existing cap. Actual PS5 glyphs in gameplay remain pending.
- **Performance and visual status.** The previous owner run performed satisfactorily. The dynamic input dimensions varied within that run, and the new runtime has no measured gameplay FPS or visual result yet. Compare equal input sizes, settings and scene positions. The trace mode records a single diagnostic frame with occlusion queries, which can affect timing. Use a normal run for FPS.
- **Conversion scope.** The existing converter produced 12 bundle files and a manifest, preparing 32 of 50 archive/profile entries. The other 18 entries are PlayStation tutorial layouts that the existing converter marks as requiring reconstruction. R2 restores the known prompt atlas coverage. Private build and fixture evidence is under `Documentation/Evidence/graphics-recovery/r2`.

## Build and packaging

| Item | Verified result |
| --- | --- |
| Starting branch and mod checkpoint | `feature/general-romfs-mod-support` at `0da904df1cd91bbae3d13293f2053b8ea3ddc941` |
| Save compatibility checkpoint | `afcfb50fd05272f9f1a9f3898b91791290b9f395` on `feature/graphics-fidelity-recovery` |
| Candidate runtime SHA-256 | `9027a296762545281b5c0e2129d1ecf19124143e6de6a8ea384cc7cf7e1fb3de` |
| Recovered base pack | 30,776 modules, 240,920,351 bytes, SHA-256 `de4e80e45b13bbab32c1982e3efa8b3e0d9c707eaf5ab5d0d14f708260f7d18a` |
| Launcher | Reused the verified WPF candidate launcher, SHA-256 `faecfad1aef7111fb14bc1b4143139499859e1f7bc03e5b4e4e80e1518ca9738` |
| Storage | Approximately 882 MiB before manual gameplay, including three controls and four private save trees |

Clang 19.1.7, MSVC 14.44 and Ninja used the existing seven-module lift, 153 game objects and pinned NXRT libraries. The isolated host build completed with inherited warnings. The final incremental build regenerated and compiled the shader cache unit and linked successfully. The prepared ExeFS relocation audit reproduced the existing RELR SHA-256 across all seven modules. Restaging the pack reused existing translations and round-tripped every packed blob against its validated loose module and its catalog row. The original release package and production shader tree stayed in place.

The public comparison uses the pre-mod executable from the verified public-preview-era installation, SHA-256 `b4ffa7d9184a22ad60ba48bebd965ac317959351d76ddeca0e5169fc074c2907`, with the recovered original pack. B and C reuse the previous experimental executable at SHA-256 `e3ac0a4115be849370d1f663785b1c31792d2b966688592b24842dc082db6acb` and separate copies of the observed reduced pack. This pairing reproduces the reported experimental state and means A versus B differs in both runtime and pack coverage. Copies of the same isolated save seed, controls and relocations are staged for every profile.

## Targeted checks

- **12 Python cases passed** covering the pinned RomFS and NVN generators, NVN1 extraction, mod enable and disable, conflict order, pruning, controller artwork coexistence, importer migration, rollback and redaction, and the native UI catalog.
- **Five cache-only native cases passed** covering cold-entry retention and update promotion, pack write lockout, Nia's persisted-order reflection regression, an orphan mod SPIR-V, and base/mod metadata separation. The Nia case compared against the prior compiled object and reproduced the old failure.
- **Four receipts verified as ready** with no failures or repairs. The interactive comparison script's help path exited without creating a game process. The fixed profile and B each start with zero active mod shaders. C has Nia only and 158 entries. A starts without a mod package tree.
- **No gameplay run was performed.** The prior owner confirmation applies to imported saves and Nia appearing in the previous candidate. The fixed copy still needs live save load, controller prompts, terrain, effects and mod acceptance. Mio appearance and coexistence remain open.

## Streaming and frame timing

The old pack writer logged about one second of background rewrite in each of the two preserved boots while adding zero modules. The active-mod session produced about 90 MiB of logs, driven by the unresolved descriptors. The corrections remove the measured triggers for both behaviors. Performance improvement and absence of repeated warnings during gameplay remain unmeasured.

The owner's screenshot samples ranged from 44 to 60 FPS, with 6.68–8.91 ms GPU busy time and 14.60–20.98 ms of frame preparation. They cover different workloads and present modes. The saves and comparison route permit matched measurement. The comparison script enables the existing hitch log and a five-second process sampler. Compare working set, private commit, page fault deltas, frame preparation, actual scene resolution and available system RAM. Windows page faults include soft faults. Use a system disk-backed fault counter when diagnosing storage pressure. Previous lazy VAMM settings remain in place.

The existing archive overlay is built at mount time. Its disabled-package filter skips resource application, and the repaired shader path keeps mod-only keys out of base pack expansion. Current captures do not identify the cause of the owner's scenery delay. Record visible load transitions and use the paired process and hitch logs before changing upload scheduling or LOD. The RTX 3060 1080p gameplay comparison is the outstanding gate for FPS and visual fidelity claims.

Sanitized test output and build records are under `Documentation/Evidence/graphics-recovery` in the project root. Original gameplay logs stay with the previous candidate.
