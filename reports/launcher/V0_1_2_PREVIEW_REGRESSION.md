# v0.1.2-preview regression scope

The development branch begins at published v0.1.1-preview, commit 490eb7d33bea035cdbe6029643db76e2bc1b3b62. No private history is required. Shader, reference, native runtime and BUG-001 compatibility implementation files remain on that baseline.

- The launcher remains a self-contained Windows x64 WPF application. Update and Steam controls reuse its existing theme and translated catalogs.
- The read-only GitHub discovery smoke check found v0.1.1-preview as the latest published preview. GitHub Issue #1 remains open.
- Full test discovery completed 92 tests with 88 passing and four skipped. The verified portable descriptor was enabled for BUG-001. The final targeted suite passed all 21 updater and Steam tests, including a Windows junction fixture. Home and Updates were rendered by the self-contained launcher with an isolated configuration. Build and compatibility checks use the established portable environment. The new tests use synthetic packets and game and Steam directories. The signature verifier is also tested with an independently generated RSA signature.
- A separate WPF fixture exercised a real parent-process exit, real startup acknowledgment under a signed synthetic update, and a verified rollback after a deliberately invalid synthetic launcher could not start. Fixture preferences and game sentinel data were unchanged.
- The local candidate contains a full package, a changed-file package and a detached-signature-ready manifest. Production signing remains unavailable. The manifest is intentionally unsigned and executable replacement remains gated.
- Scope excludes real Steam writes, real game execution, extraction, installation and generation. Any final real Steam client, runtime or community validation is pending separately.

[Updater architecture](SMART_UPDATER_ARCHITECTURE.md) · [Security model](UPDATE_SECURITY_MODEL.md) · [Rollback validation](UPDATE_ROLLBACK_VALIDATION.md) · [Steam validation](STEAM_INTEGRATION_VALIDATION.md)
