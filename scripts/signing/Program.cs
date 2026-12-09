using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text.Json;

return Run(args);

static int Run(string[] args)
{
    try
    {
        if (Console.IsInputRedirected || Console.IsOutputRedirected)
            throw new InvalidOperationException("Use a private interactive terminal. Input and output redirection are refused.");

        using var identity = WindowsIdentity.GetCurrent();
        var owner = identity.User ?? throw new InvalidOperationException("Cannot determine Windows user.");
        if (args is [var command, var vaultArg, var publicArg, var excludedProject] &&
            command is "new-key" or "export-public")
        {
            var vault = VaultPath(vaultArg, excludedProject);
            var publicPath = CheckedPath(publicArg);
            EnsureOutside(publicPath, vault);
            if (File.Exists(publicPath) || !Directory.Exists(Path.GetDirectoryName(publicPath)))
                throw new InvalidOperationException("Use a new public-key file in an existing directory.");

            using var rsa = RSA.Create(3072);
            if (command == "new-key")
                Initialize(vault, owner, rsa);
            else
                Unlock(vault, owner, rsa);

            WriteNew(publicPath, JsonSerializer.SerializeToUtf8Bytes(PublicRecord(rsa)));
            Console.WriteLine($"Public key SHA-256: {Fingerprint(rsa)}");
            Console.WriteLine("Only the public JSON is needed for approval and embedding.");
            return 0;
        }
        if (args is ["sign", var location, var project, var manifest, var output, var digest, var publicFingerprint])
        {
            var vault = VaultPath(location, project);
            var manifestPath = CheckedPath(manifest);
            var outputPath = CheckedPath(output);
            EnsureOutside(manifestPath, vault);
            EnsureOutside(outputPath, vault);
            if (File.Exists(outputPath)) throw new InvalidOperationException("A pending signature already exists.");
            if (new FileInfo(manifestPath).Length > 4L * 1024 * 1024)
                throw new InvalidOperationException("Manifest is too large.");
            var bytes = File.ReadAllBytes(manifestPath);
            if (!Hash(bytes).Equals(digest, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("Manifest changed after public verification.");

            Console.WriteLine($"Manifest SHA-256: {digest}");
            Console.WriteLine($"Approved publisher key SHA-256: {publicFingerprint}");
            Console.Write("Type SIGN to authorize the exact manifest above: ");
            if (Console.ReadLine() != "SIGN") throw new InvalidOperationException("Signing canceled.");

            using var rsa = RSA.Create();
            Unlock(vault, owner, rsa);
            var fingerprint = Fingerprint(rsa);
            if (!fingerprint.Equals(publicFingerprint, StringComparison.OrdinalIgnoreCase))
                throw new InvalidOperationException("This key is not the approved signing key.");
            var signature = rsa.SignData(bytes, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1);
            if (!rsa.VerifyData(bytes, signature, HashAlgorithmName.SHA256, RSASignaturePadding.Pkcs1))
                throw new InvalidOperationException("Local signature verification failed.");
            WriteNew(outputPath, JsonSerializer.SerializeToUtf8Bytes(new
            {
                key_id = "ouroboros-" + fingerprint[..24],
                algorithm = "rsa-pkcs1-sha256",
                signature = Convert.ToBase64String(signature)
            }));
            Console.WriteLine("Pending detached signature created. The release workflow will verify it.");
            return 0;
        }
        throw new InvalidOperationException("Use the owner-operated release-signing.ps1 workflow.");
    }
    catch (InvalidOperationException e)
    {
        Console.Error.WriteLine(e.Message);
        return 1;
    }
    catch (CryptographicException)
    {
        Console.Error.WriteLine("Key protection or signing failed. Check the passphrase and vault integrity.");
        return 1;
    }
    catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException or System.Security.SecurityException)
    {
        Console.Error.WriteLine($"Owner signing could not complete ({e.GetType().Name}). Verify local storage and access permissions.");
        return 1;
    }
}

static string CheckedPath(string raw)
{
    var path = Path.GetFullPath(raw);
    if (!Path.IsPathFullyQualified(raw) || path.StartsWith(@"\\", StringComparison.Ordinal)
        || path[0] is not ('M' or 'm') || path.Length < 4)
        throw new InvalidOperationException("Choose an absolute local path on M:.");
    for (string? part = path; part != null; part = Path.GetDirectoryName(part))
    {
        try
        {
            if ((File.GetAttributes(part) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidOperationException("Junctions and symbolic links cannot be used for signing.");
        }
        catch (FileNotFoundException) { }
        catch (DirectoryNotFoundException) { }
    }
    return path;
}

static void EnsureOutside(string path, string forbidden)
{
    var relative = Path.GetRelativePath(forbidden, path);
    if (relative == "." || (!Path.IsPathRooted(relative) && relative != ".."
        && !relative.StartsWith(".." + Path.DirectorySeparatorChar, StringComparison.Ordinal)))
        throw new InvalidOperationException("Signing vault must stay separate from source, public files and release artifacts.");
}

static string VaultPath(string raw, string excluded)
{
    var vault = Path.TrimEndingDirectorySeparator(CheckedPath(raw));
    var project = CheckedPath(excluded);
    EnsureOutside(vault, project);
    EnsureOutside(project, vault);
    for (string? parent = vault; parent != null; parent = Path.GetDirectoryName(parent))
    {
        var git = Path.Combine(parent, ".git");
        if (Directory.Exists(git) || File.Exists(git))
            throw new InvalidOperationException("Do not place signing keys inside a Git workspace.");
    }
    if (!new DriveInfo(Path.GetPathRoot(vault)!).DriveFormat.Equals("NTFS", StringComparison.OrdinalIgnoreCase))
        throw new InvalidOperationException("The signing vault requires local NTFS permissions.");
    return vault;
}

static void Initialize(string vault, SecurityIdentifier owner, RSA rsa)
{
    if (Directory.Exists(vault) || File.Exists(vault))
        throw new InvalidOperationException("Choose a new vault path. Existing private keys are never overwritten.");
    if (!Directory.Exists(Path.GetDirectoryName(vault)))
        throw new InvalidOperationException("The vault parent must already exist.");
    var pass = new char[1024];
    var confirmation = new char[1024];
    try
    {
        var used = ReadPassword("New vault passphrase", pass);
        if (used < 16) throw new InvalidOperationException("Use a unique passphrase with at least 16 characters.");
        var repeated = ReadPassword("Confirm passphrase", confirmation);
        if (!pass.AsSpan(0, used).SequenceEqual(confirmation.AsSpan(0, repeated)))
            throw new InvalidOperationException("Passphrases do not match.");
        VaultSecurity.CreateDirectory(vault, owner);
        var key = new FileInfo(CheckedPath(Path.Combine(vault, "publisher-key.encrypted.pk8")));
        var parameters = new PbeParameters(PbeEncryptionAlgorithm.Aes256Cbc, HashAlgorithmName.SHA256, 600_000);
        var encrypted = rsa.ExportEncryptedPkcs8PrivateKey(pass.AsSpan(0, used), parameters);
        try { VaultSecurity.WriteNewKey(key, owner, encrypted); }
        finally { CryptographicOperations.ZeroMemory(encrypted); }
    }
    finally
    {
        CryptographicOperations.ZeroMemory(MemoryMarshal.AsBytes(pass.AsSpan()));
        CryptographicOperations.ZeroMemory(MemoryMarshal.AsBytes(confirmation.AsSpan()));
    }
}

static void Unlock(string vault, SecurityIdentifier owner, RSA rsa)
{
    VaultSecurity.ValidateDirectory(new DirectoryInfo(vault), owner);
    var key = CheckedPath(Path.Combine(vault, "publisher-key.encrypted.pk8"));
    byte[] encrypted;
    using (var stream = new FileStream(key, FileMode.Open, FileAccess.Read, FileShare.Read))
    {
        VaultSecurity.ValidateKey(stream, owner);
        var length = stream.Length;
        if (length is <= 0 or > 32768)
            throw new InvalidOperationException("Unexpected encrypted key file size.");
        encrypted = new byte[(int)length];
        stream.ReadExactly(encrypted);
    }
    var pass = new char[1024];
    try
    {
        var used = ReadPassword("Vault passphrase", pass);
        rsa.ImportEncryptedPkcs8PrivateKey(pass.AsSpan(0, used), encrypted, out var read);
        if (read != encrypted.Length || rsa.KeySize < 3072)
            throw new InvalidOperationException("Unexpected production key format or size.");
    }
    finally
    {
        CryptographicOperations.ZeroMemory(encrypted);
        CryptographicOperations.ZeroMemory(MemoryMarshal.AsBytes(pass.AsSpan()));
    }
}

static int ReadPassword(string label, char[] chars)
{
    Console.Write(label + " (input hidden): ");
    var count = 0;
    while (true)
    {
        var item = Console.ReadKey(intercept: true);
        if (item.Key == ConsoleKey.Enter)
        {
            Console.WriteLine();
            return count;
        }
        if (item.Key == ConsoleKey.Escape)
        {
            Console.WriteLine();
            throw new InvalidOperationException("Canceled by owner.");
        }
        if (item.Key == ConsoleKey.Backspace && count != 0)
            chars[--count] = '\0';
        else if (!char.IsControl(item.KeyChar))
        {
            if (count == chars.Length)
                throw new InvalidOperationException("Passphrase input limit exceeded.");
            chars[count++] = item.KeyChar;
        }
    }
}

static object PublicRecord(RSA rsa)
{
    var key = rsa.ExportParameters(false);
    var sha256 = Fingerprint(rsa);
    return new { algorithm = "rsa-pkcs1-sha256", key_id = "ouroboros-" + sha256[..24], sha256,
        modulus = Convert.ToBase64String(key.Modulus!), exponent = Convert.ToBase64String(key.Exponent!) };
}

static string Fingerprint(RSA rsa) => Hash(rsa.ExportSubjectPublicKeyInfo());
static string Hash(ReadOnlySpan<byte> data) => Convert.ToHexString(SHA256.HashData(data)).ToLowerInvariant();

static void WriteNew(string path, byte[] data)
{
    using var stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
    stream.Write(data);
    stream.Flush(true);
}
