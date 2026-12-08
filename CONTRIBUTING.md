# Contributing to Project Ouroboros

Thank you for your interest in contributing to **Project Ouroboros** (`xc3-ns2-recomp`).

## Core Rules

1. **English Only for Repository Content:** Keep code, comments, commit messages, documentation, issue reports, and pull requests in English. (Localized strings inside `localization/*.json` are an intentional exception.)
2. **Never Upload Copyrighted or Private Data:** Do **not** commit or attach NUP/NSP/XCI packages, ExeFS/RomFS dumps, NSO binaries, lifted game C++, compiled `.obj`/`.exe` game outputs, translated shaders, encryption keys, saves, personal credentials, or third-party `CC BY-NC-ND` controller archives.
3. **Preserve Upstream Attribution and Licensing:** All first-party contributions are submitted under **GPL-3.0**. Preserve original copyright headers and notices when working with upstream dependencies.
4. **Separate Evidence from Hypothesis:** For performance, graphics, or compatibility changes, include exact commands, hardware details, settings, and measured before/after results.

## Development Workflow

1. Fork the repository and create a descriptive feature branch from `main`.
2. Build and verify the launcher and public unit tests locally:
   ```powershell
   python -B -m pip install -r launcher/requirements.txt
   python -B -m unittest discover -s tests -v
   dotnet build launcher/Ouroboros.csproj -c Release --nologo
   ```
3. Ensure no absolute local paths, credentials, or build outputs appear in `git status` or `git diff`.
4. Open a Pull Request clearly describing the change, scope, and test coverage.
