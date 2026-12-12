# Project Ouroboros — v0.2.5-preview

## Vulkan Stability & Runtime Hotfix (`Launcher v0.2.5-preview` · `Runtime v0.2.1-preview` · `Game v3.0.0`)

This release delivers a stability-focused native runtime update (`v0.2.1-preview`) alongside a launcher update (`v0.2.5-preview`).

### Rendering and stability

- Added Vulkan buffer-access robustness (`robustBufferAccess2`, enabled automatically when supported by the GPU and driver) to mitigate device-loss crashes reported during gameplay.
- Corrected several GPU resource lifetime, deferred destruction, and buffer invalidation issues, including P3 mirror memo invalidation and pending submission ownership.
- Improved graphics pipeline fallback (`[nvn] gpl_async = 0` with parallel prewarm and library compilation preserved) to prevent temporary missing rendering while pipelines are being compiled.
- Improved recovery and diagnostic reporting when a Vulkan device loss occurs, including clean termination (`0x4F42`), localized launcher recovery messaging, and persistent process exit-code logging.
- Kept heavy address-binding diagnostic tracing disabled during normal gameplay (`[gfx] fault_address_bindings = 0`).

### Launcher and compatibility

- Fixed a launcher crash affecting save management previews (`ThemedComboBox` lookup failure) and improved save validation error display.
- Preserved existing save, mod, controller artwork, NVIDIA DLSS/DLAA dependency, Steam integration, and 5-language launcher compatibility.

### Updating Existing Installations (No Full Reinstallation Required)

Because this release updates the native runtime (`v0.2.0-preview` → `v0.2.1-preview`), it is distributed as a signed full portable package (`scope: launcher+runtime`) rather than a launcher-only delta update.

1. Close Xenoblade Chronicles 3 and your previous launcher. Keep your existing game installation folder untouched.
2. Download `xc3-ns2-recomp-v0.2.5-preview-windows-x64.zip` and verify its SHA-256 against `SHA256SUMS.txt`.
3. Extract the archive into a **new, separate portable launcher folder** (do **not** extract over your game installation folder).
4. Open the new `xc3-launcher.exe`, select your existing game installation folder, and click **Upgrade Runtime to v0.2.1-preview**.
5. Your existing prepared game data, 153 verified lifted CPU objects (for `v0.2.0-preview` installs; 128 cold objects for `v0.1.x` installs), sealed base shader pack, compatible pipeline caches, saves, mods, controller artwork, NVIDIA dependencies, and user settings are reused automatically. Only the native runtime is rebuilt and relinked, with automatic transactional rollback if interrupted.

### Known limitations

- Performance optimization remains ongoing (planned for the upcoming P4 optimization phase).
- The Daedal Isle reproduction scenario has passed local gameplay validation on an RTX 3060.
- Confirmation on the reporter's RTX 2070 is still required.
- The first compilation of certain pipelines may produce temporary stutter.
- Stable 60 FPS across all regions and encounters is not guaranteed.

Related issue: #16.

Project Ouroboros — Beyond the limits of Aionios.
