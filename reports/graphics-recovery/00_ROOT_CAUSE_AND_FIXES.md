# Graphics recovery — root causes and fixes

## R3 scene resolution and mod trace

### Guest, reconstruction and presentation

| Stage | R2 observation or verified behavior |
| --- | --- |
| Monolith resolution controller | Local main NSO build D93B70BCB9347C11. The update at main+0xfccaa0 compares a guest load value to a 94.0 threshold and applies hysteresis. It clamps the scene level to 0–4 before calling main+0xfcc8a0. At level 4 it can also switch the guest's emergency rendering state. |
| Guest scene dimensions | The calculation has two table-backed NVN2 branches at main+0xfcc960 and main+0xfcc9f8. Their five entries lower the active scene scale. The emergency flag written at main+0xfccc2c is read by guest render reconfiguration at main+0x10840cc and main+0x1084140. |
| Host attachment scale | The native 1080p profile logged 1.500 for scene attachments and 1.000 for output. The first 1280×720 guest reconstruction region produced a 1920×1080 host input. The host did not switch its presentation size when scene resolution changed. |
| Primary geometry | Frame 3430 shows 960×540 Vulkan G-buffer color, depth, motion attachment, viewport and scissor on Nia's geometry. A Vulkan resize or final stretch cannot account for a reduction already visible at this stage. |
| Auxiliary passes | The same trace includes distinct shadow, reduced-resolution color/particle buffers and a larger allocated presentation image. Allocated extent and the active subrectangle can differ. |
| Reconstruction | The replay clamps the guest evaluation subrectangle against the actual image, then maps it by that attachment's host scale. Both Spatial and TAAU take that same region. R2 recorded 1920×1080, 1824×1026, 1680×948, 1536×864 and 960×540 inputs while reconstructing to 1920×1080. |
| Post-processing and presentation | The native profile's existing path composes the 1920×1080 output and preserves the UI. Frame 3430 records the existing NDSR bypass copy at 1920×1080 even though the presentation texture was allocated larger. The swapchain remained 1920×1080. |

The game controls the scene sizing that precedes the Windows reconstruction. The host attachment multiplier explains the mapping from guest pixels to host pixels. The lowest R2 observation is half the requested host scene in each dimension, consistent with a 640×360 guest region at the logged 1.500 scale. Independent code for the same NSO identifies the guest's reconstruction input bounds check and confirms that the NVN optimal-settings query advertises a valid range. A narrow range can skip evaluation while the guest still renders other sizes. R3 leaves this negotiation intact. [Same-build upstream analysis](https://git.eden-emu.dev/Wick3dPhant0m/BananaNative/pulls/868) · [Guest render-size calculation](https://git.eden-emu.dev/Wick3dPhant0m/BananaNative/pulls/871)

The R2 trace did not record the raw load sample, which guest branch was active at the 960×540 transition, or the emergency flag value. The precise frame workload and the contributions of host pacing and timer accuracy remain open. R3 changes the build-verified guest data for the fixed policy. It pins both table-backed branches to their existing level-zero scales and raises the controller-only load threshold so it does not escalate into the emergency branch during normal frame timing. The dynamic policy retains the original tables and threshold. The game still allocates its scene, depth, motion and auxiliary resources and sets the projection and view rectangles. No 720p, 900p, 1440p, 4K or dynamic-bound selector is exposed because the equivalent supported Windows render path has not been established.

The F10 panel now reports requested policy, measured pre-reconstruction scene pixels, measured scale against presentation, presentation size and active reconstruction. It leaves the scene unavailable when no recent reconstruction ran and flags a size mismatch in fixed mode. The launcher and F1 share [upscale] internal_resolution and retain the existing dynamic default. The fixed mode requires the Native attachment profile and 1920×1080 game output.

### Camera-motion clarity

Static inspection found guest motion-blur shaders and material controls. The trace did not attribute the camera blur to a particular pass. The adapter takes guest jitter, depth and motion vectors. Built-in TAAU uses history and Spatial skips it. R3 keeps the temporal coefficients, history behavior, sampler bias policy and sharpening. The matched presets keep automatic mip bias off in all three runs. Existing temporal dumps can compare the sampled scene, the reconstruction result and the copy into the game's output texture. Review those stages during the same pan before changing any motion-blur control.

### Nia capture

The owner ran the R2 Trace with only Nia enabled in Origin Interior, Hangar, Lower: Main Gate. The captured 960×540 G-buffer color shows breakup on the outfit before reconstruction. The presented image also shows fragmented pixels on the model. The trace matched 36 fragment draws against the outfit shader catalog across the frame. Examples #702–706 use depth EQUAL with depth writes off, all sample-mask bits set and blending off. The referenced fragment programs in those draws do not discard. Other outfit draws use shader discard, including #707–710, and some use depth writes. These states identify investigation points. A single compact modded frame cannot determine whether depth coverage, discard conditions, resources or a texture-streaming difference produced the visible holes.

R2's query scope wrote the query index before initializing the index member. Initialization then reset the value to zero. The destructor closed index zero for every draw, so no reliable counts returned from the 4,611-query trace. R3 initializes the index before beginning the query. The fix applies to all traced draws, including Mio. It changes diagnostic behavior only. The exact offending draw and a rendering correction still require comparable vanilla and modded evidence. Preserve depth, alpha, dithering, shader reflection and material behavior while gathering it.

## R2 owner evidence and corrections

The owner confirmed that vanilla Nia's original clothing renders correctly and that disabling the replacement eliminates its flicker. The replacement's outfit and textures appear, but fragments and edges intermittently break up. Spatial produced little visible improvement over TAAU. The owner reported satisfactory performance with the previous candidate.

**Controller prompts.** Two saved runs detected a wired DualSense and logged the PS5-to-Nintendo fallback. The effective INI selected `ps5`, but the isolated sandbox contained only `mods/game`. The prompt resolver expects local `mods/controller-prompts/<profile>/<layout>/bf3.bin`. R2 stages locally converted PS5, PS4 and Xbox bundles for both face layouts, with the original Nintendo option and automatic device selection available in the unchanged controller runtime. The generated manifest records the pinned input digests and the existing converter's scope. Game mod activation uses a separate path.

**Distance-dependent filtering.** The rendered input changed among 1920×1080, 1680×948 and 960×540 with a 1920×1080 swapchain. In the longer captured run the upscaler logged 37 mip-bias changes, nine of which selected 960×540. `sampler_for()` already includes `upscale_lod_bias` in its cache key, but the faster `SpoolSnap` returned an already resolved Vulkan sampler after the pool version, anisotropy and manual bias matched. It had no automatic bias key. The replay generator now includes that value on warm hits and pool updates, so a change clears stale handles and normal sampler lookup resolves the new value. This fixes coefficient propagation. It cannot establish the relative contributions of guest dynamic resolution, geometry LOD, motion blur, or the remaining temporal path to the observed image.

**Nia flicker investigation.** The two R2 input logs contained neither the earlier unresolved SSBO warnings nor missing shader messages. Static SPIR-V inspection found fragment kills in 47 of 79 Nia fragment modules, including implicit-LOD sampling in 73 and explicit-LOD sampling in 22. No Nia fragment module declared a sample-mask built-in in the inspected modules. The runtime collects guest alpha-test and sample-mask state, and conventional nontrivial alpha testing has a warning, absent from the preserved sessions. That evidence leaves shader-internal discard, LOD and opacity inputs, and overlapping draw state open. It does not identify a faulty draw or justify altering fragment rejection, alpha-to-coverage, texture residency, or model assets. The R2 comparison adds an opt-in one-frame compact draw-state capture with occlusion sample counts for the owner to capture near and far. Terrain, delayed scenery, lighting and Husk particles remain open.

The runtime fixes two defects confirmed by owner-session logs, pinned NXRT source and native cache tests. Visual acceptance of the new build is pending. The mitigation neither changes shader translation nor removes the R4 guard against partially linked programs.

## Base shaders disappeared from the preload pack

The previous mod-support candidate used a catalog with 30,776 records but opened a pack with 8,391 entries. Its session with both mods off reported 56 distinct `no usable` shader lookups. The session with both mods on reported 19. All 60 distinct keys across the two runs had valid translations in the prepared installation, including 53 fragment and seven vertex stages. The runtime-facing catalog contained the same metadata for each of these keys, and the reduced pack held none of them. That cache directory contained only the catalog.

The previous writer rebuilt from `shader_order.txt`, which records observed usage. It omitted all cold entries outside that list. It also counted 189 mod-only keys as missing base shaders and repeatedly staged a replacement with 0 newly compressed modules. The affected pack on disk already differed from its installation receipt when this work started.

`tools/patch_nvn_shaders.py` now preserves every valid inherited base entry when expanding the pack. Only base entries with a local loose module can trigger expansion, and the runtime publishes an update only when there is at least one new module and every inherited entry has been carried forward. The new writer uses `.next` for pending updates, so a previous runtime's lossy `.new` is ignored. `[nvn] shader_pack_write = 0` keeps the verified pack readable and disables writing and promotion. The candidate uses that setting. Its restored pack is byte-identical to the original pack recorded by the installer.

Missing a required stage can suppress a draw through the R4 guard. The logs establish the availability defect and the affected keys. Mapping individual keys to Nia's vanilla clothing, Dannagh terrain or a Husk effect still requires the corresponding scene.

## Mod shader preload dropped descriptor reflection

The mod-enabled log included 581,897 unresolved buffer warnings. Nia's vertex shader `b6b95a74cc6af153` was among the affected modules. The translated shader's own record carries `sb[c0+0x44]=s1b0` and `sb[c0+0x48]=s1b1`. The old shared preload read this mod SPIR-V but indexed only base resource records. `make_shader_info()` treated the precomputed reflection as complete and skipped the mod record on first use. The native comparison reproduced unresolved indices `-1/-1` with the old object and obtained `0/1` with the corrected object.

The common preloader, prewarm stubs and pack writer now read only base modules. A regular shader lookup selects the mod module and its matching resource record together on a base miss without a base catalog entry. Orphan mod binaries and base/mod metadata mixing cannot satisfy that fallback. Base priority is preserved. Mod shaders resolve on first use.

The reference packages contain 158 Nia keys and 47 Mio keys, with 16 shared and 189 unique. There were no overlaps with the base catalog. For repeated code hashes, the decoded stage, control ID, program extent and constant extent agreed. The raw control differences for 22 identities were limited to bytes `0x7d0–0x7d7`, outside the fields read by this runtime and converter. The 16 shared translated resource records agreed. This is a sample audit. Cache identity remains the existing 16-character SHA-1 code prefix.

## Resource restoration and remaining rendering work

The preserved no-mod boot log records both packages disabled in both filesystem mount passes, with no mod shader cache opened and no mod archive tails applied. The active on-disk configuration at handoff instead had both packages enabled. Source inspection confirms that disable filtering precedes overlay application. The isolated B receipt repeats the disabled configuration with no merged cache. These observations favor the independent base-shader failure over stale mods for that capture. They cannot establish how the outfit looks after restarts with the fixed build.

The previous logs show that the game can change actual input size under Native AA, including 1920×1080, 1680×948 and 960×540. Temporal history, camera blur, potential guest post-processing and dynamic resolution are still separable hypotheses. The owner can compare the existing spatial path with TAAU through the same output composition. Terrain, Husk effects, texture residency, and the remaining causes of any outfit flicker depend on scene-matched evidence. Keep the existing sampler, material, draw, lighting and streaming behavior during that comparison.

## Future update scope

A future update needs the native runtime source and executable, verified base pack and catalog identities, and the relevant configuration migration. Check the stored pack against its receipt and recover its coverage where needed. Existing per-mod translation receipts, mod catalogs and saves can be carried forward. The mod converter, launcher localization and launcher binary did not need changes for this patch. A launcher-only Smart Updater package cannot carry this runtime change.
