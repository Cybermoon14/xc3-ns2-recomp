using System.IO;
using System.IO.Compression;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Security.Cryptography;

namespace Ouroboros;

internal static class NvidiaReconstruction
{
    public const string Version = "2.14.16";
    public const string LicenseUrl = "https://developer.download.nvidia.com/gameworks/NVIDIA-RTX-SDKs-License-23Jan2023.pdf";
    private const string ArchiveUrl = "https://github.com/NVIDIA-RTX/Streamline/releases/download/v2.14.16/streamline-sdk-v2.14.16.zip";
    private const string ArchiveHash = "32041e51db0cab709a271b72a352281b690c2abbd669a827809401a5dd23956b";
    private const long ArchiveSize = 276016170;
    private const string RollbackFile = "previous-dlss-path.txt";
    internal static readonly RuntimeSetting Setting = new("nxrt.ini", "upscale", "dlss_dll", "DLSS DLL path", "");
    private static readonly HttpClient Http = new() { Timeout = TimeSpan.FromMinutes(12) };
    private static readonly string[] Dlls = ["sl.interposer.dll", "sl.common.dll", "sl.dlss.dll", "nvngx_dlss.dll"];
    private static readonly (string Entry, string Hash)[] Bundle =
    [
        ("bin/x64/sl.interposer.dll", "b1d7395aebd7b9722841d64dcf7433680020b6a8e421f851c16d5ba0c2182edf"),
        ("bin/x64/sl.common.dll", "38eea3b4209afc455636ea372b5933d65fcc13becec6c84d101dcfc4d8648f75"),
        ("bin/x64/sl.dlss.dll", "18871eea87c90345da97d8109faa81ea7d5840e8d99b51b55b0e46cfa177f84e"),
        ("bin/x64/nvngx_dlss.dll", "d00b5b0ab29c3ca101b70c3a5ecb3a01b7ef33766a3383a28a18623083e6123e"),
        ("bin/x64/nvngx_dlss.license.txt", "3027f23ca5a46dd9cb8183fbd522983a86f64d7daac5982912bf9f214671f294"),
        ("license.txt", "7b6f23e7d6f3ad6292f9308d2b42cdc3d82ae4e9b2abb55f230279d83bedd43d"),
        ("3rd-party-licenses.md", "cb251639994465f31d2178c16acedf1ff4f9cef1c370a09782ed36d4c86c1dca")
    ];

    private static string Store(string root) => Path.Combine(root, "upscalers", "streamline-managed");

    private static bool IsManaged(string root, string directory) =>
        Path.GetDirectoryName(directory)?.Equals(Store(root), StringComparison.OrdinalIgnoreCase) == true
        && Path.GetFileName(directory).StartsWith(Version + "-", StringComparison.Ordinal);

    public static string? Resolve(string root, string executable, string configured)
    {
        if (configured.Length != 0)
        {
            try
            {
                configured = Path.GetFullPath(configured, root);
                return Directory.Exists(configured) || IsManaged(root, configured)
                    ? configured : Path.GetDirectoryName(configured);
            }
            catch (ArgumentException) { return null; }
            catch (NotSupportedException) { return null; }
        }

        var executableFolder = Path.GetDirectoryName(executable)!;
        var packaged = Path.Combine(executableFolder, "upscalers", "streamline");
        return File.Exists(Path.Combine(packaged, Dlls[0])) ? packaged : executableFolder;
    }

    public static bool FilesPresent(string? directory) =>
        directory != null && Dlls.All(name => File.Exists(Path.Combine(directory, name)));

    public static bool CanRestore(string root, string? directory) =>
        directory != null && IsManaged(root, directory) && File.Exists(Path.Combine(directory, RollbackFile));

    private static bool Matches(string path, string expected)
    {
        using var stream = File.OpenRead(path);
        return Convert.ToHexStringLower(SHA256.HashData(stream)) == expected;
    }

    public static bool Usable(string root, string? directory)
    {
        if (!FilesPresent(directory)) return false;
        if (!IsManaged(root, directory!)) return true;
        try
        {
            return Bundle.Take(Dlls.Length).All(file => Matches(Path.Combine(directory!, Path.GetFileName(file.Entry)), file.Hash));
        }
        catch (IOException) { return false; }
        catch (UnauthorizedAccessException) { return false; }
    }

    private static FileStream Lock(string store)
    {
        Directory.CreateDirectory(store);
        return new FileStream(Path.Combine(store, "install.lock"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
    }

    // The only activation point is the atomic INI write. Staged DLLs are unreachable until it succeeds.
    public static async Task InstallAsync(string root, string? existingArchive, Func<bool> canFinish, CancellationToken cancellationToken)
    {
        var store = Store(root);
        using var lease = Lock(store);
        string configured = RuntimeConfig.Read(root, Setting);
        string previous = CanRestore(root, configured)
            ? File.ReadAllText(Path.Combine(configured, RollbackFile))
            : configured;

        if (existingArchive == null)
        {
            if (CanRestore(root, configured) && Usable(root, configured)) return;
            foreach (var cached in Directory.EnumerateDirectories(store, Version + "-*"))
            {
                if (!CanRestore(root, cached) || File.ReadAllText(Path.Combine(cached, RollbackFile)) != previous || !Usable(root, cached)) continue;
                Activate(root, cached, configured, canFinish);
                return;
            }
        }

        var id = Guid.NewGuid().ToString("N");
        var temporary = Path.Combine(store, ".staging-" + id);
        var destination = Path.Combine(store, Version + "-" + id);
        Directory.CreateDirectory(temporary);
        try
        {
            var archive = existingArchive;
            if (archive == null)
            {
                archive = Path.Combine(temporary, "download.zip");
                using var response = await Http.GetAsync(ArchiveUrl, HttpCompletionOption.ResponseHeadersRead, cancellationToken);
                response.EnsureSuccessStatusCode();
                using var input = await response.Content.ReadAsStreamAsync(cancellationToken);
                using var output = File.Create(archive);
                var buffer = new byte[128 * 1024];
                long remaining = ArchiveSize;
                int read;
                while ((read = await input.ReadAsync(buffer, cancellationToken)) != 0)
                {
                    remaining -= read;
                    if (remaining < 0) throw new InvalidDataException("Unexpected NVIDIA archive size.");
                    await output.WriteAsync(buffer.AsMemory(0, read), cancellationToken);
                }
            }

            if (new FileInfo(archive).Length != ArchiveSize || !Matches(archive, ArchiveHash))
                throw new InvalidDataException("The NVIDIA archive does not match Streamline " + Version + ".");
            using (var zip = ZipFile.OpenRead(archive))
            {
                foreach (var file in Bundle)
                {
                    var entry = zip.GetEntry(file.Entry) ?? throw new InvalidDataException("Missing " + file.Entry);
                    var staged = Path.Combine(temporary, Path.GetFileName(file.Entry));
                    entry.ExtractToFile(staged);
                    if (!Matches(staged, file.Hash)) throw new InvalidDataException("Unexpected file digest for " + file.Entry);
                }
            }
            if (existingArchive == null) File.Delete(archive);
            File.WriteAllText(Path.Combine(temporary, RollbackFile), previous);
            Directory.Move(temporary, destination);
            Activate(root, destination, configured, canFinish);
        }
        finally
        {
            if (Directory.Exists(temporary)) Directory.Delete(temporary, recursive: true);
        }
    }

    public static void Restore(string root, Func<bool> canFinish)
    {
        using var lease = Lock(Store(root));
        var configured = RuntimeConfig.Read(root, Setting);
        if (!CanRestore(root, configured)) throw new InvalidOperationException("No previous DLSS setup is available.");
        Activate(root, File.ReadAllText(Path.Combine(configured, RollbackFile)), configured, canFinish);
    }

    private static void Activate(string root, string path, string expected, Func<bool> canFinish)
    {
        if (path.Contains('\r') || path.Contains('\n') || RuntimeConfig.Read(root, Setting) != expected || !canFinish())
            throw new InvalidOperationException("Graphics settings changed or the game started. Try again after closing the game.");
        RuntimeConfig.Write(root, Setting, path);
    }

    public static string? ReadRenderedMode(string line)
    {
        const string inputMarker = "| scene input ";
        const string outputMarker = " -> reconstruction output ";
        if (!line.Contains("xc3.scene:", StringComparison.Ordinal)) return null;
        int input = line.IndexOf(inputMarker, StringComparison.Ordinal);
        if (input < 0) return null;
        input += inputMarker.Length;
        int output = line.IndexOf(outputMarker, input, StringComparison.Ordinal);
        int mode = line.LastIndexOf(" | ", StringComparison.Ordinal);
        if (output < 0 || mode <= output + outputMarker.Length) return null;
        var active = line[(mode + 3)..].Trim();
        if (!active.StartsWith("DLSS", StringComparison.Ordinal)) return active;
        var sourceSize = line[input..output];
        var resultSize = line[(output + outputMarker.Length)..mode];
        return sourceSize == resultSize ? "DLAA · " + sourceSize : "DLSS SR · " + sourceSize + " → " + resultSize;
    }

    public static void ApplyMissingDependencyFallback(System.Diagnostics.ProcessStartInfo start, string root, string executable, string requested)
    {
        const string envMode = "NXRT_DLSS_UPSCALER";
        const string envDll = "NXRT_UPSCALE_DLSS_DLL";
        if (start.Environment.TryGetValue(envMode, out var overrideMode)) requested = overrideMode ?? requested;
        if (!string.Equals(requested, "dlss", StringComparison.OrdinalIgnoreCase)) return;
        var configured = start.Environment.TryGetValue(envDll, out var overridePath)
            ? overridePath ?? ""
            : RuntimeConfig.Read(root, Setting);
        if (!Usable(root, Resolve(root, executable, configured)))
            start.Environment[envMode] = "taau";
    }

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct DisplayDevice
    {
        public int Size;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)] public string Name;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Description;
        public int Flags;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Id;
        [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 128)] public string Key;
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool EnumDisplayDevices(string? device, uint index, ref DisplayDevice info, uint flags);

    public static string? DetectRtx()
    {
        for (uint index = 0; ; index++)
        {
            var info = new DisplayDevice { Size = Marshal.SizeOf<DisplayDevice>() };
            if (!EnumDisplayDevices(null, index, ref info, 0)) return null;
            if (info.Id.Contains("VEN_10DE", StringComparison.OrdinalIgnoreCase)
                && info.Description.Contains("RTX", StringComparison.OrdinalIgnoreCase)) return info.Description;
        }
    }
}
