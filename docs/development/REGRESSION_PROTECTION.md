# Regression protection protocol

Preserve each existing working feature when implementing, improving, or repairing another one. This is a condition of acceptance for every Ouroboros change, including fixes, optimizations, refactors, releases, and transfers between Codex and Antigravity. Obtain explicit owner authorization for an intentional removal or material behavior change.

Read this protocol and the [protected feature registry](PROTECTED_FEATURES.md) before changing code or preparing a candidate. Keep both documents with new branches and worktrees. When starting from an older branch, read the current policy before editing and carry the policy files forward when integrating that branch.

## 1. Establish the baseline and scope

Record the exact objective, files and interfaces involved, dependent protected features, shared settings and resource paths, evidence for the last working state, and risks to check. Keep the record proportional to the change. A small source edit can use a short handoff entry.

Check the branch, commit, working tree, index and existing worktrees. Use the intact current commit as a lightweight rollback checkpoint when the tree is clean. Otherwise preserve attributable changes in an isolated checkpoint or equivalent reviewable record without discarding or committing unrelated owner work. For significant work, also record the executable identity, effective configuration fingerprints, relevant resource manifests and shader pack hash, and location of the verified candidate. Verify the baseline you are relying on before using it for comparison.

Prefer Git checkpoints and small manifests. Keep routine backups below 50 MiB where practical. Keep milestone backups and additional isolated candidate storage within 1 GiB unless the owner authorizes more. Reuse read-only prepared resources and existing verified build artifacts. Avoid full installation copies.

## 2. Preserve shared behavior

Make the smallest necessary change. Preserve callers, configuration and defaults, resource paths, working fallbacks, compatibility with existing data, and independent feature activation. Favor backward-compatible extensions and isolated experiments. Apply selective cache invalidation and keep optional experiments opt-in. Avoid unrelated refactoring, subsystem rewrites, new abstractions, map changes, save format changes, speculative optimization, and general cache refreshes.

Treat generated `fs_romfs_r6.cpp`, `tools/patch_r6_romfs.py`, `tools/patch_nvn_shaders.py`, shader cache and descriptor code, ARH/ARD overlays, controller prompt mounting, guest filesystem and save services, `nxrt.ini`, `controls.ini`, launcher backend and Smart Updater as shared components. Enumerate their consumers and validate affected pairs. Exercise prompts with general mods off and on for shared RomFS changes. Check base and mod shader resolution for cache changes, native and imported saves for persistence changes, and standard 16:9 for display extensions.

Protect frame pacing and CPU, GPU, RAM, VRAM and storage limits. Avoid needless allocations, repeated archive scans, filesystem work per frame, unbounded caches, redundant uploads, corpus regeneration and always-on debug logging. Measure performance in equivalent scenes and settings. Graphical fidelity remains an acceptance requirement.

## 3. Verify candidate completeness

Check the real launcher path and working directory, native executable and DLL identities, effective INI settings, shader pack and catalog, controller artwork and provenance, game mod activations and manifests, save/account mapping, prepared resource mounts, and launcher sidecar. Check available runtime state and logs against the intended selection. Before calling a candidate equivalent, verify the dependencies that make the compared features work.

Classify a discrepancy as source behavior, configuration, missing or mismatched resources, or environment when evidence supports the classification. For example, a wired DualSense with PS5 selected can mount Nintendo fallback when the candidate omitted the local PS5 artwork. Verify artwork location, input hashes, layout, explicit or automatic selection, and the virtual archive bytes before changing the controller implementation. Check glyph appearance after an owner-operated restart. The [graphics recovery validation](../../reports/graphics-recovery/01_VALIDATION_AND_PERFORMANCE.md) records the current example.

## 4. Use impact-based checks and four gates

Select the smallest set of existing automated, native, and manual checks that covers the impact. Ordinary changes should usually need 3–8 checks. Honor the owner's milestone cap. Graphics Recovery R2 permits at most 12 distinct automated or native cases, including parameterized cases already run. Reuse tests, batch related edits, and keep full release validation separate. Add a targeted case only for a specific regression when existing checks leave a gap.

| Gate | Required record |
| --- | --- |
| A — Baseline | Previous working state, evidence and rollback checkpoint |
| B — Implementation | Requested behavior, exact changes and build or documentation verification |
| C — Impacted features | Results for affected existing consumers and interfaces, with skips and uncertainty |
| D — Owner acceptance | Gameplay or UI evidence when needed to establish the outcome |

Compilation verifies buildability. A fixture verifies its exercised path. Shader validation verifies structure. Resource import verifies an import path. Visual behavior, input feel, real saves, and FPS require the corresponding runtime evidence. Record insufficient coverage as pending instead of extending a capped run. Keep a candidate with an unresolved affected regression experimental or incomplete.

## 5. Respond to a regression

Stop expanding the feature. Preserve the failing candidate, relevant logs and effective settings. Compare the last working checkpoint's source, resources and environment. Correct the smallest established cause and verify both behaviors. If a safe correction is unavailable, preserve the experiment separately and selectively restore the affected feature in the candidate. Keep fallback and independent activation available. Avoid destructive Git resets, silent disabling, and discarding unrelated changes.

## 6. Coordinate changes and protect production

Use the ordinary checkout for one active development task. If parallel work is necessary, assign each agent its own branch and isolated checkout. Before integration, inspect both histories, review overlapping changes in protected systems, retain the working behavior, and validate the combination. Keep installation hotfixes and graphics or other development workflows separate.

Keep development outputs and temporary files on M:. Owner authorization is required to modify production, overwrite personal saves, extract the source NUP, reinstall or recompile the whole game, regenerate the full shader corpus, start actual gameplay, change global Windows settings or PATH, access private signing keys, publish releases or change public tags, force-push, upload private diagnostics, or distribute proprietary or unauthorized community assets. Treat `M:\Nova pasta` as read-only under the normal workflow.

## 7. Update evidence and close the milestone

Update the authoritative `CURRENT_HANDOFF.md`, `CONTEXTO_TRANSFERENCIA_ATUAL.md`, and relevant registry rows at implementation milestones. Keep historical evidence. Record scope, starting checkpoint, final commit, modified components, protected features affected, checks actually run, confirmed behavior, known regressions, validation gaps, candidate and rollback reference. Separate private artifact details from the versioned registry.

A milestone can be accepted after the requested scope is delivered, affected existing behavior is preserved, applicable gates pass, no known introduced regression remains in the accepted build, and evidence and rollback are available. A handoff may record a prepared candidate and its open owner checks without granting acceptance.
