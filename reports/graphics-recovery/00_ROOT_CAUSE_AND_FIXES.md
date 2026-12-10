# Graphics recovery — root causes and fixes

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
