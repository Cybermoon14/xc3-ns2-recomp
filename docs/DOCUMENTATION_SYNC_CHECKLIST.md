# Release Documentation Synchronization Checklist

Run this checklist before or immediately after publishing every Project Ouroboros release so public documentation, download links, and repository metadata stay strictly aligned with the published release artifacts.

## 1. Version & Scope Alignment
- [ ] Confirm the three independent version strings:
  - **Launcher version** (e.g., `v0.2.4-preview`)
  - **Native Runtime version** (e.g., `v0.2.0-preview` — only changes on `scope: "launcher+runtime"` releases)
  - **Target Game version** (`3.0.0`, Program ID `040074F013262001`)
- [ ] Verify that every documented feature matches the actual published implementation and evidence (never claim an open issue is fixed or advertise unverified behavior).

## 2. Repository Metadata (GitHub)
- [ ] Review and, if needed, update the GitHub **About** description (`gh repo edit --description ...`) and topics.
- [ ] Confirm the published release has `draft = false`, `prerelease = true` (for preview releases), and all expected assets (`full ZIP`, `launcher-update ZIP` when launcher-scoped, `ouroboros-update-v1.json`, `ouroboros-update-v1.sig`, `SHA256SUMS.txt`).

## 3. Core Markdown Files
- [ ] `README.md`:
  - [ ] Top release badge points to the latest published tag.
  - [ ] Top download banner and **Download & Installation** links point to the latest full Windows x64 ZIP, release tag, and `SHA256SUMS.txt` (never link regular users to the incremental launcher ZIP).
  - [ ] **What's New** summarizes the latest release and recent series highlights accurately.
  - [ ] **About** → *Latest public release* lists the current launcher & runtime versions.
  - [ ] **Features**, **Validation & Known Limitations**, and temporary workarounds for open issues (such as Issue #10) reflect current status honestly.
  - [ ] Preserve existing branding artwork, screenshots, performance benchmarks, upstream credits, licenses, and legal disclaimers.
- [ ] `docs/QUICKSTART.md`: Update full ZIP filename and upgrade instructions to the latest release.
- [ ] `docs/UPDATING.md`: Update launcher/runtime version examples, upgrade steps, and recovery notes.
- [ ] `docs/TROUBLESHOOTING.md`: Update current updater/runtime troubleshooting entries and active temporary workarounds.
- [ ] `docs/COMPATIBILITY.md`: Update verified status, release tag header, and open validation items.
- [ ] `CHANGELOG.md` and `docs/RELEASE_NOTES_<tag>.md`: Confirm accurate entries for the published tag.

## 4. Link, Hygiene & CI Verification
- [ ] Verify every public GitHub release, asset download, `SHA256SUMS.txt`, and issue link returns HTTP 200 (after redirects).
- [ ] Confirm all internal Markdown links (`docs/...`, `LICENSE`, `CREDITS.md`, etc.) resolve to existing files.
- [ ] Run repository hygiene / doc tests (no personal workstation paths, no secrets, no game-derived files).
- [ ] Confirm GitHub Actions CI passes on `main` after pushing.

## 5. Project Handoffs
- [ ] Update `<ProjectRoot>/CURRENT_HANDOFF.md` and `<ProjectRoot>/CONTEXTO_TRANSFERENCIA_ATUAL.md` with the documentation commit hash and verified links.
