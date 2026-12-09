using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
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

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern uint GetLongPathNameW(string lpszShortPath, [Out] char[] lpszLongPath, uint cchBuffer);

    private static string CanonicalBaseDirectory()
    {
        var full = Path.GetFullPath(AppContext.BaseDirectory).TrimEnd('\\');
        var buf = new char[32768];
        var len = GetLongPathNameW(full, buf, (uint)buf.Length);
        return (len > 0 && len < buf.Length ? new string(buf, 0, (int)len) : full).TrimEnd('\\').ToUpperInvariant();
    }

    internal static bool IsDirectGameLaunch(string[] args) =>
        args.Any(arg => string.Equals(arg, "--steam-play", StringComparison.OrdinalIgnoreCase)
                     || string.Equals(arg, "--launch-game", StringComparison.OrdinalIgnoreCase));

    protected override async void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        var directLaunch = IsDirectGameLaunch(e.Args);
        if (directLaunch)
        {
            ShutdownMode = ShutdownMode.OnExplicitShutdown;
            try
            {
                var exitCode = await Ouroboros.MainWindow.PlayFromSteam(e.Args);
                Environment.ExitCode = exitCode;
                Shutdown(exitCode);
            }
            catch (Exception exc) when (exc is IOException or InvalidOperationException or JsonException or ArgumentException or
                                             UnauthorizedAccessException or System.ComponentModel.Win32Exception)
            {
                var locale = new Locale();
                var text = exc is IOException or InvalidOperationException or JsonException
                    ? exc.Message
                    : locale["Open the launcher and select a ready installation first."];
                Console.Error.WriteLine(text);
                if (!string.Equals(Environment.GetEnvironmentVariable("OUROBOROS_HEADLESS"), "1", StringComparison.Ordinal))
                    MessageBox.Show(text, "Project Ouroboros", MessageBoxButton.OK, MessageBoxImage.Warning);
                Environment.ExitCode = 1;
                Shutdown(1);
            }
            return;
        }

        var key = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(CanonicalBaseDirectory())));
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
            var window = new MainWindow();
            MainWindow = window;
            if (confirm)
                window.ConfirmUpdateStartup(token);
            window.Show();
        }
        catch (Exception exc) when (exc is IOException or InvalidOperationException or JsonException or ArgumentException or
                                     UnauthorizedAccessException or System.ComponentModel.Win32Exception)
        {
            var locale = new Locale();
            MessageBox.Show(locale["The launcher needs update recovery."], "Project Ouroboros", MessageBoxButton.OK, MessageBoxImage.Warning);
            Shutdown(1);
        }
    }

    protected override void OnExit(ExitEventArgs e)
    {
        instance?.Dispose();
        base.OnExit(e);
    }
}
