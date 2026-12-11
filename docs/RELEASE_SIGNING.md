# Local publisher signing

Production signing is performed by the project owner in a private Windows PowerShell terminal. Close transcripts, screen sharing and terminal recording before opening the key. The software asks for the passphrase by reading un-echoed keystrokes. Passphrases are never arguments, environment variables, clipboard text or chat messages.

## 1. Create or recover the publisher credential

From a private terminal run:

    & '<project-root>\Development\scripts\release-signing.ps1' -Action NewKey

The tool requires a new local NTFS vault outside the project (passed via `-Vault`). It creates an owner-only DACL, generates an RSA 3072-bit key through Windows/.NET cryptography, and saves encrypted PKCS#8 using AES-256-CBC and PBKDF2-HMAC-SHA256 with 600,000 iterations. Choose a unique, high-entropy passphrase of at least 16 characters. The unencrypted private key is not exported. The RSA object and the passphrase buffers are limited to the signing process.

The terminal prints the **public** SHA-256 fingerprint of the DER SubjectPublicKeyInfo. The **public** JSON goes to `<project-root>\Signing\publisher-key.public.json`. Save and independently confirm that fingerprint. Share only the public JSON or its fingerprint. Never share the encrypted key file or the passphrase.

If the vault already exists and its public JSON needs to be reconstructed, choose a new public output filename and run:

    & '<project-root>\Development\scripts\release-signing.ps1' -Action ExportPublic -PublicKey '<project-root>\Signing\publisher-key.recovered.public.json'

Different explicitly named vaults may be used to rotate keys. Do not put a vault below the project, a Git working tree, a release directory, a file sync folder or a network share.

### Recover a key created by the initial Windows signing utility

The first local signer could reject a valid vault after writing the encrypted key. Windows assigned the default owner from the elevated token to the key file, typically the built-in Administrators group. A diagnostic for the folder alone could report the correct owner and ACL.

If inspection confirms this exact case and the existing file grants access only to your account, open a private PowerShell under the same Windows account that created the vault. Run these commands for the exact file. This operation sets the file's owner SID and preserves its existing DACL and encrypted bytes. ExportPublic validates the directory and file again before reading the existing key.

    $key = '<private-vault-dir>\publisher-key.encrypted.pk8'
    $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    & "$env:SystemRoot\System32\icacls.exe" $key /setowner "*$sid"
    if ($LASTEXITCODE -ne 0) { throw 'Could not set the encrypted key file owner.' }
    & '<project-root>\Development\scripts\release-signing.ps1' -Action ExportPublic

At the hidden prompt enter the passphrase originally chosen for the existing key. ExportPublic writes only public parameters and prints the public SHA-256 fingerprint. NewKey is reserved for a new vault path.

## 2. Approve the public key and build

Use the complete fingerprint shown in the owner's terminal. The approval tool recomputes it from the RSA modulus and exponent and changes only the literal public trust map in the updater.

    $fingerprint = 'paste-the-64-character-public-sha256-fingerprint-here'
    & '<project-root>\Development\scripts\release-signing.ps1' -Action EmbedPublic -Fingerprint $fingerprint

Review the diff in launcher/qol_update.py and commit the public-only change. Then build using the committed public trust map:

    & '<project-root>\Development\scripts\release-signing.ps1' -Action Build -Scope Runtime -Version 0.2.0-preview -Fingerprint $fingerprint

Build requires a clean checkout and a new release directory. It builds the WPF launcher, stages the reused portable dependencies, verifies the previous published ZIP against its pinned SHA-256, generates the full ZIP, calculates the incremental delta ZIP (for `-Scope Launcher` releases) or a runtime-migration manifest (for `-Scope Runtime` releases), and creates the unsigned manifest. The default destination is `<project-root>\Releases\v<Version>-signed`. Preflight compares the archived public trust map with the reviewed source, verifies payloads and internal checksums, and rejects private or restricted files. Generated build staging is disposed separately from release files.

For future previews pass the target `-Version`, `-Scope` (`Launcher` or `Runtime`), the published `-Baseline` ZIP and its independently verified `-BaselineSha` to Build, Sign, Seal and Verify. All subcommands use the same trust anchor. Releases with native runtime changes declare `scope: "launcher+runtime"` so older launchers never attempt an incomplete launcher-only replacement.

## 3. Authorize one exact manifest

In the same private terminal run:

    & '<project-root>\Development\scripts\release-signing.ps1' -Action Sign -Fingerprint $fingerprint -ReleaseDirectory '<release-dir>'

Review the public publisher fingerprint and manifest digest displayed by the signer. Type SIGN to authorize those exact bytes and unlock the vault only at the hidden prompt. The owner tool rejects keys with a different public fingerprint. It generates a detached pending signature. The normal updater verifier validates the actual signed manifest and payloads before the workflow promotes the detached signature and writes SHA256SUMS.txt.

Use Verify to repeat the complete public verification with no passphrase:

    & '<project-root>\Development\scripts\release-signing.ps1' -Action Verify -Fingerprint $fingerprint -ReleaseDirectory '<release-dir>'

If the console is interrupted after producing a pending or final signature, Seal re-verifies it and reconstructs the checksum list. It does not replace an existing final signature. If files have changed or fail verification, keep the candidate unpublished and rebuild in a fresh release directory. Never patch a signed ZIP or manifest.

Deliver the full portable ZIP, launcher delta ZIP, ouroboros-update-v1.json, ouroboros-update-v1.sig and SHA256SUMS.txt. Use the unpackaged signing script only for local release engineering. None of these steps uploads files or publishes a release.

## Backup, rotation and revocation

Keep an offline encrypted copy of the PKCS#8 file in owner-controlled storage, preferably on an encrypted removable volume stored separately from the workstation. Store the passphrase separately in the owner's secure password manager. Retain the recorded public fingerprint and restore the encrypted file into a fresh owner-only ACL-protected vault before running ExportPublic. Verify the restored public fingerprint against the original. Losing both the working and backup credentials or losing the passphrase requires key rotation and fresh trust bootstrapping.

For planned rotation, create a separate vault and approve the next public key beside the current one. Transfer trust to clients in a release signed by their current trusted key, or through a separately verified manual launcher installation. Sign with the successor after adoption, then retire the old public key in a separately reviewed trust change. Preserve a known-good installer and previous signed artifact identities.

If a key may be compromised, stop automated release publication. Do not use the suspected key to distribute its own revocation. Re-bootstrap the successor trust from an independently verified manual package. Clients that still trust a compromised key cannot be remotely protected by removing the key from the repository alone. Inform users which trust build to replace.

## Authenticode and update signing

This signature authenticates the launcher updater manifest with the embedded Ouroboros publisher key. Windows Authenticode is a separate certificate-based signature on supported binaries and installers. This workflow does not sign the executable for Windows SmartScreen or supply a Windows code-signing certificate. [Microsoft Authenticode guidance](https://learn.microsoft.com/en-us/windows/win32/seccrypto/using-signtool-to-sign-a-file)
