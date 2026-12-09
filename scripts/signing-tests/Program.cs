using System.Diagnostics;
using System.Globalization;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;

if (args is not [var scratchParent])
    throw new ArgumentException("Specify an existing local NTFS scratch directory for test keys.");

using var identity = WindowsIdentity.GetCurrent();
var owner = identity.User ?? throw new InvalidOperationException("No current user SID.");
var tokenOwner = identity.Owner ?? throw new InvalidOperationException("No token default owner SID.");
var administrators = new SecurityIdentifier(WellKnownSidType.BuiltinAdministratorsSid, null);
var previousCulture = CultureInfo.CurrentCulture;
var previousUiCulture = CultureInfo.CurrentUICulture;
var root = Path.Combine(Path.GetFullPath(scratchParent), "signing-acl-test-" + Guid.NewGuid().ToString("N"));
if (Directory.Exists(root) || File.Exists(root))
    throw new IOException("Choose a new isolated test path.");
var legacyPath = Path.Combine(root, "legacy.encrypted.pk8");
var keyPath = Path.Combine(root, "fixed.encrypted.pk8");
var passphrase = "synthetic ACL fixture password".AsSpan();
using var rsa = RSA.Create(3072);
var publicKey = rsa.ExportSubjectPublicKeyInfo();
var encrypted = rsa.ExportEncryptedPkcs8PrivateKey(passphrase,
    new PbeParameters(PbeEncryptionAlgorithm.Aes256Cbc, HashAlgorithmName.SHA256, 600_000));

try
{
    CultureInfo.CurrentCulture = CultureInfo.GetCultureInfo("pt-BR");
    CultureInfo.CurrentUICulture = CultureInfo.GetCultureInfo("pt-BR");
    VaultSecurity.CreateDirectory(root, owner);
    var directorySecurity = new DirectoryInfo(root).GetAccessControl();
    var folderRule = Rules(directorySecurity).Single();
    Require(directorySecurity.AreAccessRulesProtected && folderRule.IdentityReference.Equals(owner) &&
        !folderRule.IsInherited && folderRule.FileSystemRights == FileSystemRights.FullControl &&
        folderRule.InheritanceFlags == (InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit) &&
        folderRule.PropagationFlags == PropagationFlags.None, "The folder must be explicitly owner-only.");
    Console.WriteLine("PASS protected vault folder has current SID and inheritable Full Control (pt-BR process culture).");

    // Reproduce the previous generic FileStream write on this exact NTFS volume.
    using (var stream = new FileStream(legacyPath, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        stream.Write(encrypted);
    var legacy = new FileInfo(legacyPath);
    var legacySecurity = legacy.GetAccessControl();
    var legacyRule = Rules(legacySecurity).Single();
    Require(tokenOwner.Equals(legacySecurity.GetOwner(typeof(SecurityIdentifier))), "Windows must use the token default owner.");
    Require(legacyRule.IdentityReference.Equals(owner) && legacyRule.IsInherited &&
        legacyRule.FileSystemRights == FileSystemRights.FullControl, "The legacy ACL must inherit user Full Control.");
    var legacyHash = SHA256.HashData(File.ReadAllBytes(legacyPath));
    if (!tokenOwner.Equals(owner))
    {
        using (var stream = File.OpenRead(legacyPath))
            Reject(() => VaultSecurity.ValidateKey(stream, owner), "key file must be owned");
        Console.WriteLine($"PASS reproduced the rejected legacy key on NTFS (token default owner {tokenOwner.Value}).");

        using var icacls = Process.Start(new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "icacls.exe"))
        {
            UseShellExecute = false,
            RedirectStandardOutput = true,
            ArgumentList = { legacyPath, "/setowner", "*" + owner.Value }
        }) ?? throw new InvalidOperationException("Could not start icacls.exe.");
        var output = icacls.StandardOutput.ReadToEnd();
        icacls.WaitForExit();
        Require(icacls.ExitCode == 0, $"Owner-only metadata recovery failed: {output}");
    }
    else
    {
        var wrongOwner = MakeSecurity(administrators, protect: true);
        wrongOwner.AddAccessRule(new FileSystemAccessRule(owner, FileSystemRights.FullControl, AccessControlType.Allow));
        Reject(() => VaultSecurity.Validate(wrongOwner, owner, "Encrypted signing key file", false, false),
            "key file must be owned");
        Console.WriteLine("PASS default owner is the user in this token; a non-user owner descriptor was rejected.");
    }
    Require(legacyHash.SequenceEqual(SHA256.HashData(File.ReadAllBytes(legacyPath))), "Recovery must preserve every encrypted byte.");
    using (var stream = File.OpenRead(legacyPath)) VaultSecurity.ValidateKey(stream, owner);
    VerifyKey(legacyPath, passphrase, publicKey);
    Console.WriteLine("PASS legacy key with inherited owner-only access exports the same public key after metadata recovery.");

    VaultSecurity.WriteNewKey(new FileInfo(keyPath), owner, encrypted);
    var fixedSecurity = new FileInfo(keyPath).GetAccessControl();
    var fixedRule = Rules(fixedSecurity).Single();
    Require(fixedSecurity.AreAccessRulesProtected && owner.Equals(fixedSecurity.GetOwner(typeof(SecurityIdentifier))) &&
        !fixedRule.IsInherited && fixedRule.InheritanceFlags == InheritanceFlags.None &&
        fixedRule.PropagationFlags == PropagationFlags.None && fixedRule.FileSystemRights == FileSystemRights.FullControl,
        "The corrected key must have a protected, explicit ACL and user ownership on disk.");
    using (var stream = File.OpenRead(keyPath)) VaultSecurity.ValidateKey(stream, owner);
    VerifyKey(keyPath, passphrase, publicKey);
    Console.WriteLine("PASS corrected key is created with an explicit protected owner SID and passes PKCS#8 round-trip.");

    try
    {
        VaultSecurity.WriteNewKey(new FileInfo(keyPath), owner, [1, 2, 3]);
        throw new Exception("An existing key was unexpectedly writable.");
    }
    catch (IOException) { }
    Require(encrypted.SequenceEqual(File.ReadAllBytes(keyPath)), "A second create must preserve original encrypted bytes.");
    Console.WriteLine("PASS a second key creation cannot overwrite existing material.");

    var limited = MakeSecurity(owner, protect: true);
    limited.AddAccessRule(new FileSystemAccessRule(owner, FileSystemRights.Modify, AccessControlType.Allow));
    Reject(() => VaultSecurity.Validate(limited, owner, "Fixture", false, true), "effective Full Control");

    var foreign = MakeSecurity(owner, protect: true);
    foreign.AddAccessRule(new FileSystemAccessRule(owner, FileSystemRights.FullControl, AccessControlType.Allow));
    foreign.AddAccessRule(new FileSystemAccessRule(administrators, FileSystemRights.ReadData, AccessControlType.Allow));
    Reject(() => VaultSecurity.Validate(foreign, owner, "Fixture", false, true), "other than an owner allow");
    foreign.RemoveAccessRuleAll(new FileSystemAccessRule(administrators, FileSystemRights.ReadData, AccessControlType.Allow));
    foreign.AddAccessRule(new FileSystemAccessRule(owner, FileSystemRights.ReadData, AccessControlType.Deny));
    Reject(() => VaultSecurity.Validate(foreign, owner, "Fixture", false, true), "other than an owner allow");
    Console.WriteLine("PASS incomplete rights, foreign grants and deny rules are rejected.");

    var unprotected = new DirectorySecurity();
    unprotected.SetOwner(owner);
    unprotected.AddAccessRule(new FileSystemAccessRule(owner, FileSystemRights.FullControl, AccessControlType.Allow));
    Reject(() => VaultSecurity.Validate(unprotected, owner, "Fixture", true, true), "protected owner-only ACL");
    unprotected.SetAccessRuleProtection(true, false);
    unprotected.ResetAccessRule(new FileSystemAccessRule(owner, FileSystemRights.FullControl,
        InheritanceFlags.ObjectInherit, PropagationFlags.InheritOnly, AccessControlType.Allow));
    Reject(() => VaultSecurity.Validate(unprotected, owner, "Fixture", true, true), "effective Full Control");
    Reject(() => VaultSecurity.Validate(unprotected, owner, "Fixture", false, true), "inheritance or propagation flags");
    var inheritedDirectory = new DirectorySecurity();
    inheritedDirectory.SetSecurityDescriptorSddlForm($"O:{owner.Value}D:P(A;ID;FA;;;{owner.Value})");
    Reject(() => VaultSecurity.Validate(inheritedDirectory, owner, "Fixture", true, true), "inherited access rule");
    Console.WriteLine("PASS unprotected and inherited vault ACLs, inherit-only rights, and file propagation flags are rejected.");
}
finally
{
    CryptographicOperations.ZeroMemory(encrypted);
    CultureInfo.CurrentCulture = previousCulture;
    CultureInfo.CurrentUICulture = previousUiCulture;
    File.Delete(keyPath);
    File.Delete(legacyPath);
    if (Directory.Exists(root)) Directory.Delete(root);
}

static FileSecurity MakeSecurity(SecurityIdentifier owner, bool protect)
{
    var security = new FileSecurity();
    security.SetOwner(owner);
    security.SetAccessRuleProtection(protect, false);
    return security;
}

static IEnumerable<FileSystemAccessRule> Rules(FileSystemSecurity security) =>
    security.GetAccessRules(true, true, typeof(SecurityIdentifier)).OfType<FileSystemAccessRule>();

static void VerifyKey(string path, ReadOnlySpan<char> passphrase, byte[] expectedPublicKey)
{
    var bytes = File.ReadAllBytes(path);
    using var key = RSA.Create();
    key.ImportEncryptedPkcs8PrivateKey(passphrase, bytes, out var count);
    Require(count == bytes.Length && key.ExportSubjectPublicKeyInfo().SequenceEqual(expectedPublicKey),
        "The test credential must produce the same public key.");
}

static void Reject(Action run, string expected)
{
    try { run(); }
    catch (InvalidOperationException e) when (e.Message.Contains(expected, StringComparison.Ordinal)) { return; }
    throw new Exception($"Expected validation to reject: {expected}");
}

static void Require(bool condition, string failure)
{
    if (!condition) throw new Exception(failure);
}
