# Graphics recovery — owner gameplay checks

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
