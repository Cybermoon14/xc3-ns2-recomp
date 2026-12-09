using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Windows;
using System.Windows.Threading;

namespace Ouroboros;

public partial class App : Application
{
    private Mutex? instance;

    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var key = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(
            Path.GetFullPath(AppContext.BaseDirectory).TrimEnd('\\').ToUpperInvariant())));
        instance = new Mutex(true, @"Local\Ouroboros-" + key, out var first);
        if (!first)
        {
            Shutdown();
            return;
        }
        try
        {
            var journal = QolWorker.ReadJournal();
            var state = QolWorker.Text(journal, "state");
            var token = QolWorker.Text(journal, "token");
            var confirm = state == "Pending startup confirmation" && token.Length == 48 && e.Args.Length == 2
                && e.Args[0] == "--update-confirm" && e.Args[1] == token;
            if (!confirm && state is ("Applying" or "Verifying" or "Pending startup confirmation" or "Rolling back" or "Recovery required"))
            {
                using var helper = QolWorker.Start(true, "recover", Environment.ProcessId.ToString(CultureInfo.InvariantCulture));
                if (helper == null) throw new IOException("The updater recovery worker could not start.");
                Shutdown();
                return;
            }
            if (e.Args is ["--steam-play"])
            {
                ShutdownMode = ShutdownMode.OnExplicitShutdown;
                Shutdown(await Ouroboros.MainWindow.PlayFromSteam());
                return;
            }
            var window = new MainWindow();
            MainWindow = window;
            if (confirm)
                window.ConfirmUpdateStartup(token);
            window.Show();
        }
        catch (Exception exc) when (exc is IOException or InvalidOperationException or JsonException or
                                     UnauthorizedAccessException or System.ComponentModel.Win32Exception)
        {
            var locale = new Locale();
            var text = e.Args is ["--steam-play"] ? "Open the launcher and select a ready installation first." :
                "The launcher needs update recovery.";
            MessageBox.Show(locale[text], "Project Ouroboros", MessageBoxButton.OK, MessageBoxImage.Warning);
            Shutdown(1);
        }
    }

    protected override void OnExit(ExitEventArgs e)
    {
        instance?.Dispose();
        base.OnExit(e);
    }
}
