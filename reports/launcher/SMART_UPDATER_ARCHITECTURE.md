# Smart Updater architecture

## Baseline and ownership

The branch starts at published v0.1.1-preview, commit 490eb7d33bea035cdbe6029643db76e2bc1b3b62. The public tag and main agreed. The WPF launcher derives its package root from AppContext.BaseDirectory. The per-user launcher.user.json holds the selected installation, interface language and last play time. Developer sidecars can place that preference beside the executable. Both files are outside updater ownership. MainWindow reads ouroboros-install.json from the selected folder and launches its verified executable with the descriptor's ExeFS, content and media paths.

| Domain | Actual provider | Update boundary |
| --- | --- | --- |
| Launcher | WPF publish files, launcher source, catalogs and owned documentation | Only program files matched by local policy and signed before/after file hashes |
| Original input | source-install.json and the source argument to backend.py | External NUP or extracted content remains read-only |
| Prepared data and compiled runtime | backend.py and clean_install.py | game-input, cpu, link, audit, media, relocations and manifests remain in the game installation |
| Saves, preferences and mods | RuntimeConfig.cs, maintenance.py and native runtime | nxrt.ini, controls.ini, save/account, overlays, launcher.user.json and sidecars remain user-owned |
| Pipeline and build caches | build_shaders.py, native runtime and checkpoints.json | Existing shader packs, pipeline cache, native objects and receipts remain in place |
| Dependency content | toolchain.local.json and pinned portable package | Supported in the full portable ZIP. Automatic replacement of its updater bootstrap or the game toolchain is outside schema 1 |
| Steam | Registry discovery and per-account userdata config directories | Only explicitly confirmed creation, repair or removal of this launcher's shortcut |

## Data flow

The existing WPF shell owns discovery controls, progress, confirmation and localized messages. A worker reached through the existing bundled isolated Python distribution fetches GitHub releases asynchronously. Numeric semver precedence is used across published previews. Published size, notes and timestamp come from GitHub, while executable replacement requires a separately signed exact manifest. Schema 1 accepts launcher-only and full ZIP transport for the same scoped replacements. Signed file records carry their previous identity and their desired identity. Existing bytes with the desired hash are reused.

The launcher root is validated before staging. The same application root holds a private transaction folder so replacements can be atomic. The staged helper is copied from the running local package before closure and uses that package's unchanged portable Python interpreter. A lock serializes mutations. The helper waits for the owning launcher and requires the game to be stopped. It verifies staged bytes, backs up only changed managed files, replaces them, and checks their hashes. The new launcher acknowledges successful initialization using a per-transaction token. Interrupted or unconfirmed transactions restore the previous files. Normal startups guard against encountering mixed state.

An unset production trust store leaves discovery enabled and offers the official release page. It disables executable replacement. The old preview versions migrate by extracting the new ZIP beside the previous launcher and retaining the same selected game installation.

## Steam format and launch path

The Steam adapter reads binary KeyValues with bounded lengths, nesting and known wire types. It retains field order and unrelated records. Only its own identified shortcut is modified. A local backup and atomic replacement protect each account's database. Steam must be closed before a write. The stable executable target uses a lightweight launch mode sharing the existing executable hash and native launch environment. Steam generates or consumes the normal non-Steam shortcut identity. Library art distribution is outside the minimum path. The existing Ouroboros icon is used.