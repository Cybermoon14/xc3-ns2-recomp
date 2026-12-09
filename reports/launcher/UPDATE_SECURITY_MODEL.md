# Update security model

## Trust boundary

Discovery uses the unauthenticated GitHub releases API for Cybermoon14/xc3-ns2-recomp. It ignores drafts, stable releases, and previews without a recognized Windows asset. Manifest and archive locations are composed from that fixed repository, the identified release tag and an allowed asset name. Redirects require HTTPS and an approved GitHub host. Release notes are plain text. Rate limits and offline errors leave the existing launcher usable.

The detached envelope identifies an embedded public key ID and the RSA PKCS#1 v1.5 SHA-256 algorithm. The worker verifies the exact published JSON bytes with Windows CNG. Each asset is bound by size and SHA-256, and each replacement is bound by its expected current hash and exact desired hash. SHA-256 identifies bytes. Publisher authenticity depends on the trusted signature.

Production trust is provisioned through the owner-operated release signing workflow. Until an approved public key is embedded and a matching signature has been verified, the candidate is unsigned and executable replacement stays disabled. The tool accepts public RSA modulus and exponent only after independently recomputing the owner's full SHA-256 SubjectPublicKeyInfo fingerprint. A signing test key is never installed as production trust.

## Key rotation

The owner generates RSA 3072 in a private interactive Windows terminal. Only encrypted PKCS#8 is written to the external owner-only NTFS vault. The tool uses AES-256-CBC with PBKDF2-HMAC-SHA256 and 600,000 iterations. Passphrases are read without echo and cleared from mutable buffers. The reproducible build embeds only the verified public parameters with a stable fingerprint-derived key ID. Add the approved public parts to TRUSTED_KEYS and distribute that launcher separately or through a release authenticated by the current key. During transition issue signed releases with the currently trusted key until users obtain the trust-store update. The next release signs with the successor key. Retire the previous key in a subsequent trusted build. A compromised key requires a manual trust-store replacement through an independently verified channel.

The envelope has keys algorithm (rsa-pkcs1-sha256), key_id and signature (strict base64). Sign the byte-exact manifest with an offline RSA SHA-256/PKCS1 signer. Test fixtures generate keys in memory and discard the private parts after use. The workflow rejects an unauthorized signing key, a different package or manifest, and a source/packaged trust mismatch. The updater rechecks the installed version immediately before applying changes. An equal or older release is rejected even if a previously prepared transaction was modified or became stale.

### Vault ACL enforcement

The directory must have a protected, explicit owner-only DACL. The signer compares the Windows account SID against the directory and file owner SIDs directly. It creates each new encrypted key file with explicit ownership and a protected owner-only DACL, verifies the ACL on the open handle before writing, and uses exclusive create-new semantics. Full Control must apply to the object itself. Inherit-only rights, foreign trustees, deny rules and inappropriate file propagation flags are rejected. When opening a legacy key, the signer allows an inherited Full Control entry for the user provided the key is owned by that same SID and the vault directory passes its strict protected-ACL checks. The signer validates the file handle before reading the encrypted bytes.

The initial local signer supplied owner security to the directory but used a default FileStream for the key. On the affected NTFS host this created an owner-only inherited DACL on a file owned by the token's default owner, S-1-5-32-544. The old owner-SID comparison rejected that file after the write. The new signer identifies the specific directory or file that fails. An owner-operated metadata correction was tested on a disposable key, preserving its ciphertext SHA-256 and public key fingerprint. [Windows default token ownership](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-token_owner)

## Filesystem isolation

The schema accepts only Windows x64 launcher file replacements with no game, runtime, dependency, migration or cache-invalidation instructions. Signed files must also match the local managed-file policy. Unknown existing bytes block an automatic operation. Portable interpreter files and game and user state are excluded from replacement. The helper starts a fixed local executable and accepts no manifest commands or executable path.

Before extraction the package is scanned for absolute or reserved paths, traversal, duplicates, file ancestors, encryption, links and size violations. During writes the launcher root and relative file paths are checked against symbolic links and reparse points. The same-user security boundary assumes that the running launcher, its executable directory, and local files are free from malicious local modification; ordinary missing, locked and interrupted writes are handled by the transaction. Updates to shared runtime or portable dependencies need separate compatibility rules and a manual full package. Release packaging omits the byte-pinned CMake Windows Store test certificate shipped in the previous portable dependency archive. The exception applies only to archive comparison. Schema 1 sends no delete instruction and does not modify installed toolchains. The launcher uses the Ninja generator. [CMake template purpose](https://discourse.cmake.org/t/usage-of-windows-temporarykey-pfx/5146)

[GitHub releases API](https://docs.github.com/en/rest/releases/releases) · [Microsoft CNG signature verification](https://learn.microsoft.com/en-us/windows/win32/api/bcrypt/nf-bcrypt-bcryptverifysignature)

[Owner release procedure and key recovery](../../docs/RELEASE_SIGNING.md)
