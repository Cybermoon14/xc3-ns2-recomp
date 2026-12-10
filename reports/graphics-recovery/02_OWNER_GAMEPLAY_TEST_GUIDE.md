# Graphics recovery — owner gameplay checks

## Current status (`experimental` Notice for `nia_blade_cosplay`)

- The functional R4 build remains `M:\Project Ouroboros\Builds\graphics-recovery-r4-candidate\launcher\xc3-launcher.exe` (commit `4baf99fd523a66ffeac03742d29a9a6eb77926a2`). No R4.1 build was created.
- **Mod status:** `nia_blade_cosplay` is classified as **experimental**. Outside camera-near fade, R4 renders it cleanly; inside camera-near fade distances, surviving 8×8 Bayer pixels currently turn pitch black/flicker. Investigation is paused at the `[cmd+0x618..0x624]` consumer scan and camera-near-fade draw capture so the integrated NVIDIA DLSS/DLAA dependency manager can be prioritized next.

## R4 owner checks (Nia & Mio Switch 1 mods, terrain capture)

Open the [R4 launcher](<M:/Project Ouroboros/Builds/graphics-recovery-r4-candidate/launcher/xc3-launcher.exe>). Both general game mods start disabled, PS5 prompts are configured, fixed 1920×1080 is configured, and the isolated completed save is ready.

1. **Nia custom outfit in Origin Interior (primary verification):**
   - In the R4 launcher **Mods** page, enable **only** `nia_blade_cosplay` (keep Mio disabled), then click **Play**.
   - Load the Origin Interior (`Hangar, Lower: Main Gate`) autosave/save and inspect Nia close-up, mid-range, and while orbiting the camera and moving around.
   - Verify that the intermittent black pixel holes, fragmentation, and flickering across Nia's face, torso, hands, thighs, and skirt are eliminated.
   - *(Optional instant A/B rollback check without rebuilding)*: To confirm the exact mechanism on the same pose, set `mod_vs_zprepass_align = 0` under `[nvn]` in `M:\Project Ouroboros\Builds\graphics-recovery-r4-candidate\sandbox\nxrt.ini` against unaligned shaders (or compare against `M:\Project Ouroboros\Builds\graphics-recovery-r3-diagnostics`), then restore `mod_vs_zprepass_align = 1`.
2. **Mio custom outfit (secondary verification):**
   - Disable Nia, enable **only** `mio_nia_blade_outfit_uncensored`, restart, and verify Mio's DLC03 outfit renders cleanly in Origin Interior and open field without fragmentation, then test both mods enabled together.
   - Disable both mods again and confirm vanilla outfits and PS5 controller glyphs remain intact.
3. **Distant terrain capture (if the Dannagh dotted band reappears):**
   - With both mods disabled, travel to Zorza's Stonehammer in Dannagh Desert and align the camera to the exact angle where the dotted bands previously appeared.
   - Trigger a paired capture via `Compare.cmd FixedTAAU Dump` (or `Trace 75`) so the exact pre-reconstruction G-buffer, shadow map, and camera framing can be inspected.

## R3 owner comparisons

Open the [R3 launcher](<M:/Project Ouroboros/Builds/graphics-recovery-r3-candidate/launcher/xc3-launcher.exe>) or use the command below. Both general game mods start off and the completed save is already copied. Leave the mods off for the two graphics comparisons.

1. Run Dynamic, close the game, then run FixedTAAU. Load the same save and repeat the same route and camera pan under the same frame cap. In the detailed F10 panel, record **3D scene** and **Output**. A successful fixed run reports a 1920×1080 scene through the whole route. Keep any mismatch log.
2. Run FixedTAAU and FixedSpatial separately. Compare identical pans only while both report a 1920×1080 scene and output. Record edge smearing, trails revealed behind the characters, stationary detail and the performance you see. These presets use matching sampler bias. Check the active reconstruction row to confirm each path.

~~~powershell
$r3 = 'M:\Project Ouroboros\Builds\graphics-recovery-r3-candidate'
& "$r3\Compare.cmd" Dynamic
& "$r3\Compare.cmd" FixedTAAU
& "$r3\Compare.cmd" FixedSpatial
~~~

Each command waits for the game to close and copies the boot log to sandbox/logs under its case name. Run them one at a time. In Graphics, **Internal Resolution Policy** selects Dynamic or Fixed 1920 x 1080 for the next launch. Use the native attachment profile and 1920×1080 game output for Fixed.

The R2 Nia trace is already archived. To confirm the character outcome on R3, compare original Nia with both mods off, then enable only Nia and restart. Use the same distance, lighting and pose at measured 1920×1080. If the artifact remains, the corrected existing Trace can record one frame there. **Mio stays disabled for that capture.** The optional Detail argument adds uniform and texture bindings. Start it alone in a separate run and leave the game open for several seconds after the scheduled frame so the trace finishes.

~~~powershell
& "$r3\Compare.cmd" Trace 75 Detail
~~~

For a pre/post comparison of a camera pan, start FixedTAAU or FixedSpatial with the optional Dump argument. While panning, create its marker in a second PowerShell window, using the matching case name. The existing adapter writes two consecutive frames as dlss_*_in.png, dlss_*_out.png and dlss_*_frame.txt in the sandbox. Archive those files with the case name before the next capture. Keep the optional dump disabled for the performance check.

~~~powershell
New-Item -ItemType File -Path "$r3\sandbox\logs\capture-FixedTAAU.trigger"
~~~

## R2 quick checks

Open `M:\Project Ouroboros\Builds\graphics-recovery-r2-candidate\launcher\xc3-launcher.exe`. Both game mods start disabled. The copied save and the selected PlayStation 5 profile are ready. Check F1 **Controls** after startup for **Active Prompt Profile: PlayStation 5** and the PlayStation glyphs. If testing **Automatic** or another profile, use **Apply & Save**, exit, and reopen the game. Confirm the same prompts with Nia enabled.

1. Load the same manual save twice, first with both mods off and then with **only Nia** on. Use the same outfit slot, pose and location. Capture near and far views, then a slow camera pan. Record the overlay's **actual input** resolution and the moment of any shimmering, fragmentation or transparency.
2. Keep both mods off and compare the old and new builds with the same camera path and actual input resolution. The R2 script accepts the original `A`, `B`, and `C` profiles and runs those prior comparison sandboxes. On the R2 build, `TAAU` and `Spatial` disable the automatic sampler bias in both cases for the matched comparison. Normal **Play** tests the corrected automatic sampler bias. Repeat terrain, traversal, lighting and Husk checks when practical.
3. If Nia still flickers, capture one near or far diagnostic frame while only Nia is enabled. Choose a delay that puts the affected scene on screen. The delay starts with rendering, including the title screen. Record the exact pose and keep that run's `sandbox/boot.log`. Capture one control at the other camera distance if the first trace intersects the visible artifact.

   ```powershell
   $r2 = 'M:\Project Ouroboros\Builds\graphics-recovery-r2-candidate'
   & "$r2\Compare.cmd" TAAU
   & "$r2\Compare.cmd" Spatial
   & "$r2\Compare.cmd" Trace 75
   ```

Run each command separately and close the game between profiles. `Trace 75` captures only one frame, with compact draw state and per-draw sample counts. Capture timing and bind state are local evidence. Use a normal run for FPS and keep logs private.

## Original comparison reference

Open `M:\Project Ouroboros\Builds\graphics-recovery-candidate\launcher\xc3-launcher.exe`. The launcher starts with both game mods disabled and an isolated copy of the completed save. Use **Play** for the fixed build. The comparison command runs only when you select a profile yourself.

## Run the comparison

Open PowerShell and set the candidate path once.

```powershell
$recovery = 'M:\Project Ouroboros\Builds\graphics-recovery-candidate'
& "$recovery\Compare.cmd" A
& "$recovery\Compare.cmd" B
& "$recovery\Compare.cmd" C
```

Run one command at a time and close the game between profiles. A is the pre-mod public-preview runtime with the original full pack. B is the previous experimental runtime with both mods disabled. C is the previous experimental runtime with only Nia enabled. The launcher runs the fixed runtime with the full pack. All profiles start with the same copied save seed, requested Native AA at 1080p, a 60 FPS cap, VSync and frame generation off. The F1 overlay reports actual input resolution. Use the same manual save slot, outfit, region, camera, weather and time of day when comparing clips.

1. **Vanilla Nia and Dannagh Desert.** In A, B and the fixed build, capture Nia in the party menu wearing her original outfit. Go to the same Dannagh landmark and take one static screenshot of the sand. Check whether clothing material returns and whether pale bands or missing surface detail persist in the fixed build.
2. **Nia and Mio separately.** In C and then the fixed build with only Nia enabled, record her in the Heroes menu and for 10 seconds in the field. Note whether the whole model, a material or one surface flickers. After disabling Nia and restarting, confirm her original outfit returns. Then enable Mio alone and select the outfit targeted by the DLC03 replacement. Test both together once each works independently.
3. **Camera motion and streaming.** With both mods disabled in the fixed build, traverse a repeatable short route and make the same slow camera rotation twice. Use the commands below for the TAAU and spatial passes. Keep matching resolution samples and capture the F1 overlay. The diagnostic commands set identical LOD bias behavior and retain the game's composition. Spatial uses the existing no-history reconstruction path. It can still include effects already present in the guest scene.

   ```powershell
   & "$recovery\Compare.cmd" TAAU
   & "$recovery\Compare.cmd" Spatial
   ```

4. **Husk and combat effects.** Use an unsent Husk at the same progression state as a known-good reference, then record a short fight nearby. Look for the red effect, particles, emissive contribution and transparent edges. Include the exact location and progress state in your notes.
5. **Existing features.** Confirm that the copied completed save loads, the expected DualSense prompts appear, and the slot can be saved and reloaded in the fixed candidate.

For a visible defect, keep one screenshot or a 10–15 second clip and note the profile, run time and actual render size. The comparison profiles write `boot.log` in their own working folder and `logs/soak-*.jsonl` below it. The fixed profile uses `sandbox`. Capture one equivalent warm pass before comparing frame timings. The first pass may include cold pipeline work. Keep raw logs private.
