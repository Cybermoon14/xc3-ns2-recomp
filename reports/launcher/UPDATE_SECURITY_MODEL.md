# Update security model

## Trust boundary

Discovery uses the unauthenticated GitHub releases API for Cybermoon14/xc3-ns2-recomp. It ignores drafts, stable releases, and previews without a recognized Windows asset. Manifest and archive locations are composed from that fixed repository, the identified release tag and an allowed asset name. Redirects require HTTPS and an approved GitHub host. Release notes are plain text. Rate limits and offline errors leave the existing launcher usable.

The detached envelope identifies an embedded public key ID and the RSA PKCS#1 v1.5 SHA-256 algorithm. The worker verifies the exact published JSON bytes with Windows CNG. Each asset is bound by size and SHA-256, and each replacement is bound by its expected current hash and exact desired hash. SHA-256 identifies bytes. Publisher authenticity depends on the trusted signature.

The candidate ships with an empty production trust store. It never offers executable replacement for unsigned or untrusted manifests. A manual install of a verified release remains available. Production keys are provisioned out of band and never stored with source, ZIP contents, logs or test fixtures.

## Key rotation

A release administrator generates a minimum 2048-bit RSA key offline, preserves the private part in approved key custody, and distributes the public modulus and exponent with a stable key ID. Add the approved public parts to TRUSTED_KEYS and distribute that launcher separately or through a release authenticated by the current key. During transition issue signed releases with the currently trusted key until users obtain the trust-store update. The next release signs with the successor key. Retire the previous key in a subsequent trusted build. A compromised key requires a manual trust-store replacement through an independently verified channel.

The envelope has keys algorithm (rsa-pkcs1-sha256), key_id and signature (strict base64). Sign the byte-exact manifest with an offline RSA SHA-256/PKCS1 signer. Test fixtures generate keys in memory and discard the private parts after use.

## Filesystem isolation

The schema accepts only Windows x64 launcher file replacements with no game, runtime, dependency, migration or cache-invalidation instructions. Signed files must also match the local managed-file policy. Unknown existing bytes block an automatic operation. Portable interpreter files and game and user state are excluded from replacement. The helper starts a fixed local executable and accepts no manifest commands or executable path.

Before extraction the package is scanned for absolute or reserved paths, traversal, duplicates, file ancestors, encryption, links and size violations. During writes the launcher root and relative file paths are checked against symbolic links and reparse points. The same-user security boundary assumes that the running launcher, its executable directory, and local files are free from malicious local modification; ordinary missing, locked and interrupted writes are handled by the transaction. Updates to shared runtime or portable dependencies need separate compatibility rules and a manual full package.

[GitHub releases API](https://docs.github.com/en/rest/releases/releases) · [Microsoft CNG signature verification](https://learn.microsoft.com/en-us/windows/win32/api/bcrypt/nf-bcrypt-bcryptverifysignature)
