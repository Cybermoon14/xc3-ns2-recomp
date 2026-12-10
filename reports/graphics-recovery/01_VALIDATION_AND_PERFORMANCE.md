# Graphics recovery — validation and performance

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
