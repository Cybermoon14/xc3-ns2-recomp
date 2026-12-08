# Security Policy

## Safe Usage Guidelines

- Use only your own legally obtained, authorized plaintext game inputs and verified upstream toolchains.
- When importing optional controller artwork archives (`ps4buttons.7z`, `ps5buttons.7z`, `xc3_xbox_button_prompts.zip`), the local worker verifies SHA-256 checksums before conversion; do not disable hash verification.
- Review exported diagnostic bundles before sharing them publicly to ensure they do not contain personal directory paths, usernames, saves, or private system details.

## Reporting a Vulnerability

If you discover a security vulnerability in the launcher, local build scripts, archive/input parsers, or runtime code:

- **Do not** publish exploit details or sensitive logs in a public GitHub Issue.
- Use GitHub's private vulnerability reporting feature (if enabled on the repository) or contact the repository maintainer privately with reproduction steps and affected commit hash.
- Never attach proprietary game binaries, keys, or personal credentials to any report.
