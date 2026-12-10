# Graphics recovery — validation and performance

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
