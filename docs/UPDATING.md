# Launcher updates and recovery

## Move from v0.1.0-preview or v0.1.1-preview

1. Close the game and the old launcher. Keep your current game folder and its dependency paths in place.
2. Verify the new portable ZIP against the SHA-256 published with that release.
3. Extract the complete ZIP to a **new launcher folder**. Keep the previous launcher folder until the new launcher has been verified. Some existing toolchain receipts use absolute paths to that old folder.
4. Open the new launcher. It reads the existing per-user selected installation. If needed, select the same installation under **Installation** and use its existing descriptor. Keep the location of your prepared game files.
5. Open **Diagnostics** and verify the installation. An installation whose existing descriptor and artifacts pass verification can be adopted in place. This change in launcher version does not rewrite the source receipt or invalidate prepared data, object receipts, shader caches or toolchain fingerprints. If actual compatibility or integrity checks fail, use the documented repair or resume path to rebuild only affected artifacts.

## Check for future previews

The **Updates** page checks the official GitHub releases feed without a GitHub account. Checking at startup is optional. A check obtains release metadata. Package downloading requires confirmation, and applying an update restarts the launcher.

A signed, compatible release can offer a small changed-file ZIP and an optionally larger full ZIP. Both list their size before confirmation. The full ZIP is also available for manual recovery if the local base fails verification. Release notes are displayed as plain text.

`v0.1.0-preview` and `v0.1.1-preview` do not include an integrated updater. Starting with `v0.1.2-preview`, released launchers embed the approved production public key and verify signed manifests prior to applying updates. Any unsigned or untrusted candidate permits discovery and manual migration while blocking executable replacement.

## Recovery

The updater keeps a durable journal in the launcher directory and backs up only changed managed files. Close other launcher windows and the game before applying or recovering. If applying or starting the replacement fails, the helper restores the previous files. On the next startup an interrupted transaction is recovered before the normal interface opens. Use **Diagnostics** to copy update state, verified hash information and failure codes.

If recovery reports an incomplete rollback, leave the transaction folder intact and open the previous launcher or extract a verified full ZIP to a separate folder. Keep the game folder and all verified toolchain files in place.

Schema 1 covers the launcher. A future update that changes the native runtime, portable bootstrap, or generated-data formats requires separate compatibility rules and may need recompilation.
