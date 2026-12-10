# Project Ouroboros working agreement

- Use the ordinary Git checkout under M:/Project Ouroboros/Development for a single active development task. When parallel work is necessary, give each agent a separate branch and isolated checkout. Preserve private branch history. The public remote receives only explicitly approved public source.
- Open a dedicated PowerShell with Enter-Development.ps1. Use M: for build output, staging, release artifacts, caches and project TEMP/TMP. Leave global environments and application data in place.
- Preserve the working installation, saves and launch receipts in place. Treat the original NUP on F: as read-only. Use the verified shared M: toolchain.
- Store private evidence and maintenance records outside the public Git working tree. Preserve logs, exact hashes and source pins. Keep private backups below 1 GiB.
- Do not remove the candidates until the user approves the exact cleanup plan. Confirm current path identities, worktree relationships, saved changes and runtime references before removing any directory.
- Use English for source, reports and handoffs. Reproduce failures with targeted fixtures. Launch the game only with the user's authorization.

## Regression protection

- Preserve existing working features as an acceptance requirement. Follow the [regression protection protocol](docs/development/REGRESSION_PROTECTION.md) and consult the [protected feature registry](docs/development/PROTECTED_FEATURES.md) before edits.
- Record the working checkpoint, affected consumers and relevant resource identities before significant changes. Keep the scope small, use impact-based checks within the owner's budget, and record baseline, implementation, affected-feature verification and any required owner acceptance.
- Stop scope expansion if a protected feature regresses. Preserve evidence and recover the feature through a targeted fix or rollback. Update both handoffs and any affected registry rows.
