using System.Security.AccessControl;
using System.Security.Principal;

internal static class VaultSecurity
{
    internal static DirectoryInfo CreateDirectory(string path, SecurityIdentifier owner)
    {
        var security = new DirectorySecurity();
        security.SetOwner(owner);
        security.SetAccessRuleProtection(true, false);
        security.AddAccessRule(new FileSystemAccessRule(owner, FileSystemRights.FullControl,
            InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit,
            PropagationFlags.None, AccessControlType.Allow));

        var directory = FileSystemAclExtensions.CreateDirectory(security, path);
        ValidateDirectory(directory, owner);
        return directory;
    }

    internal static void ValidateDirectory(DirectoryInfo directory, SecurityIdentifier owner) =>
        Validate(directory.GetAccessControl(AccessControlSections.Owner | AccessControlSections.Access),
            owner, "Signing vault directory", directory: true, requireProtected: true);

    internal static void WriteNewKey(FileInfo key, SecurityIdentifier owner, ReadOnlySpan<byte> encrypted)
    {
        var security = new FileSecurity();
        security.SetOwner(owner);
        security.SetAccessRuleProtection(true, false);
        security.AddAccessRule(new FileSystemAccessRule(owner, FileSystemRights.FullControl, AccessControlType.Allow));

        // Supply the descriptor at creation so the token's default owner cannot take effect.
        using var stream = key.Create(FileMode.CreateNew, FileSystemRights.FullControl, FileShare.None,
            4096, FileOptions.None, security);
        Validate(stream.GetAccessControl(), owner, "Encrypted signing key file", directory: false, requireProtected: true);
        stream.Write(encrypted);
        stream.Flush(flushToDisk: true);
    }

    internal static void ValidateKey(FileStream stream, SecurityIdentifier owner) =>
        Validate(stream.GetAccessControl(), owner, "Encrypted signing key file", directory: false, requireProtected: false);

    internal static void Validate(FileSystemSecurity security, SecurityIdentifier owner,
        string subject, bool directory, bool requireProtected)
    {
        var descriptor = new RawSecurityDescriptor(security.GetSecurityDescriptorBinaryForm(), 0);
        if (descriptor.Owner is null || !descriptor.Owner.Equals(owner))
            throw new InvalidOperationException($"{subject} must be owned by the current Windows user. Check the owner SID in Windows Security properties.");
        if (requireProtected && (descriptor.ControlFlags & ControlFlags.DiscretionaryAclProtected) == 0)
            throw new InvalidOperationException($"{subject} must have a protected owner-only ACL.");
        if (descriptor.DiscretionaryAcl is null)
            throw new InvalidOperationException($"{subject} is missing an owner-only ACL.");

        var effectiveRights = 0;
        foreach (GenericAce entry in descriptor.DiscretionaryAcl)
        {
            if (entry is not CommonAce rule || rule.AceType != AceType.AccessAllowed ||
                !rule.SecurityIdentifier.Equals(owner))
                throw new InvalidOperationException($"{subject} contains an access rule other than an owner allow rule.");

            if (directory && rule.IsInherited)
                throw new InvalidOperationException($"{subject} contains an inherited access rule.");
            if (!directory && (rule.AceFlags & AceFlags.InheritanceFlags) != 0)
                throw new InvalidOperationException($"{subject} contains invalid file inheritance or propagation flags.");

            if ((rule.AceFlags & AceFlags.InheritOnly) == 0)
                effectiveRights |= rule.AccessMask;
        }

        var fullControl = (int)FileSystemRights.FullControl;
        if ((effectiveRights & fullControl) != fullControl)
            throw new InvalidOperationException($"{subject} must grant the owner effective Full Control.");
    }
}
