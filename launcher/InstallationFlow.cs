using System.ComponentModel;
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
        bool BundledToolchain,
        bool ReadyForNativeBuild,
        bool ReadyToProvision,
        bool NeedsOfflineLocalSetup,
        List<string> MissingSystem,
        List<ProvisionItem> MissingProvisionable,
        int EstimatedDownloadMib,
        Dictionary<string, string?> Detected,
        string? ToolchainJson,
        string? Error);

    private sealed record ErrorDiagnostic(string Category, string Suggestion);

    private sealed record InstallErrorInfo(
        string Stage,
        string Category,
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
    private bool depAuthForUpgrade;
    private string lastInstallLogPath = "";
    private long? validatedResidentBytes;
    private string? validatedKind;

    private string ResolvePythonExecutable()
    {
        // 1. Prefer bundled portable Python 3.11 inside toolchain/python/python.exe
        var bundled = Path.Combine(AppContext.BaseDirectory, "toolchain", "python", "python.exe");
        if (File.Exists(bundled)) return Path.GetFullPath(bundled);

        // 2. Explicit configured override
        if (!string.IsNullOrWhiteSpace(paths.Python) && File.Exists(paths.Python)) return paths.Python;

        // 3. Host PATH (excluding Microsoft Store WindowsApps stub)
        foreach (var pathDir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            var probe = Path.Combine(pathDir.Trim(), "python.exe");
            if (File.Exists(probe) && !probe.Contains("WindowsApps", StringComparison.OrdinalIgnoreCase)) return probe;
        }

        // 4. Standard user/system Python 3.11+ locations
        var localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string[] candidates =
        [
            Path.Combine(localApp, "Programs", "Python", "Python311", "python.exe"),
            Path.Combine(localApp, "Programs", "Python", "Python312", "python.exe"),
            Path.Combine(localApp, "Programs", "Python", "Python313", "python.exe"),
            @"C:\Python311\python.exe",
            @"C:\Python312\python.exe"
        ];
        foreach (var c in candidates)
            if (File.Exists(c)) return c;
        return string.IsNullOrWhiteSpace(paths.Python) ? "python" : paths.Python;
    }

    private static string? ResolvePowerShellExecutable()
    {
        // Prefer PowerShell 7 if present, fall back seamlessly to built-in Windows PowerShell 5.1
        foreach (var pathDir in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries))
        {
            var probe = Path.Combine(pathDir.Trim(), "pwsh.exe");
            if (File.Exists(probe)) return probe;
        }
        var sysRoot = Environment.GetEnvironmentVariable("SystemRoot") ?? @"C:\Windows";
        string[] candidates =
        [
            @"C:\Program Files\PowerShell\7\pwsh.exe",
            @"C:\Program Files\PowerShell\7-preview\pwsh.exe",
            Path.Combine(sysRoot, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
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

    private void AppendUiLogLine(string line)
    {
        AppendPersistentLog(line);
        const int MaxUiLogChars = 60000;
        const int KeepUiLogChars = 45000;
        log.AppendLine(line);
        if (log.Length > MaxUiLogChars)
        {
            var text = log.ToString();
            int start = Math.Max(0, text.Length - KeepUiLogChars);
            int nl = text.IndexOf('\n', start);
            if (nl >= 0 && nl + 1 < text.Length) start = nl + 1;
            log.Clear();
            log.AppendLine("[... older log lines trimmed in view; full log in logs/install-diagnostics.log ...]");
            log.Append(text, start, text.Length - start);
        }
        if (logControl != null) { logControl.Text = log.ToString(); logControl.ScrollToEnd(); }
        UpdateLiveProgressFromLine(line);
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

        var stageM = Regex.Match(trimmed, @"^\[STAGE\s+(\d+)/(\d+)\]\s*(.+)$");
        if (stageM.Success)
        {
            int idx = Math.Clamp(int.Parse(stageM.Groups[1].Value, CultureInfo.InvariantCulture) - 1, 0, 5);
            installStageIndex = idx;
            installCurrentStage = $"{idx + 1}. {stageM.Groups[3].Value.Trim()}";
            installCurrentOp = stageM.Groups[3].Value.Trim();
            installMeasurableProgress = null;
            Build();
            return;
        }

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

    private void SetInstallError(string stage, string message, int exitCode, string detail, ErrorDiagnostic diag, Func<Task>? retry = null)
    {
        lastInstallError = new InstallErrorInfo(stage, diag.Category, message, exitCode, detail, diag.Suggestion, retry);
        statusText = $"{stage} failed [{diag.Category}] (exit {exitCode}): {message}";
        statusIsError = true;
        AppendPersistentLog($"ERROR [{stage}] category={diag.Category} exit={exitCode}: {message}\n{detail}");
        Build();
        Viewport.ScrollToTop();
    }

    private void SetInstallError(string stage, string message, int exitCode, string detail, string suggestion, Func<Task>? retry = null)
        => SetInstallError(stage, message, exitCode, detail, new ErrorDiagnostic("Installation Error", suggestion), retry);

    private static ErrorDiagnostic ClassifyInstallError(string detail, int exitCode = -1, Exception? launchException = null)
    {
        var lower = (detail ?? "").ToLowerInvariant();

        if (lower.Contains("dependency download failed") || lower.Contains("invalid dependency manifest") ||
            lower.Contains("http 404") || lower.Contains("curl: (22)") || lower.Contains("returned error: 404"))
            return new("Dependency Download Error", "Check the official dependency URL and HTTP status in the error details. Verify your connection or install the matching official dependency locally, then click Retry.");
        if (lower.Contains("toolchain validation"))
            return new("Toolchain Validation Error", "Review the named component in the diagnostics. Keep your data and verified dependencies, repair the affected component, then retry.");

        if (lower.Contains("python dependency preflight") || lower.Contains("modulenotfounderror"))
            return new("Missing Python Dependency", "Extract the complete updated preview ZIP into a launcher folder, then retry using the same game source and installation destination. Keep the existing _toolchain directory.");

        // 1. Genuine Missing Python (ONLY when process spawn failed for python, NEVER when Python printed a traceback!)
        if (launchException is Win32Exception && lower.Contains("python"))
            return new("Missing Python", "Re-extract the complete release ZIP (which bundles portable Python 3.11 under toolchain\\python) or verify python.exe is accessible.");
        if ((lower.Contains("python.exe was not found") || lower.Contains("cannot start python worker")) && !lower.Contains("traceback (most recent call last)"))
            return new("Missing Python", "Re-extract the complete release ZIP so toolchain\\python\\python.exe is present, then click Retry.");

        // 2. Unsupported Python version
        if (lower.Contains("python 3.11") && (lower.Contains("requires") || lower.Contains("unsupported") || lower.Contains("too old")))
            return new("Unsupported Python Version", "Use the bundled portable Python 3.11 under toolchain\\python\\python.exe.");

        // 3. Process enumeration failure / running game lock
        if (lower.Contains("processenumerationerror") || lower.Contains("createtoolhelp32snapshot") ||
            lower.Contains("process32firstw") || lower.Contains("process32nextw") || lower.Contains("process enumeration"))
            return new("Process Enumeration Failure", "Windows blocked process enumeration, so Ouroboros safely paused to avoid corrupting a running game. Check antivirus/security rules and click Retry.");
        if (lower.Contains("close xc3"))
            return new("Game Running", "Close Xenoblade Chronicles 3 completely, then click Retry.");

        // 4. Encoding / decoding error
        if (lower.Contains("unicodedecodeerror") || lower.Contains("unicodeencodeerror") ||
            lower.Contains("codec can't decode") || lower.Contains("invalid start byte"))
            return new("Encoding / Decoding Error", "A subprocess emitted non-UTF-8 output for the active Windows code page. Click Copy Diagnostics and share the exact traceback.");

        // 5. Permission / file-lock errors
        if (lower.Contains("permissionerror") || lower.Contains("unauthorizedaccessexception") ||
            lower.Contains("access is denied") || lower.Contains("winerror 5") || lower.Contains("another preparation is using"))
            return new("Permission Error", "Choose a user-writable folder (such as M:\\XenobladeChronicles3), ensure no other installer or antivirus lock holds files open, then click Retry.");

        // 6. Insufficient storage
        if (lower.Contains("insufficient space") || lower.Contains("insufficient free space") ||
            lower.Contains("no space left") || lower.Contains("enospc"))
            return new("Insufficient Storage", "Free disk space on the destination drive (~40 GiB for NUP or ~8 GiB for extracted dumps) or select another drive.");

        // 7. Shader translation / SPIR-V failures
        if (lower.Contains("spirv_harness") || lower.Contains("spirv-val") || lower.Contains("shader parity") ||
            lower.Contains("shader corpus") || lower.Contains("sured"))
            return new("Shader Translation Failure", "Verify your source archives and toolchain\\translator\\spirv_harness.exe integrity, then click Retry to resume from the last valid batch checkpoint.");

        // 7b. NASM / dav1d assembly diagnostics (specific categories before generic Compilation Failure)
        if (lower.Contains("nasm compatibility workspace unavailable"))
            return new("NASM Compatibility Workspace Unavailable", "Ensure the installation drive or C:\\Users\\Public is writable without special characters, then click Retry. Completed stages are preserved.");
        if (lower.Contains("nasm executable is unavailable") || lower.Contains("nasm was not found") ||
            (lower.Contains("nasm") && lower.Contains("failed version check")))
            return new("NASM Unavailable", "Re-extract the complete release ZIP so toolchain\\nasm\\nasm.exe is present and intact, then click Retry.");
        if ((lower.Contains("nasm") || lower.Contains("dav1d") || lower.Contains(".asm:")) &&
            (lower.Contains("path too long") || lower.Contains("filename too long") || lower.Contains("exceeds max_path")))
            return new("NASM Path Too Long", "Move the launcher or installation directory to a shorter path (e.g. D:\\Ouroboros\\Game), then click Retry. Completed stages are preserved.");
        if ((lower.Contains("nasm") || lower.Contains("dav1d") || lower.Contains(".asm:")) &&
            (lower.Contains("unable to open output file") || lower.Contains("unable to open input file") ||
             lower.Contains("unable to stage") || lower.Contains("unable to publish assembled object")))
            return new("NASM Output / Path Failure", "NASM could not access the build path (often caused by special Unicode characters, antivirus locks, or permissions). Update to the latest launcher or use a short ASCII folder, then click Retry. Completed stages are preserved.");
        if (lower.Contains("nasm preflight error") || lower.Contains("nasm_unicode_shim:"))
            return new("NASM Assembly Failure", "Inspect the NASM output via Open Log or Copy Diagnostics. Completed stages are preserved when you click Retry.");

        // 8. Native compilation / linking failures
        if (lower.Contains("clang-cl") || lower.Contains("lld-link") || lower.Contains("cmake") ||
            lower.Contains("ninja") || lower.Contains("lifted-r3") || lower.Contains("compile the generic runtime") ||
            lower.Contains("link.exe") || lower.Contains("glslangvalidator"))
            return new("Compilation Failure", "Inspect the compiler/CMake output via Open Log or Copy Diagnostics. Existing completed checkpoints are preserved when you click Retry.");

        // 9. Invalid game source / destination input
        if (lower.Contains("unsupported") || lower.Contains("program id") || lower.Contains("display version") ||
            lower.Contains("incomplete nup") || lower.Contains("different nup") ||
            (lower.Contains("empty") && lower.Contains("directory")) || lower.Contains("choose a new directory"))
            return new("Invalid Input", "Verify your input is an authorized Xenoblade Chronicles 3 Switch 2 Edition 3.0.0 plaintext .nup or extracted dump (Program ID 040074F013262001) and pick a clean or resumable destination.");

        // 10. Missing / corrupted dependencies or network error
        if (lower.Contains("missing") || lower.Contains("sha-256") || lower.Contains("sha-512") ||
            lower.Contains("download failed") || lower.Contains("toolchain") || lower.Contains("msvc") || lower.Contains("winsdk"))
            return new("Missing Dependencies", "Check your internet connection for official Microsoft SDK/CRT provisioning or re-extract the complete release ZIP, then click Retry.");

        return new("Installation Error", "Review the exact error message via Open Log or Copy Diagnostics, then click Retry.");
    }

    private static string ExtractMeaningfulErrorLine(string detail)
    {
        var lines = (detail ?? "").Split(['\r', '\n'], StringSplitOptions.RemoveEmptyEntries)
            .Select(l => l.Trim())
            .Where(l => l.Length > 0)
            .ToArray();
        if (lines.Length == 0) return "Operation failed without diagnostic output.";
        // For Python tracebacks or native tool fatal errors, prefer the actual fatal/exception line over banner lines.
        for (int i = lines.Length - 1; i >= 0; i--)
        {
            if (Regex.IsMatch(lines[i], @"^[A-Za-z_][A-Za-z0-9_.]*(Error|Exception):"))
                return lines[i];
        }
        for (int i = lines.Length - 1; i >= 0; i--)
        {
            if (lines[i].Contains("fatal:", StringComparison.OrdinalIgnoreCase) ||
                lines[i].Contains("fatal error:", StringComparison.OrdinalIgnoreCase) ||
                lines[i].StartsWith("nasm_unicode_shim:", StringComparison.OrdinalIgnoreCase) ||
                lines[i].StartsWith("NASM preflight error", StringComparison.OrdinalIgnoreCase))
                return lines[i];
        }
        return lines[0];
    }

    private async Task<DependencyStatus> CheckDependenciesAsync()
    {
        if (depCheckBusy) return depStatus ?? new(false, false, false, false, [], [], 0, new(), null, "Check already running.");
        depCheckBusy = true;
        try
        {
            var shell = ResolvePowerShellExecutable();
            var script = Path.Combine(AppContext.BaseDirectory, "launcher", "provision_dependencies.ps1");
            if (shell is null)
            {
                depStatus = new(false, false, false, false, ["powershell"], [], 0, new(), null, "Windows PowerShell executable was not found.");
                return depStatus;
            }
            if (!File.Exists(script))
            {
                depStatus = new(false, false, false, false, [], [], 0, new(), null, $"Missing launcher script: {script}");
                return depStatus;
            }

            var depsRoot = ResolveDepsRoot();
            var psi = new ProcessStartInfo(shell)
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

            using var proc = Process.Start(psi) ?? throw new IOException("Unable to start PowerShell for dependency check.");
            var stdoutTask = proc.StandardOutput.ReadToEndAsync();
            var stderrTask = proc.StandardError.ReadToEndAsync();
            await proc.WaitForExitAsync();
            var stdout = await stdoutTask;
            var stderr = await stderrTask;
            if (proc.ExitCode != 0 || string.IsNullOrWhiteSpace(stdout))
            {
                depStatus = new(false, false, false, false, [], [], 0, new(), null, $"Dependency check failed (exit {proc.ExitCode}): {stderr.Trim()}");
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

            bool bundled = rootEl.TryGetProperty("bundled_toolchain", out var bt) && bt.ValueKind == JsonValueKind.True;
            bool readyNative = rootEl.TryGetProperty("ready_for_native_build", out var rn) && rn.ValueKind == JsonValueKind.True;
            bool readyProv = rootEl.TryGetProperty("ready_to_provision", out var rp) && rp.ValueKind == JsonValueKind.True;
            bool needsOffline = rootEl.TryGetProperty("needs_offline_local_setup", out var no) && no.ValueKind == JsonValueKind.True;
            int estMib = rootEl.TryGetProperty("estimated_download_mib", out var em) && em.TryGetInt32(out int totalMib) ? totalMib : 0;

            depStatus = new DependencyStatus(bundled, readyNative, readyProv, needsOffline, missingSys, provItems, estMib, det, tcJson, null);
            return depStatus;
        }
        catch (Exception ex)
        {
            depStatus = new(false, false, false, false, [], [], 0, new(), null, ex.Message);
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
        var shell = ResolvePowerShellExecutable();
        if (shell is null)
        {
            SetInstallError("Dependency Provisioning", "Windows PowerShell executable is not available.", -1,
                "Neither pwsh.exe nor Windows PowerShell 5.1 was found.",
                ClassifyInstallError("missing powershell"), () => InstallGameAsync(authorizedProvision: true));
            return null;
        }
        var script = Path.Combine(AppContext.BaseDirectory, "launcher", "provision_dependencies.ps1");
        if (!File.Exists(script))
        {
            SetInstallError("Dependency Provisioning", "Missing launcher/provision_dependencies.ps1.", -1,
                $"Expected script at: {script}", ClassifyInstallError("missing script"));
            return null;
        }

        operation = new CancellationTokenSource();
        var token = operation.Token;
        installStageIndex = 1;
        installCurrentStage = "2. Dependencies & Preparation";
        installCurrentOp = "Preparing portable toolchain and dependencies…";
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
            var psi = new ProcessStartInfo(shell)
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
                AppendUiLogLine(line);
            }
            await proc.WaitForExitAsync();
            var stderr = (await stderrTask).Trim();
            if (!string.IsNullOrEmpty(stderr)) AppendPersistentLog("STDERR:\n" + stderr);

            if (token.IsCancellationRequested)
            {
                SetInstallError("Dependency Provisioning", "Dependency provisioning was canceled by user.", -1,
                    "Canceled safely. You can click Retry to resume.", new ErrorDiagnostic("Canceled", "Click Retry when ready."),
                    () => InstallGameAsync(authorizedProvision: true));
                return null;
            }
            if (proc.ExitCode != 0 || !File.Exists(outDesc))
            {
                var detail = string.IsNullOrEmpty(stderr) ? log.ToString() : stderr;
                var firstLine = ExtractMeaningfulErrorLine(detail);
                SetInstallError("Dependency Provisioning", firstLine, proc.ExitCode, detail,
                    ClassifyInstallError(detail, proc.ExitCode), () => InstallGameAsync(authorizedProvision: true));
                return null;
            }
            return Path.GetFullPath(outDesc);
        }
        catch (Exception ex)
        {
            SetInstallError("Dependency Provisioning", ex.Message, -1, ex.ToString(),
                ClassifyInstallError(ex.Message, -1, ex), () => InstallGameAsync(authorizedProvision: true));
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

            long requiredDestBytes = isNup
                ? Math.Max(residentBytes, 30L << 30) + (10L << 30)
                : (8L << 30);

            var sysRoot = Path.GetPathRoot(Path.GetTempPath()) ?? @"C:\";
            var sysDrive = new DriveInfo(sysRoot);
            long requiredSysBytes = 2L << 30;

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
                ClassifyInstallError("Close XC3"), () => InstallGameAsync(authorizedProvision));
            return;
        }

        lastInstallError = null;
        depAuthRequested = false;

        if (string.IsNullOrWhiteSpace(gameSource))
        {
            SetInstallError("Input Validation", "No game source selected.", -1,
                "Select your authorized Xenoblade Chronicles 3 Switch 2 Edition 3.0.0 plaintext .nup package or extracted folder first.",
                new ErrorDiagnostic("Invalid Input", "Click 'Select NUP' or 'Select folder' above, then click Install Game."));
            return;
        }
        if (!File.Exists(gameSource) && !Directory.Exists(gameSource))
        {
            SetInstallError("Input Validation", "Selected game source path does not exist.", -1,
                $"Path not found: {gameSource}",
                new ErrorDiagnostic("Invalid Input", "Verify the drive is connected and re-select your NUP file or extracted folder."));
            return;
        }
        if (string.IsNullOrWhiteSpace(destination))
        {
            SetInstallError("Input Validation", "No destination folder selected.", -1,
                "Choose a destination folder (for example, M:\\XenobladeChronicles3) with sufficient free space.",
                new ErrorDiagnostic("Invalid Input", "Click 'Select folder' next to Destination, then click Install Game."));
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
                        log.ToString(), ClassifyInstallError(log.ToString()), () => InstallGameAsync(authorizedProvision));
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
                    diskCheck.Summary, ClassifyInstallError("insufficient space"), () => InstallGameAsync(authorizedProvision));
                return;
            }

            // 3. Detect bundled portable toolchain + existing _toolchain + any missing Microsoft SDK/CRT
            installStageIndex = 1;
            installCurrentStage = "2. Dependencies & Preparation";
            installCurrentOp = "Verifying bundled portable toolchain and destination dependencies…";
            Build();

            var deps = await CheckDependenciesAsync();
            if (!string.IsNullOrWhiteSpace(deps.Error))
            {
                SetInstallError("Dependency Detection", deps.Error, -1, deps.Error,
                    ClassifyInstallError(deps.Error), () => InstallGameAsync(authorizedProvision));
                return;
            }
            if (deps.MissingSystem.Count > 0)
            {
                var sysList = string.Join(", ", deps.MissingSystem);
                SetInstallError("Missing System Prerequisites",
                    $"Required tools are missing: {sysList}",
                    -1,
                    $"Missing tools: {sysList}\nRe-extract the complete self-contained preview ZIP (toolchain\\ directory) or see docs/BUILD.md.",
                    new ErrorDiagnostic("Missing Dependencies", "Re-extract the complete self-contained ZIP archive so the toolchain\\ folder is intact, then click Retry."),
                    () => InstallGameAsync(authorizedProvision));
                return;
            }

            var toolchainPath = deps.ToolchainJson;
            bool needsDownload = deps.MissingProvisionable.Count > 0;
            bool needsLocalSetup = !deps.ReadyForNativeBuild || string.IsNullOrWhiteSpace(toolchainPath) || !File.Exists(toolchainPath);

            if (needsDownload && !authorizedProvision)
            {
                // Pause and request explicit user authorization BEFORE downloading external Microsoft packages!
                depAuthForUpgrade = false;
                depAuthRequested = true;
                installCurrentOp = "Awaiting user authorization to download official Microsoft SDK/CRT components…";
                Build();
                Viewport.ScrollToTop();
                return;
            }

            if (needsDownload || needsLocalSetup)
            {
                // Runs offline local setup (0 MiB downloaded) when only descriptor/bundled archive unpack is needed,
                // or downloads authorized official Microsoft SDK/CRT when needsDownload is true.
                toolchainPath = await ProvisionDependenciesAsync(ResolveDepsRoot());
                if (string.IsNullOrWhiteSpace(toolchainPath)) return;
            }
            else
            {
                AppendPersistentLog($"Reusing existing verified toolchain descriptor: {toolchainPath}");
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
                        ClassifyInstallError(log.ToString()), () => InstallGameAsync(authorizedProvision: true));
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
                ex.Message, -1, ex.ToString(), ClassifyInstallError(ex.ToString(), -1, ex),
                () => InstallGameAsync(authorizedProvision));
        }
        finally
        {
            installFlowActive = false;
            StopElapsedTimer();
            Build();
        }
    }

    private bool IsLegacyRuntime(InstallMarker? marker)
    {
        if (marker == null || integrityFault) return false;
        if (!string.Equals(marker.Mode, "source-build", StringComparison.OrdinalIgnoreCase)) return false;
        var targetRuntime = CurrentRuntimeVersion();
        var targetProfile = CurrentRuntimeProfile();
        if (string.Equals(marker.Runtime_Version, targetRuntime, StringComparison.OrdinalIgnoreCase)
            && string.Equals(marker.Runtime_Profile, targetProfile, StringComparison.OrdinalIgnoreCase))
            return false;
        return true;
    }

    private string InstalledRuntimeLabel(InstallMarker? marker)
    {
        if (marker == null) return "Not installed";
        if (string.Equals(marker.Runtime_Profile, "p3-selective-o2", StringComparison.OrdinalIgnoreCase)
            && (string.Equals(marker.Runtime_Version, "0.2.1-preview", StringComparison.OrdinalIgnoreCase)
                || string.Equals(marker.Runtime_Version, "0.2.2-preview", StringComparison.OrdinalIgnoreCase)))
            return "v0.2.0-preview";
        if (!string.IsNullOrWhiteSpace(marker.Runtime_Version)) return $"v{marker.Runtime_Version}";
        return string.Equals(marker.Mode, "source-build", StringComparison.OrdinalIgnoreCase)
            ? "Legacy (< v0.2.0-preview)"
            : marker.Mode;
    }

    private async Task UpgradeRuntimeAsync(bool authorizedProvision = false)
    {
        if (installFlowActive || operation != null)
        {
            Status("An installation or upgrade operation is already in progress.", error: false);
            return;
        }
        if (AnyGame())
        {
            SetInstallError("Runtime Upgrade", "Xenoblade Chronicles 3 is currently running.", -1,
                "Close xc3.exe before upgrading the native runtime.",
                ClassifyInstallError("Close XC3"), () => UpgradeRuntimeAsync(authorizedProvision));
            return;
        }
        if (string.IsNullOrWhiteSpace(folder) || !Directory.Exists(folder))
        {
            Status("Select an existing installation folder first.", error: true);
            return;
        }

        destination = folder;
        lastInstallError = null;
        depAuthRequested = false;
        installFlowActive = true;
        try
        {
            AppendPersistentLog($"========== RUNTIME UPGRADE START ==========\nInstallation: {folder}\nTarget: v{CurrentRuntimeVersion()}");
            installStageIndex = 1;
            installCurrentStage = "Upgrade Runtime — Dependencies";
            installCurrentOp = "Verifying portable toolchain and destination dependencies…";
            installMeasurableProgress = null;
            Build();

            var deps = await CheckDependenciesAsync();
            if (!string.IsNullOrWhiteSpace(deps.Error))
            {
                SetInstallError("Runtime Upgrade", deps.Error, -1, deps.Error,
                    ClassifyInstallError(deps.Error), () => UpgradeRuntimeAsync(authorizedProvision));
                return;
            }
            if (deps.MissingSystem.Count > 0)
            {
                var sysList = string.Join(", ", deps.MissingSystem);
                SetInstallError("Missing System Prerequisites", $"Required tools are missing: {sysList}", -1,
                    $"Missing tools: {sysList}\nRe-extract the complete preview ZIP so toolchain\\ is intact.",
                    new ErrorDiagnostic("Missing Dependencies", "Re-extract the complete preview ZIP, then click Retry."),
                    () => UpgradeRuntimeAsync(authorizedProvision));
                return;
            }

            var toolchainPath = deps.ToolchainJson;
            bool needsDownload = deps.MissingProvisionable.Count > 0;
            bool needsLocalSetup = !deps.ReadyForNativeBuild || string.IsNullOrWhiteSpace(toolchainPath) || !File.Exists(toolchainPath);

            if (needsDownload && !authorizedProvision)
            {
                depAuthForUpgrade = true;
                depAuthRequested = true;
                installCurrentOp = "Awaiting user authorization to download official Microsoft SDK/CRT components…";
                Build();
                Viewport.ScrollToTop();
                return;
            }

            if (needsDownload || needsLocalSetup)
            {
                toolchainPath = await ProvisionDependenciesAsync(ResolveDepsRoot());
                if (string.IsNullOrWhiteSpace(toolchainPath)) return;
            }

            installStageIndex = 2;
            installCurrentStage = $"Upgrade Runtime to v{CurrentRuntimeVersion()}";
            installCurrentOp = "Reusing verified game data, shaders, saves, mods & cold CPU objects; rebuilding hot shards and runtime…";
            installMeasurableProgress = null;
            Build();

            var result = await Run("upgrade-runtime", folder, toolchainPath!);
            if (result is null)
            {
                if (lastInstallError == null)
                {
                    SetInstallError("Runtime Upgrade", "Runtime upgrade did not complete (previous installation was restored).", -1,
                        log.ToString(), ClassifyInstallError(log.ToString()), () => UpgradeRuntimeAsync(authorizedProvision: true));
                }
                return;
            }

            installStageIndex = 6;
            installCurrentStage = $"Runtime Upgraded to v{CurrentRuntimeVersion()}";
            installCurrentOp = $"Verified v{CurrentRuntimeVersion()} runtime activated; saves, mods, and shaders preserved.";
            installMeasurableProgress = 100;
            integrityFault = false;
            lastInstallError = null;
            depAuthRequested = false;
            Store();
            statusText = $"Runtime upgraded to v{CurrentRuntimeVersion()} — saves, mods, and shaders preserved.";
            statusIsError = false;
            AppendPersistentLog("========== RUNTIME UPGRADE SUCCEEDED ==========");
            Go("Home");
        }
        catch (Exception ex)
        {
            SetInstallError("Runtime Upgrade", ex.Message, -1, ex.ToString(),
                ClassifyInstallError(ex.ToString(), -1, ex), () => UpgradeRuntimeAsync(authorizedProvision));
        }
        finally
        {
            installFlowActive = false;
            StopElapsedTimer();
            Build();
        }
    }

    private async void CopyInstallDiagnostics()
    {
        var stage = lastInstallError?.Stage ?? installCurrentStage;
        var detail = lastInstallError?.Message ?? "";
        if (!stage.Contains("Prepare Native Code", StringComparison.OrdinalIgnoreCase) &&
            !detail.Contains("STL1000", StringComparison.OrdinalIgnoreCase) &&
            !detail.Contains("Lifted compiler preflight", StringComparison.OrdinalIgnoreCase) &&
            !detail.Contains("MSVC 14.", StringComparison.OrdinalIgnoreCase))
        {
            CopyOtherInstallDiagnostics();
            return;
        }

        try
        {
            var baseDir = AppContext.BaseDirectory;
            var target = string.IsNullOrWhiteSpace(destination) ? baseDir : Path.GetFullPath(destination.Trim());
            var setup = new ProcessStartInfo(ResolvePythonExecutable())
            {
                WorkingDirectory = baseDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            foreach (var arg in new[] { "-B", "-X", "utf8", paths.Worker, "install-diagnostics", target, baseDir,
                                        stage })
                setup.ArgumentList.Add(arg);

            using var report = Process.Start(setup) ?? throw new IOException("Cannot start the diagnostics worker.");
            var output = report.StandardOutput.ReadToEndAsync();
            var error = report.StandardError.ReadToEndAsync();
            await report.WaitForExitAsync();
            var result = await output;
            await error;
            if (report.ExitCode != 0) throw new IOException($"Diagnostics worker exit {report.ExitCode}.");
            using var document = JsonDocument.Parse(result);
            Clipboard.SetText(JsonSerializer.Serialize(document.RootElement, new JsonSerializerOptions { WriteIndented = true }));
            statusText = "Diagnostics copied to clipboard.";
            statusIsError = false;
        }
        catch (Exception ex)
        {
            statusText = $"Could not copy diagnostics: {ex.Message}";
            statusIsError = true;
        }
        Build();
    }

    private void CopyOtherInstallDiagnostics()
    {
        var sb = new StringBuilder();
        sb.AppendLine("Project Ouroboros — Installation Diagnostics");
        sb.AppendLine($"Launcher Version: {typeof(MainWindow).Assembly.GetName().Version}");
        sb.AppendLine($"Stage: {lastInstallError?.Stage ?? installCurrentStage}");
        if (lastInstallError != null)
        {
            sb.AppendLine($"Category: {lastInstallError.Category}");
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
