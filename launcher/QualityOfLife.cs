using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;

namespace Ouroboros;

internal static class QolWorker
{
    private static string Base => AppContext.BaseDirectory;
    internal const string JournalFolder = ".ouroboros-update";

    internal static Process? Start(bool bootstrap, string command, params string[] args)
    {
        var python = Path.Combine(Base, "toolchain", "python", "python.exe");
        var script = bootstrap
            ? Path.Combine(Base, JournalFolder, "bootstrap", "qol_cli.py")
            : Path.Combine(Base, "launcher", "qol_cli.py");
        if (!File.Exists(python) || !File.Exists(script) || Reparse(python) || Reparse(script))
            throw new IOException("The portable updater worker is unavailable.");
        var info = new ProcessStartInfo(python)
        {
            WorkingDirectory = Base, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = !bootstrap, RedirectStandardError = !bootstrap
        };
        foreach (var item in new[] { "-I", "-B", "-X", "utf8", script, command, Base }.Concat(args))
            info.ArgumentList.Add(item);
        return Process.Start(info);
    }

    private static bool Reparse(string path)
    {
        while (!string.IsNullOrEmpty(path))
        {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) return true;
            path = Path.GetDirectoryName(path) ?? "";
        }
        return false;
    }

    internal static async Task<JsonElement> Run(string command, Action<JsonElement>? progress = null, params string[] args)
    {
        using var process = Start(false, command, args) ?? throw new IOException("Cannot start updater worker.");
        var errors = process.StandardError.ReadToEndAsync();
        JsonElement? result = null;
        while (await process.StandardOutput.ReadLineAsync() is { } line)
        {
            using var doc = JsonDocument.Parse(line);
            if (doc.RootElement.TryGetProperty("progress", out _)) progress?.Invoke(doc.RootElement);
            else result = doc.RootElement.Clone();
        }
        await process.WaitForExitAsync();
        await errors;
        return result ?? throw new IOException("The updater worker returned no result.");
    }

    internal static JsonElement ReadJournal()
    {
        try
        {
            var path = Path.Combine(Base, JournalFolder, "journal.json");
            if (!File.Exists(path)) return default;
            if (Reparse(path)) throw new IOException("The updater journal is a reparse point.");
            using var doc = JsonDocument.Parse(File.ReadAllBytes(path));
            return doc.RootElement.Clone();
        }
        catch (FileNotFoundException) { return default; }
    }

    internal static string Text(JsonElement obj, string name, string fallback = "") =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
            ? value.GetString() ?? fallback : fallback;

    internal static void Acknowledge(string token) =>
        RuntimeConfig.AtomicText(Path.Combine(Base, JournalFolder, "ack.json"), JsonSerializer.Serialize(new { token }));
}

public partial class MainWindow
{
    private JsonElement updateInfo;
    private JsonElement steamAccounts;
    private string steamToken = "";
    private string steamCode = "";
    private string steamSummary = "";
    private string updateCode = "";
    private string lastUpdateCheck = "";
    private bool autoCheckUpdates, startingAfterUpdate;
    private bool updateBusy, steamBusy;
    private string? cancelUpdatePath;
    private double updateProgress;
    private string updatePhase = "";

    private static readonly IReadOnlyDictionary<string, string> QolMessages = new Dictionary<string, string>
    {
        ["available"] = "An update is available.",
        ["up_to_date"] = "You have the latest preview.",
        ["no_release"] = "No compatible preview was found.",
        ["offline"] = "GitHub could not be reached. The launcher is available offline.",
        ["api_error"] = "GitHub could not complete the request.",
        ["rate_limited"] = "GitHub rate limit reached. Try again later.",
        ["signing_unavailable"] = "Publisher signing is unavailable. Use the official release page for a manual update.",
        ["unsigned_release"] = "This release has no signed update. Use the official release page.",
        ["bad_signature"] = "The update signature could not be verified.",
        ["incorrect_hash"] = "The downloaded update did not match its verified hash.",
        ["different_base"] = "The update does not match this launcher. Use the official full package.",
        ["incompatible_update"] = "This update requires extracting the full release package and upgrading the runtime.",
        ["runtime_migration_required"] = "This release updates the native runtime. Download and extract the full package, then click Upgrade Runtime (saves, mods, game data, and shaders are preserved).",
        ["downgrade_blocked"] = "An older or equal version cannot replace this launcher.",
        ["insufficient_space"] = "Free more space on the launcher drive and try again.",
        ["game_running"] = "Close the game before updating.",
        ["update_busy"] = "Another update operation is running.",
        ["launcher_busy"] = "Close other launcher windows and try again.",
        ["recovery_required"] = "The launcher needs update recovery.",
        ["canceled"] = "Update canceled.",
        ["steam_accounts"] = "Select a Steam account.",
        ["steam_unavailable"] = "No Steam installation or local account was found.",
        ["steam_running"] = "Close Steam normally before changing shortcuts.",
        ["steam_invalid"] = "Steam shortcuts could not be read safely. The database was preserved.",
        ["steam_duplicate"] = "More than one Ouroboros shortcut already exists.",
        ["steam_added"] = "The Ouroboros shortcut was added.",
        ["steam_updated"] = "The Ouroboros shortcut was updated.",
        ["steam_up_to_date"] = "The Ouroboros shortcut is up to date.",
        ["steam_removed"] = "The Ouroboros shortcut was removed.",
        ["steam_present"] = "The Ouroboros shortcut is already present.",
        ["steam_absent"] = "There is no Ouroboros shortcut for this account.",
        ["operation_failed"] = "The operation failed. See Diagnostics for details."
    };

    private string QolMessage(string code) => T(QolMessages.GetValueOrDefault(code,
        string.IsNullOrEmpty(code) ? "" : "The operation failed. See Diagnostics for details."));

    private string CurrentPackageVersion()
    {
        var info = Read<Dictionary<string, JsonElement>>(Path.Combine(AppContext.BaseDirectory, "BUILD_INFO.json"));
        return info != null && info.TryGetValue("launcher_version", out var version) && version.ValueKind == JsonValueKind.String
            ? version.GetString() ?? "0.2.0-preview" : "0.2.0-preview";
    }

    private TextBlock QolText(string text) => new()
    {
        Text = text, TextWrapping = TextWrapping.Wrap, Foreground = ResBrush("TextPrimaryBrush"),
        Margin = new Thickness(0, 0, 0, 9)
    };

    private async Task CheckUpdates()
    {
        if (updateBusy) return;
        updateBusy = true;
        if (current == "Updates") Build();
        try
        {
            updateInfo = await QolWorker.Run("check");
            updateCode = QolWorker.Text(updateInfo, "code");
            if (updateCode is "available" or "up_to_date" or "no_release" or "signing_unavailable" or "unsigned_release")
            {
                lastUpdateCheck = DateTimeOffset.UtcNow.ToString("O", CultureInfo.InvariantCulture);
                Store();
            }
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or JsonException or System.ComponentModel.Win32Exception)
        {
            updateCode = "operation_failed";
        }
        finally
        {
            updateBusy = false;
            if (current is "Home" or "Updates" or "Diagnostics") Build();
        }
    }

    private void BuildUpdates()
    {
        AddPageHeader("Updates");
        var card = CardSection(Page, T("Launcher updates"), iconPath: Icons.Refresh, elevated: true);
        card.Children.Add(QolText($"{T("Current version")}  ·  {CurrentPackageVersion()}"));
        var tag = QolWorker.Text(updateInfo, "tag");
        if (tag != "")
        {
            card.Children.Add(QolText($"{T("Latest preview")}  ·  {tag}"));
            if (DateTimeOffset.TryParse(QolWorker.Text(updateInfo, "published"), out var published))
                card.Children.Add(QolText($"{T("Published")}  ·  {published.LocalDateTime:g}"));
        }
        if (DateTimeOffset.TryParse(lastUpdateCheck, out var last))
            card.Children.Add(QolText($"{T("Last successful check")}  ·  {last.LocalDateTime:g}"));
        var automatic = new CheckBox
        {
            Content = T("Check for updates at startup"), IsChecked = autoCheckUpdates,
            Foreground = ResBrush("TextPrimaryBrush"), Margin = new Thickness(0, 0, 0, 12)
        };
        automatic.Click += (_, _) => { autoCheckUpdates = automatic.IsChecked == true; Store(); };
        card.Children.Add(automatic);
        if (updateCode != "") card.Children.Add(QolText(QolMessage(updateCode)));
        if (updateInfo.ValueKind == JsonValueKind.Object && updateInfo.TryGetProperty("full_size", out var fullSize)
            && fullSize.ValueKind == JsonValueKind.Number && fullSize.TryGetUInt64(out var bytes))
            card.Children.Add(QolText($"{T("Full package")}  ·  {bytes / 1048576.0:0.00} MiB"));
        var actions = new WrapPanel();
        var check = ActionButton(T("Check for updates"), async () => await CheckUpdates(), "HeroPlayButtonStyle", Icons.Refresh);
        check.IsEnabled = !updateBusy;
        actions.Children.Add(check);
        actions.Children.Add(ActionButton(T("Official releases"), () =>
            Process.Start(new ProcessStartInfo("https://github.com/Cybermoon14/xc3-ns2-recomp/releases") { UseShellExecute = true })));
        if (cancelUpdatePath != null)
            actions.Children.Add(ActionButton(T("Cancel download"), CancelUpdate));
        card.Children.Add(actions);
        if (updateBusy)
        {
            card.Children.Add(QolText(updatePhase == "" ? T("Checking for updates…") : T(updatePhase)));
            card.Children.Add(new ProgressBar
            {
                Height = 8, Maximum = 100, Value = updateProgress, IsIndeterminate = updatePhase == ""
            });
        }
        if (!updateBusy && updateInfo.ValueKind == JsonValueKind.Object && updateInfo.TryGetProperty("choices", out var choices))
        {
            foreach (var item in choices.EnumerateArray())
            {
                var asset = item.Clone();
                var size = FormatGiB(item.GetProperty("size").GetUInt64());
                if (item.GetProperty("size").GetUInt64() < 1024UL * 1024 * 1024)
                    size = $"{item.GetProperty("size").GetUInt64() / 1048576.0:0.00} MiB";
                var kind = QolWorker.Text(item, "kind") == "full" ? T("Full package") : T("Launcher update");
                card.Children.Add(ActionButton($"{T("Download and install")} · {kind} · {size}",
                    async () => await ApplyUpdate(asset, size), "HeroPlayButtonStyle"));
            }
        }
        var notes = QolWorker.Text(updateInfo, "notes");
        if (notes != "") CardSection(Page, T("Release notes")).Children.Add(QolText(notes));
        AddUpdateJournal(Page, includeSteam: false);
    }

    private void CancelUpdate()
    {
        if (cancelUpdatePath == null) return;
        try { File.WriteAllText(cancelUpdatePath, "cancel"); }
        catch (IOException) { updateCode = "operation_failed"; }
    }

    private async Task ApplyUpdate(JsonElement asset, string size)
    {
        if (updateBusy || !Editable)
        {
            updateCode = AnyGame() ? "game_running" : "launcher_busy";
            Build();
            return;
        }
        var message = string.Format(CultureInfo.CurrentCulture, T("Download {0} and restart the launcher to install it?"), size);
        if (MessageBox.Show(this, message, T("Launcher updates"), MessageBoxButton.YesNo,
                            MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes) return;
        updateBusy = true;
        updatePhase = "Downloading";
        updateProgress = 0;
        cancelUpdatePath = Path.Combine(Path.GetTempPath(), $"ouroboros-update-{Guid.NewGuid():N}.cancel");
        Build();
        var stopwatch = Stopwatch.StartNew();
        bool handoff = false;
        try
        {
            var result = await QolWorker.Run("prepare", change =>
            {
                if (stopwatch.ElapsedMilliseconds < 200) return;
                stopwatch.Restart();
                updatePhase = QolWorker.Text(change, "progress") == "Downloading" ? "Downloading" : "Verifying package";
                updateProgress = change.GetProperty("done").GetDouble() * 100 / Math.Max(1, change.GetProperty("total").GetDouble());
                if (current == "Updates") Build();
            }, QolWorker.Text(updateInfo, "tag"), QolWorker.Text(asset, "name"),
                QolWorker.Text(asset, "sha256"), cancelUpdatePath);
            updateCode = QolWorker.Text(result, "code");
            if (updateCode == "staged" && File.Exists(cancelUpdatePath))
                updateCode = "canceled";
            if (updateCode == "staged" && (operation != null || AnyGame()))
                updateCode = AnyGame() ? "game_running" : "launcher_busy";
            if (updateCode == "staged")
            {
                using var helper = QolWorker.Start(true, "apply", Environment.ProcessId.ToString(CultureInfo.InvariantCulture));
                handoff = helper != null;
                if (!handoff) updateCode = "operation_failed";
            }
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or JsonException or System.ComponentModel.Win32Exception)
        {
            updateCode = "operation_failed";
        }
        finally
        {
            try { File.Delete(cancelUpdatePath); } catch (IOException) { }
            cancelUpdatePath = null;
            updateBusy = false;
            updatePhase = "";
        }
        if (handoff) Close();
        else Build();
    }

    internal void ConfirmUpdateStartup(string token)
    {
        startingAfterUpdate = true;
        ContentRendered += async (_, _) =>
        {
            try
            {
                await Dispatcher.InvokeAsync(() => QolWorker.Acknowledge(token),
                    System.Windows.Threading.DispatcherPriority.ApplicationIdle);
                for (int attempt = 0; attempt < 180; ++attempt)
                {
                    if (QolWorker.Text(QolWorker.ReadJournal(), "state") == "Committed")
                    {
                        startingAfterUpdate = false;
                        Build();
                        return;
                    }
                    await Task.Delay(250);
                }
            }
            catch (Exception ex) when (ex is IOException or JsonException or UnauthorizedAccessException) { }
        };
    }

    private void AddHomeIntegrations()
    {
        if (updateCode is "available" or "signing_unavailable" or "unsigned_release")
        {
            var update = CardSection(Page, T("An update is available."), iconPath: Icons.Refresh);
            update.Children.Add(ActionButton(T("Updates"), () => Go("Updates")));
        }
        var area = CardSection(Page, T("Steam shortcut"));
        var actions = new WrapPanel();
        var add = ActionButton(T("Add to Steam"), async () => await FindSteamAccounts(), null, Icons.Folder);
        add.IsEnabled = !steamBusy;
        actions.Children.Add(add);
        area.Children.Add(actions);
        if (!Ready)
            area.Children.Add(QolText(T("Select or complete a ready game installation before launching from Steam.")));
        if (steamCode != "")
        {
            bool steamIsErr = steamCode is "steam_running" or "steam_unavailable" or "steam_invalid" or "steam_duplicate" or "operation_failed";
            var banner = new Border
            {
                Background = steamIsErr ? HexBrush("#2A151E") : HexBrush("#16232B"),
                BorderBrush = steamIsErr ? ResBrush("CrimsonPrimaryBrush") : ResBrush("OuroborosBlueBrush"),
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(8),
                Padding = new Thickness(12, 8, 12, 8),
                Margin = new Thickness(0, 0, 0, 10),
                Child = new TextBlock
                {
                    Text = string.IsNullOrEmpty(steamSummary) ? QolMessage(steamCode) : $"{QolMessage(steamCode)}\n{steamSummary}",
                    TextWrapping = TextWrapping.Wrap,
                    Foreground = steamIsErr ? HexBrush("#F6A4B5") : HexBrush("#D6E8FF")
                }
            };
            area.Children.Add(banner);
        }
        if (steamAccounts.ValueKind == JsonValueKind.Array && steamAccounts.GetArrayLength() != 0)
        {
            var select = new ComboBox { Margin = new Thickness(0, 0, 0, 10), DisplayMemberPath = "Name", SelectedValuePath = "Value" };
            select.ItemsSource = steamAccounts.EnumerateArray().Select((entry, index) =>
                new Choice(QolWorker.Text(entry, "token"), $"{T("Steam account")} {index + 1} · ••••{QolWorker.Text(entry, "suffix")}")).ToList();
            select.SelectedValue = steamToken;
            if (select.SelectedIndex < 0 && select.Items.Count == 1) select.SelectedIndex = 0;
            steamToken = select.SelectedValue as string ?? "";
            select.SelectionChanged += (_, _) => steamToken = select.SelectedValue as string ?? "";
            area.Children.Add(select);
            var controls = new WrapPanel();
            controls.Children.Add(ActionButton(T("Add or update shortcut"), async () => await SteamOperation("add")));
            controls.Children.Add(ActionButton(T("Check shortcut"), async () => await SteamOperation("status")));
            controls.Children.Add(ActionButton(T("Remove shortcut"), async () => await SteamOperation("remove"), "GhostButtonStyle"));
            area.Children.Add(controls);
        }
    }

    private async Task FindSteamAccounts()
    {
        if (steamBusy) return;
        steamBusy = true;
        try
        {
            var result = await QolWorker.Run("steam-accounts");
            steamCode = QolWorker.Text(result, "code");
            steamSummary = "";
            steamAccounts = result.TryGetProperty("accounts", out var accounts) ? accounts.Clone() : default;
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or JsonException or System.ComponentModel.Win32Exception)
        { steamCode = "operation_failed"; steamSummary = ""; }
        finally { steamBusy = false; Build(); }
    }

    private async Task SteamOperation(string operation)
    {
        if (steamBusy || string.IsNullOrEmpty(steamToken)) return;
        if (operation != "status" && MessageBox.Show(this,
            T(operation == "remove" ? "Remove the Ouroboros shortcut from the selected Steam account?" :
                "Add or update the Ouroboros shortcut for the selected Steam account?"),
            T("Steam shortcut"), MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes) return;
        steamBusy = true;
        try
        {
            var result = await QolWorker.Run("steam", null, steamToken, operation);
            steamCode = QolWorker.Text(result, "code");
            var suffix = QolWorker.Text(result, "account_suffix");
            var launchOpts = QolWorker.Text(result, "launch_options");
            var exePath = QolWorker.Text(result, "executable");
            steamSummary = string.IsNullOrEmpty(suffix) ? "" :
                $"••••{suffix}  ·  {Path.GetFileName(exePath)} {launchOpts}".Trim();
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or JsonException or System.ComponentModel.Win32Exception)
        { steamCode = "operation_failed"; steamSummary = ""; }
        finally { steamBusy = false; Build(); }
    }

    private void AddUpdateJournal(Panel parent, bool includeSteam)
    {
        JsonElement data;
        try { data = QolWorker.ReadJournal(); }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { data = default; }
        var state = QolWorker.Text(data, "state");
        if (!includeSteam && state == "") return;
        var card = CardSection(parent, T(includeSteam ? "Update and Steam diagnostics" : "Update history"));
        var error = QolWorker.Text(data, "error");
        var rollback = QolWorker.Text(data, "rollback");
        if (state != "") card.Children.Add(QolText(T(state)));
        if (error != "") card.Children.Add(QolText(QolMessage(error)));
        if (rollback != "") card.Children.Add(QolText(T(rollback)));
        if (includeSteam)
        {
            if (steamCode != "") card.Children.Add(QolText(QolMessage(steamCode)));
            card.Children.Add(ActionButton(T("Copy update diagnostics"), () =>
            {
                // Allowlist public hash and status fields. Never copy paths or account references.
                var report = new
                {
                    current = CurrentPackageVersion(),
                    release = QolWorker.Text(updateInfo, "tag"),
                    check = updateCode,
                    transaction = state,
                    asset = QolWorker.Text(data, "asset"),
                    expected_sha256 = QolWorker.Text(data, "expected_sha256"),
                    actual_sha256 = QolWorker.Text(data, "actual_sha256"),
                    affected_files = data.ValueKind == JsonValueKind.Object && data.TryGetProperty("paths", out var files)
                        && files.ValueKind == JsonValueKind.Array ? files.GetArrayLength() : 0,
                    error,
                    os_error = data.ValueKind == JsonValueKind.Object && data.TryGetProperty("error_code", out var osError)
                        && osError.ValueKind == JsonValueKind.Number ? osError.GetInt32() : (int?)null,
                    rollback,
                    steam = steamCode,
                    steam_install_ready = Ready
                };
                Clipboard.SetText(JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true }));
            }));
        }
    }
}
