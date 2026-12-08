using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;

namespace Ouroboros;

public partial class MainWindow
{
    private sealed record ProvisionItem(string Id, string Name, int SizeMib, string Source);

    private sealed record DependencyStatus(
        bool ReadyForNativeBuild,
        bool ReadyToProvision,
        List<string> MissingSystem,
        List<ProvisionItem> MissingProvisionable,
        int EstimatedDownloadMib,
        Dictionary<string, string?> Detected,
        string? ToolchainJson,
        string? Error);

    private sealed record InstallErrorInfo(
        string Stage,
        string Message,
        int ExitCode,
        string Detail,
        string Suggestion,
        Func<Task>? RetryAction);

    // Live installation state (driven strictly by actual backend activity)
    private bool installFlowActive;
    private int installStageIndex = -1; // 0..5
    private string installCurrentStage = "";
    private string installCurrentOp = "";
    private double? installMeasurableProgress; // null => indeterminate (never fabricated!)
    private DateTime? installStartedUtc;
    private DispatcherTimer? elapsedTimer;
    private TextBlock? stageControl;
    private TextBlock? opControl;
    private TextBlock? elapsedControl;
    private ProgressBar? progressControl;
    private InstallErrorInfo? lastInstallError;
    private DependencyStatus? depStatus;
    private bool depCheckBusy;
    private bool depAuthRequested;
    private string lastInstallLogPath = "";
    private long? validatedResidentBytes;
    private string? validatedKind;

    private string ResolvePythonExecutable()
    {
        if (!string.IsNullOrWhiteSpace(paths.Python) && File.Exists(paths.Python)) return paths.Python;
        var localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string[] candidates =
        [
            Path.Combine(localApp, "Programs", "Python", "Python311", "python.exe"),
            Path.Combine(localApp, "Programs", "Python", "Python312", "python.exe"),
            Path.Combine(localApp, "Programs", "Python", "Python313", "python.exe"),
            @"C:\Python311\python.exe",
            @"C:\Python312\python.exe"
        ];
        foreach (var pathDir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            var probe = Path.Combine(pathDir.Trim(), "python.exe");
            if (File.Exists(probe) && !probe.Contains("WindowsApps", StringComparison.OrdinalIgnoreCase)) return probe;
        }
        foreach (var c in candidates)
            if (File.Exists(c)) return c;
        return string.IsNullOrWhiteSpace(paths.Python) ? "python" : paths.Python;
    }

    private static string? ResolvePwshExecutable()
    {
        foreach (var pathDir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            var probe = Path.Combine(pathDir.Trim(), "pwsh.exe");
            if (File.Exists(probe)) return probe;
        }
        string[] candidates =
        [
            @"C:\Program Files\PowerShell\7\pwsh.exe",
            @"C:\Program Files\PowerShell\7-preview\pwsh.exe"
        ];
        foreach (var c in candidates)
            if (File.Exists(c)) return c;
        return null;
    }

    private string ResolveDepsRoot()
    {
        if (!string.IsNullOrWhiteSpace(destination))
            return Path.Combine(destination.Trim(), "_toolchain");
        var appData = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Ouroboros");
        return Path.Combine(appData, "toolchain");
    }

    private string? FindExistingToolchainJson()
    {
        var baseDir = AppContext.BaseDirectory;
        string[] probes =
        [
            Path.Combine(ResolveDepsRoot(), "toolchain.local.json"),
            !string.IsNullOrWhiteSpace(destination) ? Path.Combine(destination.Trim(), "toolchain.local.json") : "",
            Path.Combine(baseDir, "toolchain.local.json"),
            Path.Combine(baseDir, "launcher", "toolchain.local.json")
        ];
        foreach (var p in probes)
            if (!string.IsNullOrWhiteSpace(p) && File.Exists(p)) return Path.GetFullPath(p);
        return null;
    }

    private string ResolveInstallLogPath()
    {
        try
        {
            var targetDir = !string.IsNullOrWhiteSpace(destination)
                ? Path.Combine(destination.Trim(), "logs")
                : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Ouroboros", "logs");
            Directory.CreateDirectory(targetDir);
            lastInstallLogPath = Path.Combine(targetDir, "install-diagnostics.log");
            return lastInstallLogPath;
        }
        catch
        {
            var fallback = Path.Combine(Path.GetTempPath(), "ouroboros-install-diagnostics.log");
            lastInstallLogPath = fallback;
            return fallback;
        }
    }

    private void AppendPersistentLog(string text)
    {
        try
        {
            var logPath = ResolveInstallLogPath();
            File.AppendAllText(logPath, $"[{DateTime.Now:yyyy-MM-dd HH:mm:ss}] {text}{Environment.NewLine}", Encoding.UTF8);
        }
        catch { }
    }

    private void StartElapsedTimer()
    {
        installStartedUtc = DateTime.UtcNow;
        elapsedTimer?.Stop();
        elapsedTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(1) };
        elapsedTimer.Tick += (_, _) =>
        {
            if (installStartedUtc is { } started && elapsedControl != null)
            {
                var dt = DateTime.UtcNow - started;
                elapsedControl.Text = $"Elapsed: {(int)dt.TotalMinutes:D2}:{dt.Seconds:D2}";
            }
        };
        elapsedTimer.Start();
    }

    private void StopElapsedTimer()
    {
        elapsedTimer?.Stop();
        elapsedTimer = null;
    }

    private void UpdateLiveProgressFromLine(string line)
    {
        if (string.IsNullOrWhiteSpace(line)) return;
        var trimmed = line.Trim();

        // Parse structured provisioning markers [PROV k/8]
        var provM = Regex.Match(trimmed, @"^\[PROV\s+(\d+)/(\d+)\]\s*(.+)$");
        if (provM.Success)
        {
            int cur = int.Parse(provM.Groups[1].Value, CultureInfo.InvariantCulture);
            int tot = Math.Max(1, int.Parse(provM.Groups[2].Value, CultureInfo.InvariantCulture));
            installStageIndex = 1;
            installCurrentStage = "2. Dependencies & Preparation";
            installCurrentOp = provM.Groups[3].Value.Trim();
            installMeasurableProgress = Math.Clamp((cur - 1) * 100.0 / tot, 0, 100);
            RefreshLiveProgressWidgets();
            return;
        }

        // Parse structured installation stage markers [STAGE k/6]
        var stageM = Regex.Match(trimmed, @"^\[STAGE\s+(\d+)/(\d+)\]\s*(.+)$");
        if (stageM.Success)
        {
            int idx = Math.Clamp(int.Parse(stageM.Groups[1].Value, CultureInfo.InvariantCulture) - 1, 0, 5);
            installStageIndex = idx;
            installCurrentStage = $"{idx + 1}. {stageM.Groups[3].Value.Trim()}";
            installCurrentOp = stageM.Groups[3].Value.Trim();
            installMeasurableProgress = null; // indeterminate unless sub-stage emits measurable counts
            Build();
            return;
        }

        // Parse measurable sub-progress when backend reports real counts (e.g. "42/153" objects or "batch 10/120")
        var fracM = Regex.Match(trimmed, @"\b(\d+)\s*/\s*(\d+)\b");
        if (fracM.Success && int.TryParse(fracM.Groups[1].Value, out int done) && int.TryParse(fracM.Groups[2].Value, out int total) && total >= 5 && done <= total)
        {
            installMeasurableProgress = Math.Clamp(done * 100.0 / total, 0, 100);
        }

        if (!trimmed.StartsWith("{"))
            installCurrentOp = trimmed.Length > 140 ? trimmed[..140] + "…" : trimmed;

        RefreshLiveProgressWidgets();
    }

    private void RefreshLiveProgressWidgets()
    {
        if (stageControl != null) stageControl.Text = installCurrentStage;
        if (opControl != null) opControl.Text = installCurrentOp;
        if (progressControl != null)
        {
            if (installMeasurableProgress is { } pct)
            {
                progressControl.IsIndeterminate = false;
                progressControl.Minimum = 0;
                progressControl.Maximum = 100;
                progressControl.Value = pct;
            }
            else
            {
                progressControl.IsIndeterminate = true;
            }
        }
    }

    private void SetInstallError(string stage, string message, int exitCode, string detail, string suggestion, Func<Task>? retry = null)
    {
        lastInstallError = new InstallErrorInfo(stage, message, exitCode, detail, suggestion, retry);
        statusText = $"{stage} failed (exit {exitCode}): {message}";
        statusIsError = true;
        AppendPersistentLog($"ERROR [{stage}] exit={exitCode}: {message}\n{detail}");
        Build();
        Viewport.ScrollToTop();
    }

    private static string SuggestFixForError(string detail)
    {
        var lower = detail.ToLowerInvariant();
        if (lower.Contains("close xc3"))
            return "Close Xenoblade Chronicles 3 completely, then click Retry.";
        if (lower.Contains("insufficient space"))
            return "Free disk space on the destination drive (at least 40 GiB for NUP or 8 GiB for extracted dumps) or select another drive.";
        if (lower.Contains("empty") && lower.Contains("directory"))
            return "Choose a clean empty destination folder (or delete partial non-resumable files) and click Retry.";
        if (lower.Contains("msvc") || lower.Contains("build tools") || lower.Contains("clang_cl"))
            return "Install Visual Studio 2022 C++ Build Tools (including C++ Clang Compiler for Windows) from official Microsoft Downloads, then click Check Dependencies.";
        if (lower.Contains("pwsh"))
            return "Install PowerShell 7 (pwsh) from https://github.com/PowerShell/PowerShell/releases, then restart the launcher.";
        if (lower.Contains("python"))
            return "Install Python 3.11+ from https://www.python.org/downloads/windows/ and ensure it is added to PATH.";
        if (lower.Contains("dotnet"))
            return "Install the .NET 10 SDK from https://dotnet.microsoft.com/en-us/download/dotnet/10.0 to compile the local shader translator.";
        if (lower.Contains("sha-256") || lower.Contains("download failed"))
            return "Check your internet connection and click Retry. Partial downloads are discarded automatically.";
        if (lower.Contains("unsupported") || lower.Contains("program id") || lower.Contains("display version"))
            return "Verify that your input is an authorized plaintext Xenoblade Chronicles 3 Nintendo Switch 2 Edition 3.0.0 (Program ID 040074F013262001).";
        return "Inspect the detailed log below or click Copy Diagnostics to review the full error output, then click Retry.";
    }

    private async Task<DependencyStatus> CheckDependenciesAsync()
    {
        if (depCheckBusy) return depStatus ?? new(false, false, [], [], 0, new(), null, "Check already running.");
        depCheckBusy = true;
        try
        {
            var pwsh = ResolvePwshExecutable();
            var script = Path.Combine(AppContext.BaseDirectory, "launcher", "provision_dependencies.ps1");
            if (pwsh is null)
            {
                depStatus = new(false, false, ["pwsh"], [], 0, new(), null, "PowerShell 7 (pwsh.exe) was not found.");
                return depStatus;
            }
            if (!File.Exists(script))
            {
                depStatus = new(false, false, [], [], 0, new(), null, $"Missing launcher script: {script}");
                return depStatus;
            }

            var depsRoot = ResolveDepsRoot();
            var psi = new ProcessStartInfo(pwsh)
            {
                WorkingDirectory = AppContext.BaseDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            psi.ArgumentList.Add("-NoProfile");
            psi.ArgumentList.Add("-ExecutionPolicy");
            psi.ArgumentList.Add("Bypass");
            psi.ArgumentList.Add("-File");
            psi.ArgumentList.Add(script);
            psi.ArgumentList.Add("-CheckOnly");
            psi.ArgumentList.Add("-Json");
            psi.ArgumentList.Add("-DepsRoot");
            psi.ArgumentList.Add(depsRoot);

            using var proc = Process.Start(psi) ?? throw new IOException("Unable to start pwsh.exe for dependency check.");
            var stdoutTask = proc.StandardOutput.ReadToEndAsync();
            var stderrTask = proc.StandardError.ReadToEndAsync();
            await proc.WaitForExitAsync();
            var stdout = await stdoutTask;
            var stderr = await stderrTask;
            if (proc.ExitCode != 0 || string.IsNullOrWhiteSpace(stdout))
            {
                depStatus = new(false, false, [], [], 0, new(), null, $"Dependency check failed (exit {proc.ExitCode}): {stderr.Trim()}");
                return depStatus;
            }

            using var doc = JsonDocument.Parse(stdout);
            var rootEl = doc.RootElement;
            var missingSys = new List<string>();
            if (rootEl.TryGetProperty("missing_system", out var ms) && ms.ValueKind == JsonValueKind.Array)
                foreach (var x in ms.EnumerateArray()) if (x.GetString() is { } s) missingSys.Add(s);

            var provItems = new List<ProvisionItem>();
            if (rootEl.TryGetProperty("missing_provisionable", out var mp) && mp.ValueKind == JsonValueKind.Array)
            {
                foreach (var item in mp.EnumerateArray())
                {
                    provItems.Add(new ProvisionItem(
                        item.TryGetProperty("id", out var id) ? id.GetString() ?? "" : "",
                        item.TryGetProperty("name", out var nm) ? nm.GetString() ?? "" : "",
                        item.TryGetProperty("size_mib", out var sz) && sz.TryGetInt32(out int mib) ? mib : 0,
                        item.TryGetProperty("source", out var sr) ? sr.GetString() ?? "" : ""));
                }
            }

            var det = new Dictionary<string, string?>();
            if (rootEl.TryGetProperty("detected", out var dt) && dt.ValueKind == JsonValueKind.Object)
            {
                foreach (var prop in dt.EnumerateObject())
                {
                    det[prop.Name] = prop.Value.ValueKind switch
                    {
                        JsonValueKind.True => "Ready",
                        JsonValueKind.False => null,
                        JsonValueKind.String => prop.Value.GetString(),
                        _ => null
                    };
                }
            }

            var tcJson = det.TryGetValue("toolchain_json", out var foundTc) && !string.IsNullOrWhiteSpace(foundTc)
                ? foundTc
                : FindExistingToolchainJson();

            bool readyNative = rootEl.TryGetProperty("ready_for_native_build", out var rn) && rn.ValueKind == JsonValueKind.True;
            if (!readyNative && tcJson != null && File.Exists(tcJson) && missingSys.Count == 0 && provItems.Count == 0)
                readyNative = true;
            bool readyProv = rootEl.TryGetProperty("ready_to_provision", out var rp) && rp.ValueKind == JsonValueKind.True;
            int estMib = rootEl.TryGetProperty("estimated_download_mib", out var em) && em.TryGetInt32(out int totalMib) ? totalMib : 0;

            depStatus = new DependencyStatus(readyNative, readyProv, missingSys, provItems, estMib, det, tcJson, null);
            return depStatus;
        }
        catch (Exception ex)
        {
            depStatus = new(false, false, [], [], 0, new(), null, ex.Message);
            return depStatus;
        }
        finally
        {
            depCheckBusy = false;
            Build();
        }
    }

    private async Task<string?> ProvisionDependenciesAsync(string depsRoot)
    {
        var pwsh = ResolvePwshExecutable();
        if (pwsh is null)
        {
            SetInstallError("Dependency Provisioning", "PowerShell 7 (pwsh.exe) is not installed.", -1,
                "pwsh.exe was not found on PATH or under C:\\Program Files\\PowerShell\\7.",
                SuggestFixForError("pwsh"), () => InstallGameAsync(authorizedProvision: true));
            return null;
        }
        var script = Path.Combine(AppContext.BaseDirectory, "launcher", "provision_dependencies.ps1");
        if (!File.Exists(script))
        {
            SetInstallError("Dependency Provisioning", "Missing launcher/provision_dependencies.ps1.", -1,
                $"Expected script at: {script}", "Re-extract the complete release ZIP archive.");
            return null;
        }

        operation = new CancellationTokenSource();
        var token = operation.Token;
        installStageIndex = 1;
        installCurrentStage = "2. Dependencies & Preparation";
        installCurrentOp = "Starting official dependency provisioning…";
        installMeasurableProgress = 0;
        StartElapsedTimer();
        log.Clear();
        lastInstallError = null;
        depAuthRequested = false;
        Build();

        var outDesc = Path.Combine(depsRoot, "toolchain.local.json");
        AppendPersistentLog($"=== PROVISIONING START: DepsRoot={depsRoot} ===");
        try
        {
            var psi = new ProcessStartInfo(pwsh)
            {
                WorkingDirectory = AppContext.BaseDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            psi.ArgumentList.Add("-NoProfile");
            psi.ArgumentList.Add("-ExecutionPolicy");
            psi.ArgumentList.Add("Bypass");
            psi.ArgumentList.Add("-File");
            psi.ArgumentList.Add(script);
            psi.ArgumentList.Add("-DepsRoot");
            psi.ArgumentList.Add(depsRoot);
            psi.ArgumentList.Add("-OutputDescriptor");
            psi.ArgumentList.Add(outDesc);

            using var proc = Process.Start(psi) ?? throw new IOException("Cannot start provision_dependencies.ps1.");
            using var cancelReg = token.Register(() => { try { if (!proc.HasExited) proc.Kill(entireProcessTree: true); } catch { } });
            var stderrTask = proc.StandardError.ReadToEndAsync();
            while (await proc.StandardOutput.ReadLineAsync() is { } line)
            {
                AppendPersistentLog(line);
                if (log.Length < 60000) log.AppendLine(line);
                if (logControl != null) { logControl.Text = log.ToString(); logControl.ScrollToEnd(); }
                UpdateLiveProgressFromLine(line);
            }
            await proc.WaitForExitAsync();
            var stderr = (await stderrTask).Trim();
            if (!string.IsNullOrEmpty(stderr)) AppendPersistentLog("STDERR:\n" + stderr);

            if (token.IsCancellationRequested)
            {
                SetInstallError("Dependency Provisioning", "Dependency provisioning was canceled by user.", -1,
                    "Canceled safely. You can click Retry to resume.", "Click Retry when ready.",
                    () => InstallGameAsync(authorizedProvision: true));
                return null;
            }
            if (proc.ExitCode != 0 || !File.Exists(outDesc))
            {
                var detail = string.IsNullOrEmpty(stderr) ? log.ToString() : stderr;
                var firstLine = detail.Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries).FirstOrDefault() ?? "Provisioning failed.";
                SetInstallError("Dependency Provisioning", firstLine, proc.ExitCode, detail,
                    SuggestFixForError(detail), () => InstallGameAsync(authorizedProvision: true));
                return null;
            }
            return Path.GetFullPath(outDesc);
        }
        catch (Exception ex)
        {
            SetInstallError("Dependency Provisioning", ex.Message, -1, ex.ToString(),
                SuggestFixForError(ex.Message), () => InstallGameAsync(authorizedProvision: true));
            return null;
        }
        finally
        {
            StopElapsedTimer();
            operation?.Dispose();
            operation = null;
            Build();
        }
    }

    private (bool Ok, string Summary, string? ErrorMessage) CheckAffectedDiskSpace(string destPath, bool isNup, long residentBytes)
    {
        try
        {
            var fullDest = Path.GetFullPath(destPath);
            var destRoot = Path.GetPathRoot(fullDest) ?? "";
            var destDrive = new DriveInfo(destRoot);
            if (!destDrive.IsReady)
                return (false, "", $"Destination drive {destRoot} is not ready.");

            // NUP: ~30 GiB staged content + ~3.5 GiB CPU/link/shaders + ~2.5 GiB _toolchain + ~4 GiB transient headroom = ~40 GiB
            // Extracted: ~3.5 GiB CPU/link/shaders + ~2.5 GiB _toolchain + ~2 GiB transient = ~8 GiB
            long requiredDestBytes = isNup
                ? Math.Max(residentBytes, 30L << 30) + (10L << 30)
                : (8L << 30);

            var sysRoot = Path.GetPathRoot(Path.GetTempPath()) ?? @"C:\";
            var sysDrive = new DriveInfo(sysRoot);
            long requiredSysBytes = 2L << 30; // 2 GiB safety margin on system drive

            bool sameDrive = string.Equals(destDrive.Name, sysDrive.Name, StringComparison.OrdinalIgnoreCase);
            var summary = sameDrive
                ? $"{destDrive.Name} {FormatGiB((ulong)destDrive.AvailableFreeSpace)} free (need ~{FormatGiB((ulong)requiredDestBytes)})"
                : $"{destDrive.Name} {FormatGiB((ulong)destDrive.AvailableFreeSpace)} free (need ~{FormatGiB((ulong)requiredDestBytes)}) · {sysDrive.Name} {FormatGiB((ulong)sysDrive.AvailableFreeSpace)} free";

            if (destDrive.AvailableFreeSpace < requiredDestBytes)
                return (false, summary, $"Insufficient free space on {destDrive.Name}: {FormatGiB((ulong)destDrive.AvailableFreeSpace)} available, approximately {FormatGiB((ulong)requiredDestBytes)} required.");
            if (!sameDrive && sysDrive.IsReady && sysDrive.AvailableFreeSpace < requiredSysBytes)
                return (false, summary, $"Insufficient free space on system drive {sysDrive.Name}: {FormatGiB((ulong)sysDrive.AvailableFreeSpace)} available, at least {FormatGiB((ulong)requiredSysBytes)} recommended.");

            return (true, summary, null);
        }
        catch (Exception ex)
        {
            return (false, "", $"Cannot inspect disk space for destination '{destPath}': {ex.Message}");
        }
    }

    private async Task InstallGameAsync(bool authorizedProvision = false)
    {
        if (installFlowActive || operation != null)
        {
            Status("An installation operation is already in progress.", error: false);
            return;
        }
        if (AnyGame())
        {
            SetInstallError("Pre-flight Check", "Xenoblade Chronicles 3 is currently running.", -1,
                "Close xc3.exe before installing or modifying game files.",
                "Close the running game window, then click Retry.", () => InstallGameAsync(authorizedProvision));
            return;
        }

        lastInstallError = null;
        depAuthRequested = false;

        // 0. Validate inputs visibly (NEVER silently ignore!)
        if (string.IsNullOrWhiteSpace(gameSource))
        {
            SetInstallError("Input Validation", "No game source selected.", -1,
                "Select your authorized Xenoblade Chronicles 3 Switch 2 Edition 3.0.0 plaintext .nup package or extracted folder first.",
                "Click 'Select NUP' or 'Select folder' above, then click Install Game.");
            return;
        }
        if (!File.Exists(gameSource) && !Directory.Exists(gameSource))
        {
            SetInstallError("Input Validation", "Selected game source path does not exist.", -1,
                $"Path not found: {gameSource}",
                "Verify the drive is connected and re-select your NUP file or extracted folder.");
            return;
        }
        if (string.IsNullOrWhiteSpace(destination))
        {
            SetInstallError("Input Validation", "No destination folder selected.", -1,
                "Choose a destination folder (for example, M:\\XenobladeChronicles3) with sufficient free space.",
                "Click 'Select folder' next to Destination, then click Install Game.");
            return;
        }

        installFlowActive = true;
        try
        {
            AppendPersistentLog($"========== INSTALL GAME START ==========\nSource: {gameSource}\nDestination: {destination}");

            // 1. Verify Game Data
            installStageIndex = 0;
            installCurrentStage = "1. Verify Game Data";
            installCurrentOp = "Authenticating Program ID 040074F013262001 (v3.0.0)…";
            installMeasurableProgress = null;
            Build();

            var validated = await Run("validate", gameSource);
            if (validated is null)
            {
                if (lastInstallError == null)
                {
                    SetInstallError("Verify Game Data", "Game source verification failed.", -1,
                        log.ToString(), SuggestFixForError(log.ToString()), () => InstallGameAsync(authorizedProvision));
                }
                return;
            }
            validatedKind = validated.Value.TryGetProperty("kind", out var kEl) ? kEl.GetString() : "nup";
            validatedResidentBytes = validated.Value.TryGetProperty("resident_bytes", out var rb) ? rb.GetInt64() : 0;

            // 2. Check disk space across all affected drives
            var isNup = string.Equals(validatedKind, "nup", StringComparison.OrdinalIgnoreCase);
            var diskCheck = CheckAffectedDiskSpace(destination, isNup, validatedResidentBytes ?? 0);
            if (!diskCheck.Ok)
            {
                SetInstallError("Disk Space Check", diskCheck.ErrorMessage ?? "Insufficient disk space.", -1,
                    diskCheck.Summary, SuggestFixForError("insufficient space"), () => InstallGameAsync(authorizedProvision));
                return;
            }

            // 3. Detect dependencies
            installStageIndex = 1;
            installCurrentStage = "2. Dependencies & Preparation";
            installCurrentOp = "Detecting installed build tools and dependencies…";
            Build();

            var deps = await CheckDependenciesAsync();
            if (!string.IsNullOrWhiteSpace(deps.Error))
            {
                SetInstallError("Dependency Detection", deps.Error, -1, deps.Error,
                    SuggestFixForError(deps.Error), () => InstallGameAsync(authorizedProvision));
                return;
            }
            if (deps.MissingSystem.Count > 0)
            {
                var sysList = string.Join(", ", deps.MissingSystem);
                SetInstallError("Missing System Prerequisites",
                    $"Required host build tools are not installed: {sysList}",
                    -1,
                    $"Missing host tools: {sysList}\nInstall Visual Studio 2022 Build Tools (Desktop C++ + Clang), .NET 10 SDK, Python 3.11+, Git, CMake, Ninja, NASM, and PowerShell 7 from official sources (see docs/BUILD.md).",
                    "Install the missing official host tools listed above, then click Retry.",
                    () => InstallGameAsync(authorizedProvision));
                return;
            }

            var toolchainPath = deps.ToolchainJson;
            bool needsProvision = string.IsNullOrWhiteSpace(toolchainPath) || !File.Exists(toolchainPath) || deps.MissingProvisionable.Count > 0;
            if (needsProvision)
            {
                if (!authorizedProvision)
                {
                    // Pause and request explicit user authorization BEFORE downloading anything!
                    depAuthRequested = true;
                    installCurrentOp = "Awaiting user authorization to download official dependencies…";
                    Build();
                    Viewport.ScrollToTop();
                    return;
                }
                toolchainPath = await ProvisionDependenciesAsync(ResolveDepsRoot());
                if (string.IsNullOrWhiteSpace(toolchainPath)) return;
            }

            // 4. Execute full source build (stages 2..6 emitted live by clean_install.py)
            installStageIndex = 1;
            installCurrentStage = "2. Prepare Game Data";
            installCurrentOp = "Launching local installation worker…";
            installMeasurableProgress = null;
            Build();

            var result = await Run("build-install", gameSource, destination, toolchainPath!);
            if (result is null)
            {
                if (lastInstallError == null)
                {
                    SetInstallError(installCurrentStage.Length > 0 ? installCurrentStage : "Installation",
                        "Installation did not complete.", -1, log.ToString(),
                        SuggestFixForError(log.ToString()), () => InstallGameAsync(authorizedProvision: true));
                }
                return;
            }

            // 5. Success -> Enable Play!
            installStageIndex = 6;
            installCurrentStage = "6. Ready to Play";
            installCurrentOp = "Installation verified and ready to play.";
            installMeasurableProgress = 100;
            folder = destination;
            integrityFault = false;
            lastInstallError = null;
            depAuthRequested = false;
            Store();
            statusText = "Installation complete — Xenoblade Chronicles 3 is ready to play!";
            statusIsError = false;
            AppendPersistentLog("========== INSTALL GAME SUCCEEDED ==========");
            Go("Home");
        }
        catch (Exception ex)
        {
            SetInstallError(installCurrentStage.Length > 0 ? installCurrentStage : "Install Game",
                ex.Message, -1, ex.ToString(), SuggestFixForError(ex.Message),
                () => InstallGameAsync(authorizedProvision));
        }
        finally
        {
            installFlowActive = false;
            StopElapsedTimer();
            Build();
        }
    }

    private void CopyInstallDiagnostics()
    {
        var sb = new StringBuilder();
        sb.AppendLine("Project Ouroboros — Installation Diagnostics");
        sb.AppendLine($"Launcher Version: 0.2.0 (v0.1.0-preview)");
        sb.AppendLine($"Stage: {lastInstallError?.Stage ?? installCurrentStage}");
        if (lastInstallError != null)
        {
            sb.AppendLine($"Exit Code: {lastInstallError.ExitCode}");
            sb.AppendLine($"Message: {lastInstallError.Message}");
            sb.AppendLine($"Suggestion: {lastInstallError.Suggestion}");
            sb.AppendLine("--- Details ---");
            sb.AppendLine(lastInstallError.Detail);
        }
        if (log.Length > 0)
        {
            sb.AppendLine("--- Activity Log ---");
            sb.AppendLine(log.ToString());
        }
        try
        {
            Clipboard.SetText(sb.ToString());
            statusText = "Diagnostics copied to clipboard.";
            statusIsError = false;
            Build();
        }
        catch (Exception ex)
        {
            statusText = $"Could not copy diagnostics: {ex.Message}";
            statusIsError = true;
            Build();
        }
    }
}
