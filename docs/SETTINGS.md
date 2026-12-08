# Settings & Controls

Project Ouroboros stores runtime configuration in two standard INI files inside your installation directory (`nxrt.ini` and `controls.ini`). Both the WPF launcher and the in-game `F1` menu read and write the same files while preserving unrelated keys.

## In-Game Hotkeys

| Key | Function |
| :--- | :--- |
| `F1` | Open / close the in-game settings overlay |
| `F10` | Toggle the performance telemetry HUD (FPS, frametime graph, CPU/GPU/VRAM/RAM) |

## Graphics & Display Defaults

- **Output Resolution:** `1920x1080` (configurable via unified preset selector or custom `Width x Height`).
- **Render Quality:** `native` (`[upscale] render_quality = native` on fresh standalone installations).
- **Temporal Upscaler:** `taau` by default; optional `dlss` (NVIDIA Streamline) and `fsr3` (AMD FidelityFX) when local runtime DLLs are supplied.
- **Frame Generation:** `off` by default.
- **Frame Limit & VSync:** `fps_limit = 60`; disabling VSync (`vsync = 0`) with the 60 FPS cap is recommended if your CPU dips briefly below 60 FPS in dense cutscenes to avoid VSync FIFO vblank stutter spikes.

## Performance & Memory Settings

- **`[memory] vamm_lazy_commit = 1`** (`R5-LAZY-VAMM`): Demand-commits guest physical memory in 64 KiB granules to keep RAM commit comfortable on 16 GB systems.
- **`[ouroboros] sdk_mutex_hle = 1`**: Enables verified uncontended CAS fast-paths for 7 XC3 `3.0.0` `sdk` mutex routines (falls back automatically on contention).
- **`[gfx] frames_in_flight = 2`**: Recommended default for smooth frame pacing.

## Audio Settings

- **`[audio] out_latency_ms = 60`**: Default XAudio2 output buffer target (prevents audio underruns during streaming/loading spikes).

## Controller Prompts & Input

- **`[ouroboros] controller_layout` / `[controls] button_prompts`**: Choose `auto`, `nintendo`, `xbox`, `ps4`, or `ps5`.
- Because controller overlays mount at startup, **changing the button prompt family requires restarting the game**.
- Keyboard and gamepad bindings can be customized in `controls.ini`.

## Language Settings

- **`[ouroboros] ui_language`**: Controls both launcher and in-game `F1` UI language (`en-US` default).
- **`[system] language`**: Controls in-game text independently (`BritishEnglish` default for English game text). Spoken audio language is configured inside the game's own options menu.

See [docs/runtime-defaults.ini](runtime-defaults.ini) for the reference baseline template.
