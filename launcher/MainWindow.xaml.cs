using Microsoft.Win32;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;

namespace Ouroboros;

public sealed record LauncherPaths(string Root, string Worker, string Python, string Release, string Media, string Shaders, string Encoder);
public sealed record LauncherState(string Folder, string? UiLanguage = null, DateTime? LastPlayed = null,
    [property: System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    int? Language = null)
{
    public bool AutoCheckUpdates { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public bool? AutoCheckUpdatesExplicit { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public bool? AutoCheckPromptDismissed { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? DismissedUpdateTag { get; init; }
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public string? DismissedUpdateAt { get; init; }
    public string? LastUpdateCheck { get; init; }
    [System.Text.Json.Serialization.JsonExtensionData]
    public Dictionary<string, JsonElement>? AdditionalPreferences { get; init; }
}
public sealed record InstallMarker(string Mode, string Version, string Program, string Exe, string Exe_Sha256, string Media, string Shader_Pack, string Exefs, string Content, string? Encoder = null, string? Runtime_Version = null, string? Runtime_Profile = null, string? Host_March = null);

public partial class MainWindow : Window
{
    private static readonly JsonSerializerOptions Json = new() { PropertyNameCaseInsensitive = true };

    private static readonly string[] Pages =
        ["Home", "Installation", "Graphics", "Performance", "Controls", "Audio", "Language", "Mods", "Saves", "Updates", "Diagnostics", "About"];

    private static readonly RuntimeSetting Prompt =
        new("nxrt.ini", "controls", "button_prompts", "Selected for next launch", "auto", ["auto", "xbox", "ps4", "ps5", "nintendo"]);
    private static readonly RuntimeSetting Upscale =
        new("nxrt.ini", "dlss", "upscaler", "Upscaling", "taau", ["taau", "dlss", "fsr3", "bilinear", "spatial"]);
    private static readonly RuntimeSetting Quality =
        new("nxrt.ini", "upscale", "render_quality", "Render quality", "native", ["native", "quality", "balanced", "performance"]);
    private static readonly RuntimeSetting InternalResolution =
        new("nxrt.ini", "upscale", "internal_resolution", "Internal Resolution Policy", "dynamic", ["dynamic", "fixed_1080p"]);
    private static readonly RuntimeSetting InterfaceLanguage =
        new("nxrt.ini", "ouroboros", "ui_language", "Interface language", Locale.Default, Locale.Codes);
    private static readonly RuntimeSetting WindowModeSetting =
        new("controls.ini", "display", "window_mode", "Window mode", "windowed", ["windowed", "borderless", "fullscreen"]);
    private static readonly RuntimeSetting WidthSetting =
        new("controls.ini", "display", "width", "Width", "1920", null, 640, 7680);
    private static readonly RuntimeSetting HeightSetting =
        new("controls.ini", "display", "height", "Height", "1080", null, 360, 4320);
    private static readonly RuntimeSetting AnisotropySetting =
        new("controls.ini", "display", "anisotropy", "Anisotropic filtering", "16", ["1", "2", "4", "8", "16"]);
    private static readonly RuntimeSetting VSyncSetting =
        new("controls.ini", "display", "vsync", "Vertical sync", "1", ["0", "1"]);
    private static readonly RuntimeSetting FpsLimitSetting =
        new("controls.ini", "display", "fps_limit", "Frame rate limit", "60", ["30", "60"]);
    private static readonly RuntimeSetting ShaderPrewarmSetting =
        new("controls.ini", "display", "shader_prewarm", "Shader prewarming", "1", ["0", "1"]);
    private static readonly RuntimeSetting FaceLayoutSetting =
        new("nxrt.ini", "ouroboros", "controller_layout", "Face button layout", "auto", ["auto", "pc", "nintendo"]);
    private static readonly RuntimeSetting LeftDeadzoneSetting =
        new("controls.ini", "pad", "deadzone", "Left stick dead zone", "0.1", null, 0, 0.9);
    private static readonly RuntimeSetting RightDeadzoneSetting =
        new("controls.ini", "pad", "right_deadzone", "Right stick dead zone", "0.1", null, 0, 0.9);
    private static readonly RuntimeSetting LookSensSetting =
        new("controls.ini", "pad", "look_sens", "Camera sensitivity", "1", null, 0.1, 4);
    private static readonly RuntimeSetting RumbleSetting =
        new("controls.ini", "pad", "rumble", "Rumble", "1", ["0", "1"]);
    private static readonly RuntimeSetting MasterVolumeSetting =
        new("controls.ini", "audio", "volume", "Master volume", "1", null, 0, 1);
    private static readonly RuntimeSetting AudioLatencySetting =
        new("nxrt.ini", "audio", "out_latency_ms", "Output buffer (ms)", "60", ["40", "50", "60", "80", "100", "120"]);
    private static readonly RuntimeSetting GameTextLanguageSetting =
        new("nxrt.ini", "system", "language", "Game text language", "BritishEnglish",
            ["BritishEnglish", "Japanese", "French", "German", "Spanish", "Italian", "Korean", "TraditionalChinese", "SimplifiedChinese"]);
    private static readonly RuntimeSetting LazyVammSetting =
        new("nxrt.ini", "memory", "vamm_lazy_commit", "Lazy VAMM", "1", ["0", "1"]);
    private static readonly RuntimeSetting SdkMutexHleSetting =
        new("nxrt.ini", "ouroboros", "sdk_mutex_hle", "SDK Mutex HLE", "1", ["0", "1"]);
    private static readonly RuntimeSetting FsrDllSetting =
        new("nxrt.ini", "upscale", "fsr_dll", "FSR DLL path", "");

    private readonly Locale language = new();
    private readonly LauncherPaths paths;
    private readonly BitmapSource? banner;
    private readonly string statePath;
    private readonly Dictionary<string, JsonElement>? additionalPreferences;
    private readonly StringBuilder log = new();
    private Process? game;
    private CancellationTokenSource? operation;
    private string current = "Home";
    private string folder = "";
    private string gameSource = "";
    private string destination = "";
    private string sourceMode = "nup"; // "nup" or "extracted"
    private string statusText = "";
    private bool statusIsError;
    private TextBox? logControl;
    private DateTime? lastPlayed;
    private bool integrityFault;
    private bool rendering;
    private bool compactLayout;

    // Pending draft state for Graphics page (unified Apply Settings / Reset to Defaults)
    private bool gfxDraftLoaded;
    private bool gfxDirty;
    private string gfxWindowMode = "windowed";
    private string gfxWidth = "1920";
    private string gfxHeight = "1080";
    private string gfxAniso = "16";
    private string gfxVsync = "1";
    private string gfxFpsLimit = "60";
    private string gfxPrewarm = "1";
    private string gfxUpscaler = "taau";
    private string gfxQuality = "native";
    private string gfxInternalResolution = "dynamic";
    private bool gfxCustomRes;

    // Cached reference to Resolution ComboBox for QA dropdown capture
    private ComboBox? activeResolutionCombo;

    // Mods Library view state
    private string modsTab = "game";
    private string modSearchQuery = "";
    private string modCategoryFilter = "All";
    private string? selectedModId;

    [DllImport("dwmapi.dll")]
    private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

    public MainWindow()
    {
        InitializeComponent();
        banner = LoadEmbeddedArtwork();

        var basePath = AppContext.BaseDirectory;
        var flags = Environment.GetCommandLineArgs();
        var languageCheck = flags.Length == 5 && flags[1] == "--qa-language";
        var sidecar = Read<LauncherPaths>(Path.Combine(basePath, "launcher.paths.json"));
        var appData = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Ouroboros");
        paths = sidecar ?? new(Path.Combine(appData, "Game"), Path.Combine(basePath, "launcher", "backend.py"), "python", "", "", "", "");
        if (languageCheck)
        {
            appData = Path.GetFullPath(flags[2]);
            paths = paths with { Root = Path.Combine(appData, "Game") };
        }
        statePath = Path.Combine(languageCheck || sidecar is null ? appData : basePath, "launcher.user.json");
        var state = Read<LauncherState>(statePath);
        folder = state?.Folder ?? paths.Root;
        destination = string.IsNullOrWhiteSpace(folder) ? paths.Root : folder;
        language.Select(state?.UiLanguage ?? Locale.FromLegacyIndex(state?.Language));
        lastPlayed = state?.LastPlayed;
        InitializeUpdatePreferences(state);
        additionalPreferences = state?.AdditionalPreferences;

        SourceInitialized += (_, _) => ApplyNativeDarkChrome();
        StateChanged += (_, _) => UpdateWindowChromeState();
        SizeChanged += (_, _) =>
        {
            var wantCompact = ActualWidth < 1080;
            if (wantCompact != compactLayout)
            {
                compactLayout = wantCompact;
                SidebarColumn.Width = new GridLength(compactLayout ? 196 : 226);
                if (!rendering) Build();
            }
        };

        Build();
        Closing += (_, e) =>
        {
            CancelBackgroundUpdateCheck();
            if (operation != null) { operation.Cancel(); e.Cancel = true; }
            if (cancelUpdatePath != null) { CancelUpdate(); e.Cancel = true; }
        };
        if (autoCheckUpdates && !languageCheck && flags.Length == 1)
            ContentRendered += (_, _) => _ = Dispatcher.InvokeAsync(
                async () => await CheckUpdates(automatic: true),
                DispatcherPriority.ApplicationIdle);

        if (languageCheck)
            ContentRendered += async (_, _) => await CheckLanguage(flags[3], flags[4]);
        if (flags.Length == 3 && flags[1] == "--qa-capture")
            ContentRendered += async (_, _) => await CaptureAllPages(flags[2]);
        if (flags.Length == 4 && flags[1] == "--qa-update-preview")
            ContentRendered += async (_, _) => await CaptureUpdatePreview(flags[2], flags[3]);
        if (flags.Length == 2 && flags[1] == "--qa-play")
            ContentRendered += (_, _) => Play();
    }

    private void ApplyNativeDarkChrome()
    {
        try
        {
            var hwnd = new WindowInteropHelper(this).Handle;
            if (hwnd == IntPtr.Zero) return;
            int dark = 1;
            _ = DwmSetWindowAttribute(hwnd, 20, ref dark, sizeof(int)); // DWMWA_USE_IMMERSIVE_DARK_MODE
            int round = 2; // DWMWCP_ROUND
            _ = DwmSetWindowAttribute(hwnd, 33, ref round, sizeof(int)); // DWMWA_WINDOW_CORNER_PREFERENCE
        }
        catch { }
    }

    private void UpdateWindowChromeState()
    {
        if (WindowState == WindowState.Maximized)
        {
            RootFrame.Margin = new Thickness(7);
            RootFrame.BorderThickness = new Thickness(0);
            MaximizeGlyph.Data = Geometry.Parse("M 0.5,2.5 H 7.5 V 9.5 H 0.5 Z M 2.5,2.5 V 0.5 H 9.5 V 7.5 H 7.5");
        }
        else
        {
            RootFrame.Margin = new Thickness(0);
            RootFrame.BorderThickness = new Thickness(1);
            MaximizeGlyph.Data = Geometry.Parse("M 0.5,0.5 H 9.5 V 9.5 H 0.5 Z");
        }
    }

    private void OnMinimizeClick(object sender, RoutedEventArgs e) => WindowState = WindowState.Minimized;
    private void OnMaximizeClick(object sender, RoutedEventArgs e) =>
        WindowState = WindowState == WindowState.Maximized ? WindowState.Normal : WindowState.Maximized;
    private void OnCloseClick(object sender, RoutedEventArgs e) => Close();

    private BitmapSource? LoadEmbeddedArtwork()
    {
        // Primary: embedded WPF Resource (pack URI) — byte-identical approved master artwork inside xc3-launcher.exe
        BitmapImage? raw = null;
        try
        {
            var bmp = new BitmapImage();
            bmp.BeginInit();
            bmp.CacheOption = BitmapCacheOption.OnLoad;
            bmp.UriSource = new Uri("pack://application:,,,/Assets/ouroboros-logo.png", UriKind.Absolute);
            bmp.EndInit();
            bmp.Freeze();
            raw = bmp;
        }
        catch
        {
            var fallback = Path.Combine(AppContext.BaseDirectory, "branding", "ouroboros-logo.png");
            if (File.Exists(fallback))
            {
                var bmp = new BitmapImage();
                bmp.BeginInit();
                bmp.CacheOption = BitmapCacheOption.OnLoad;
                bmp.UriSource = new Uri(fallback, UriKind.Absolute);
                bmp.EndInit();
                bmp.Freeze();
                raw = bmp;
            }
        }
        return raw is null ? null : KeyExteriorBlackToTransparent(raw);
    }

    /// <summary>
    /// Keys only border-connected near-black (#000000) exterior pixels to transparent in memory,
    /// preserving all interior black linework on Noah & Mio while letting the approved artwork
    /// float seamlessly on the obsidian hero stage with zero black rectangle seam.
    /// </summary>
    private static BitmapSource KeyExteriorBlackToTransparent(BitmapSource src)
    {
        var fmt = new FormatConvertedBitmap(src, PixelFormats.Bgra32, null, 0);
        int w = fmt.PixelWidth;
        int h = fmt.PixelHeight;
        int stride = w * 4;
        var buf = new byte[h * stride];
        fmt.CopyPixels(buf, stride, 0);

        const int thresh = 22;
        const int feather = 20;
        var visited = new byte[w * h];
        var q = new Queue<int>(w * 2 + h * 2);

        bool IsBg(int idx)
        {
            int o = idx * 4;
            int mx = Math.Max(buf[o], Math.Max(buf[o + 1], buf[o + 2]));
            return mx <= thresh;
        }

        for (int x = 0; x < w; x++)
        {
            int top = x;
            int bot = (h - 1) * w + x;
            if (IsBg(top)) { visited[top] = 1; q.Enqueue(top); }
            if (IsBg(bot) && visited[bot] == 0) { visited[bot] = 1; q.Enqueue(bot); }
        }
        for (int y = 0; y < h; y++)
        {
            int left = y * w;
            int right = y * w + (w - 1);
            if (IsBg(left) && visited[left] == 0) { visited[left] = 1; q.Enqueue(left); }
            if (IsBg(right) && visited[right] == 0) { visited[right] = 1; q.Enqueue(right); }
        }

        while (q.Count > 0)
        {
            int cur = q.Dequeue();
            int o = cur * 4;
            buf[o] = buf[o + 1] = buf[o + 2] = buf[o + 3] = 0;
            int cx = cur % w;
            int cy = cur / w;
            if (cx > 0) { int n = cur - 1; if (visited[n] == 0 && IsBg(n)) { visited[n] = 1; q.Enqueue(n); } }
            if (cx + 1 < w) { int n = cur + 1; if (visited[n] == 0 && IsBg(n)) { visited[n] = 1; q.Enqueue(n); } }
            if (cy > 0) { int n = cur - w; if (visited[n] == 0 && IsBg(n)) { visited[n] = 1; q.Enqueue(n); } }
            if (cy + 1 < h) { int n = cur + w; if (visited[n] == 0 && IsBg(n)) { visited[n] = 1; q.Enqueue(n); } }
        }

        // Smooth 1-pixel anti-alias fringe bordering exterior transparent pixels
        for (int y = 1; y < h - 1; y++)
        {
            for (int x = 1; x < w - 1; x++)
            {
                int idx = y * w + x;
                if (visited[idx] != 0) continue;
                int o = idx * 4;
                int mx = Math.Max(buf[o], Math.Max(buf[o + 1], buf[o + 2]));
                if (mx < thresh + feather &&
                    (visited[idx - 1] != 0 || visited[idx + 1] != 0 || visited[idx - w] != 0 || visited[idx + w] != 0))
                {
                    buf[o + 3] = (byte)Math.Clamp((mx - thresh) * 255 / feather, 0, 255);
                }
            }
        }

        var wb = new WriteableBitmap(w, h, src.DpiX, src.DpiY, PixelFormats.Bgra32, null);
        wb.WritePixels(new Int32Rect(0, 0, w, h), buf, stride, 0);
        wb.Freeze();
        return wb;
    }

    // ==================== QA SCREENSHOT & LANGUAGE HARNESS ====================
    private async Task CaptureAllPages(string target)
    {
        Directory.CreateDirectory(target);
        Activate();
        await Task.Delay(250);

        (string Page, string File)[] shots =
        [
            ("Home", "01_HOME.png"),
            ("Installation", "02_INSTALLATION.png"),
            ("Graphics", "03_GRAPHICS.png"),
            ("Performance", "05_PERFORMANCE.png"),
            ("Controls", "06_CONTROLS.png"),
            ("Audio", "07_AUDIO.png"),
            ("Language", "08_LANGUAGE.png"),
            ("Mods", "09_MODS.png"),
            ("Saves", "10_SAVES.png"),
            ("Updates", "13_UPDATES.png"),
            ("Diagnostics", "11_DIAGNOSTICS.png"),
            ("About", "12_ABOUT.png"),
        ];

        foreach (var (page, file) in shots)
        {
            Go(page);
            await WaitIdle();
            SaveVisual(Path.Combine(target, file));
        }

        // Capture Graphics with expanded dark ComboBox dropdown composited directly via WPF Popup visual
        Go("Graphics");
        await WaitIdle();
        if (activeResolutionCombo is not null)
        {
            activeResolutionCombo.IsDropDownOpen = true;
            await WaitIdle();
            await Task.Delay(180);
            SaveVisualWithPopup(Path.Combine(target, "04_GRAPHICS_DROPDOWN.png"), activeResolutionCombo);
            activeResolutionCombo.IsDropDownOpen = false;
            await WaitIdle();
        }

        // Capture Graphics at 125% DPI layout scale
        RootFrame.LayoutTransform = new ScaleTransform(1.25, 1.25);
        Go("Graphics");
        await WaitIdle();
        await Task.Delay(120);
        SaveVisual(Path.Combine(target, "GRAPHICS_125_DPI.png"));
        RootFrame.LayoutTransform = Transform.Identity;
        await WaitIdle();

        // Responsive: Small window (1024x600)
        WindowState = WindowState.Normal;
        Width = 1024;
        Height = 600;
        Go("Home");
        await WaitIdle();
        await Task.Delay(120);
        SaveVisual(Path.Combine(target, "HOME_SMALL_WINDOW.png"));

        // Responsive: Maximized window
        WindowState = WindowState.Maximized;
        Go("Home");
        await WaitIdle();
        await Task.Delay(150);
        SaveVisual(Path.Combine(target, "HOME_MAXIMIZED.png"));

        // Localized Controls captures at 1280x720
        WindowState = WindowState.Normal;
        Width = 1280;
        Height = 720;
        var origLang = language.Code;
        foreach (var (code, fname) in new[] { ("pt-BR", "CONTROLS_PT_BR.png"), ("ja-JP", "CONTROLS_JA_JP.png"), ("zh-CN", "CONTROLS_ZH_CN.png") })
        {
            language.Select(code);
            Go("Controls");
            await WaitIdle();
            await Task.Delay(100);
            SaveVisual(Path.Combine(target, fname));
        }
        language.Select(origLang);
        Close();
    }

    private async Task WaitIdle()
    {
        UpdateLayout();
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.Render);
        await Dispatcher.InvokeAsync(() => { }, DispatcherPriority.ApplicationIdle);
    }

    private void SaveVisual(string path)
    {
        var dpi = VisualTreeHelper.GetDpi(this);
        int pw = Math.Max(1, (int)Math.Round(ActualWidth * dpi.DpiScaleX));
        int ph = Math.Max(1, (int)Math.Round(ActualHeight * dpi.DpiScaleY));
        var rtb = new RenderTargetBitmap(pw, ph, dpi.PixelsPerInchX, dpi.PixelsPerInchY, PixelFormats.Pbgra32);
        rtb.Render(this);
        var enc = new PngBitmapEncoder();
        enc.Frames.Add(BitmapFrame.Create(rtb));
        using var fs = File.Create(path);
        enc.Save(fs);
    }

    [DllImport("user32.dll")]
    private static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
    [DllImport("gdi32.dll")]
    private static extern bool BitBlt(IntPtr hdcDest, int xDest, int yDest, int w, int h, IntPtr hdcSrc, int xSrc, int ySrc, int rop);
    [DllImport("user32.dll")]
    private static extern IntPtr GetDC(IntPtr hWnd);
    [DllImport("user32.dll")]
    private static extern int ReleaseDC(IntPtr hWnd, IntPtr hDC);
    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleDC(IntPtr hdc);
    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleBitmap(IntPtr hdc, int nWidth, int nHeight);
    [DllImport("gdi32.dll")]
    private static extern IntPtr SelectObject(IntPtr hdc, IntPtr hgdiobj);
    [DllImport("gdi32.dll")]
    private static extern bool DeleteObject(IntPtr hObject);
    [DllImport("gdi32.dll")]
    private static extern bool DeleteDC(IntPtr hdc);

    [StructLayout(LayoutKind.Sequential)]
    private struct RECT { public int Left, Top, Right, Bottom; }

    private void SaveScreenWindow(string path)
    {
        try
        {
            var hwnd = new WindowInteropHelper(this).Handle;
            if (!GetWindowRect(hwnd, out var r)) { SaveVisual(path); return; }
            int w = Math.Max(1, r.Right - r.Left);
            int h = Math.Max(1, r.Bottom - r.Top);
            IntPtr hdcScreen = GetDC(IntPtr.Zero);
            IntPtr hdcMem = CreateCompatibleDC(hdcScreen);
            IntPtr hBmp = CreateCompatibleBitmap(hdcScreen, w, h);
            IntPtr hOld = SelectObject(hdcMem, hBmp);
            BitBlt(hdcMem, 0, 0, w, h, hdcScreen, r.Left, r.Top, 0x00CC0020); // SRCCOPY
            SelectObject(hdcMem, hOld);
            var src = Imaging.CreateBitmapSourceFromHBitmap(hBmp, IntPtr.Zero, Int32Rect.Empty, BitmapSizeOptions.FromEmptyOptions());
            DeleteObject(hBmp);
            DeleteDC(hdcMem);
            ReleaseDC(IntPtr.Zero, hdcScreen);
            var enc = new PngBitmapEncoder();
            enc.Frames.Add(BitmapFrame.Create(src));
            using var fs = File.Create(path);
            enc.Save(fs);
        }
        catch { SaveVisual(path); }
    }

    private async Task CheckLanguage(string selection, string output)
    {
        var initial = language.Code;
        Go("Language");
        await WaitIdle();
        var initialLabel = System.Windows.Automation.AutomationProperties.GetName(Navigation.Children[0]);
        if (selection != "-")
        {
            language.Select(selection);
            if (Ready && Editable) Change(InterfaceLanguage, language.Code);
            Store();
            Build();
            await WaitIdle();
        }
        var report = new
        {
            windowsCulture = CultureInfo.CurrentCulture.Name,
            windowsUiCulture = CultureInfo.CurrentUICulture.Name,
            initial,
            initialLabel,
            selected = language.Code,
            home = System.Windows.Automation.AutomationProperties.GetName(Navigation.Children[0]),
            fallback = Locale.Resolve("missing", new Dictionary<string, string>(),
                new Dictionary<string, string> { { "missing", "English fallback" } })
        };
        File.WriteAllText(output, JsonSerializer.Serialize(report), new UTF8Encoding(false));
        Close();
    }

    // ==================== CORE STATE & HELPERS ====================
    private static T? Read<T>(string path) where T : class
    {
        try { return JsonSerializer.Deserialize<T>(File.ReadAllText(path), Json); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { return null; }
    }

    private string T(string key) => language[key];
    private bool OwnGame => game is { HasExited: false };
    private static bool AnyGame() => Process.GetProcessesByName("xc3").Any(p => { using (p) return !p.HasExited; });
    private bool Editable => !graphicsDependencyBusy && operation == null && cancelUpdatePath == null && !startingAfterUpdate && !AnyGame();

    private bool Ready => !integrityFault && IsReady(folder, Installed());

    private static bool IsReady(string folder, InstallMarker? marker) => marker is { } m
        && File.Exists(m.Exe)
        && File.Exists(Path.Combine(m.Exefs, "main.npdm"))
        && File.Exists(Path.Combine(m.Content, "aoc", "010074f013263009", "romfs", "bf3.ard"))
        && File.Exists(m.Shader_Pack)
        && File.Exists(Path.Combine(m.Media, "avcodec-63.dll"))
        && File.Exists(Path.Combine(folder, "controls.ini"))
        && File.Exists(Path.Combine(folder, "nxrt.ini"))
        && File.Exists(Path.Combine(folder, "relr.tsv"));

    private InstallMarker? Installed() =>
        Directory.Exists(folder) ? Read<InstallMarker>(Path.Combine(folder, "ouroboros-install.json")) : null;

    private string Health =>
        OwnGame ? "Game running" :
        Ready ? (Installed()?.Mode == "source-build" ? "Ready · source build" : "Ready · local R6") :
        Directory.Exists(folder) && Directory.EnumerateFileSystemEntries(folder).Any() ? "Installation incomplete" :
        "Not installed";

    private Brush HealthAccent =>
        OwnGame ? ResBrush("OuroborosBlueBrush") :
        Ready ? ResBrush("SuccessBrush") :
        ResBrush("WarningBrush");

    private Brush ResBrush(string key) => (Brush)FindResource(key);
    private Style ResStyle(string key) => (Style)FindResource(key);
    private static SolidColorBrush HexBrush(string hex) => new((Color)ColorConverter.ConvertFromString(hex));

    private void Go(string tab)
    {
        current = tab;
        if (tab == "Graphics" && !gfxDirty) LoadGraphicsDraft();
        Build();
        Viewport.ScrollToTop();
        if (tab == "Installation" && depStatus == null && !depCheckBusy && !installFlowActive)
            _ = CheckDependenciesAsync();
    }

    private void SaveVisualWithPopup(string path, ComboBox combo)
    {
        var dpi = VisualTreeHelper.GetDpi(this);
        int pw = Math.Max(1, (int)Math.Round(ActualWidth * dpi.DpiScaleX));
        int ph = Math.Max(1, (int)Math.Round(ActualHeight * dpi.DpiScaleY));
        var dv = new DrawingVisual();
        using (var dc = dv.RenderOpen())
        {
            dc.DrawRectangle(new VisualBrush(this), null, new Rect(0, 0, ActualWidth, ActualHeight));
            if (combo.Template.FindName("PART_Popup", combo) is System.Windows.Controls.Primitives.Popup pop && pop.Child is FrameworkElement popChild)
            {
                popChild.UpdateLayout();
                var origin = combo.TransformToAncestor(this).Transform(new Point(0, combo.ActualHeight + 4));
                var popSize = new Size(Math.Max(combo.ActualWidth, popChild.ActualWidth), Math.Max(10, popChild.ActualHeight));
                dc.DrawRectangle(new VisualBrush(popChild) { Stretch = Stretch.None }, null, new Rect(origin, popSize));
            }
        }
        var rtb = new RenderTargetBitmap(pw, ph, dpi.PixelsPerInchX, dpi.PixelsPerInchY, PixelFormats.Pbgra32);
        rtb.Render(dv);
        var enc = new PngBitmapEncoder();
        enc.Frames.Add(BitmapFrame.Create(rtb));
        using var fs = File.Create(path);
        enc.Save(fs);
    }

    private void LoadGraphicsDraft()
    {
        gfxWindowMode = ReadCfg(WindowModeSetting);
        gfxWidth = ReadCfg(WidthSetting);
        gfxHeight = ReadCfg(HeightSetting);
        var rawAniso = ReadCfg(AnisotropySetting);
        gfxAniso = rawAniso is "0" or "" ? "1" : rawAniso;
        gfxVsync = ReadCfg(VSyncSetting);
        gfxFpsLimit = ReadCfg(FpsLimitSetting);
        gfxPrewarm = ReadCfg(ShaderPrewarmSetting);
        gfxUpscaler = ReadCfg(Upscale);
        if (gfxUpscaler == "spatial") gfxUpscaler = "bilinear";
        gfxQuality = ReadCfg(Quality);
        gfxInternalResolution = ReadCfg(InternalResolution);
        string res = $"{gfxWidth}x{gfxHeight}";
        gfxCustomRes = res is not ("1280x720" or "1600x900" or "1920x1080" or "2560x1440" or "3840x2160");
        gfxDraftLoaded = true;
        gfxDirty = false;
    }

    private string ReadCfg(RuntimeSetting setting) =>
        Ready ? RuntimeConfig.Read(folder, setting) : setting.Default;

    private void Change(RuntimeSetting setting, string value, bool rebuild = false)
    {
        if (!Ready || !Editable) return;
        try
        {
            RuntimeConfig.Write(folder, setting, value);
            statusText = "";
            statusIsError = false;
            if (rebuild || setting == Prompt) Build();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException)
        {
            ReportError(e.Message);
            Build();
        }
    }

    private void Build()
    {
        rendering = true;
        Navigation.Children.Clear();
        Page.Children.Clear();
        logControl = null;
        stageControl = null;
        opControl = null;
        elapsedControl = null;
        progressControl = null;
        activeResolutionCombo = null;

        var healthText = T(Health);
        var marker = Installed();
        SidebarStatus.Text = healthText;
        SidebarDot.Fill = HealthAccent;
        SidebarVersion.Text = $"Launcher v{CurrentPackageVersion()}  ·  Win x64";
        TitleStatusText.Text = marker != null && Ready ? $"{healthText}  ·  {marker.Version}" : healthText;
        TitleStatusDot.Fill = HealthAccent;

        foreach (var name in Pages)
        {
            var isActive = name == current;
            var iconBrush = isActive ? ResBrush("CrimsonHoverBrush") : ResBrush("TextMutedBrush");
            var row = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
            row.Children.Add(new Border
            {
                Width = 22,
                Height = 22,
                Margin = new Thickness(4, 0, 10, 0),
                Child = Icons.Vector(Icons.NavGeometry(name), 15, iconBrush)
            });
            row.Children.Add(new TextBlock
            {
                Text = T(name),
                VerticalAlignment = VerticalAlignment.Center,
                FontSize = 13.5,
                Foreground = isActive ? ResBrush("TextPrimaryBrush") : ResBrush("TextSecondaryBrush"),
                FontWeight = isActive ? FontWeights.SemiBold : FontWeights.Medium
            });
            if (name == "Updates" && HasAvailableUpdate)
            {
                row.Children.Add(new Border
                {
                    Background = ResBrush("CrimsonPrimaryBrush"),
                    CornerRadius = new CornerRadius(7),
                    Padding = new Thickness(6, 1, 6, 1),
                    Margin = new Thickness(8, 0, 0, 0),
                    VerticalAlignment = VerticalAlignment.Center,
                    Child = new TextBlock
                    {
                        Text = T("New"),
                        FontSize = 10,
                        FontWeight = FontWeights.SemiBold,
                        Foreground = Brushes.White
                    }
                });
            }

            var btn = new Button
            {
                Style = ResStyle("NavButtonStyle"),
                Content = row,
                Tag = isActive ? "Active" : null
            };
            System.Windows.Automation.AutomationProperties.SetName(btn, T(name));
            var target = name;
            btn.Click += (_, _) => Go(target);
            Navigation.Children.Add(btn);
        }

        switch (current)
        {
            case "Home": BuildHome(); break;
            case "Installation": BuildInstallation(); break;
            case "Graphics": BuildGraphics(); break;
            case "Performance": BuildPerformance(); break;
            case "Controls": BuildControls(); break;
            case "Audio": BuildAudio(); break;
            case "Language": BuildLanguage(); break;
            case "Mods": BuildMods(); break;
            case "Saves": BuildSaves(); break;
            case "Updates": BuildUpdates(); break;
            case "Diagnostics": BuildDiagnostics(); break;
            case "About": BuildAbout(); break;
        }

        if (statusText.Length > 0)
        {
            var bannerBorder = new Border
            {
                Background = statusIsError ? HexBrush("#2A151E") : HexBrush("#16232B"),
                BorderBrush = statusIsError ? ResBrush("CrimsonPrimaryBrush") : ResBrush("OuroborosBlueBrush"),
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(8),
                Padding = new Thickness(14, 10, 14, 10),
                Margin = new Thickness(0, 16, 0, 0),
                Child = new TextBlock
                {
                    Text = statusText,
                    TextWrapping = TextWrapping.Wrap,
                    FontSize = 13,
                    Foreground = statusIsError ? HexBrush("#F6A4B5") : HexBrush("#D6E8FF")
                }
            };
            if (current == "Saves" && statusIsError) Page.Children.Insert(0, bannerBorder);
            else Page.Children.Add(bannerBorder);
        }

        rendering = false;
    }

    // ==================== BACKEND & GAME LAUNCH ====================
    private void Store()
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(statePath)!);
            RuntimeConfig.AtomicText(statePath, JsonSerializer.Serialize(new LauncherState(folder, language.Code, lastPlayed)
            {
                AutoCheckUpdates = autoCheckUpdates,
                AutoCheckUpdatesExplicit = autoCheckUpdatesExplicit,
                AutoCheckPromptDismissed = autoCheckPromptDismissed,
                DismissedUpdateTag = string.IsNullOrEmpty(dismissedUpdateTag) ? null : dismissedUpdateTag,
                DismissedUpdateAt = string.IsNullOrEmpty(dismissedUpdateAt) ? null : dismissedUpdateAt,
                LastUpdateCheck = lastUpdateCheck,
                AdditionalPreferences = additionalPreferences
            }));
        }
        catch (IOException e) { ReportError(e.Message); }
    }

    private void Status(string message, bool error = false)
    {
        statusText = message;
        statusIsError = error;
        Build();
    }

    private void ReportError(string detail)
    {
        log.AppendLine(detail);
        statusText = T("An operation failed. See Diagnostics for details.");
        statusIsError = true;
    }

    private static void OpenFolder(string path)
    {
        if (Directory.Exists(path)) Process.Start(new ProcessStartInfo(path) { UseShellExecute = true });
    }

    private static string SelectDirectory(string title)
    {
        var picker = new OpenFolderDialog { Title = title };
        return picker.ShowDialog() == true ? picker.FolderName : "";
    }

    private async Task<JsonElement?> Run(string command, params string[] args)
    {
        if (!Editable || args.Any(string.IsNullOrWhiteSpace))
        {
            var msg = AnyGame()
                ? "Close Xenoblade Chronicles 3 before running preparation tasks."
                : T("Start by checking your authorized 3.0.0 game data.");
            SetInstallError(command, msg, -1, msg, ClassifyInstallError(msg));
            return null;
        }
        var pythonExe = ResolvePythonExecutable();
        if (!File.Exists(paths.Worker))
        {
            SetInstallError(command, "Preparation worker script is missing.", -1,
                $"Expected worker at: {paths.Worker}", "Re-extract the complete preview ZIP archive.");
            return null;
        }

        operation = new CancellationTokenSource();
        var token = operation.Token;
        var cancelFile = Path.Combine(Path.GetTempPath(), "ouroboros-cancel-" + Guid.NewGuid().ToString("N"));
        if (!installFlowActive)
        {
            log.Clear();
            lastInstallError = null;
            StartElapsedTimer();
        }
        statusText = "";
        statusIsError = false;
        Build();
        AppendPersistentLog($"=== WORKER START: {command} {string.Join(" ", args)} ===");
        try
        {
            var setup = new ProcessStartInfo(pythonExe)
            {
                WorkingDirectory = AppContext.BaseDirectory,
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            setup.StandardOutputEncoding = Encoding.UTF8;
            setup.StandardErrorEncoding = Encoding.UTF8;
            setup.Environment["PYTHONUTF8"] = "1";
            // Process-local bundled tool path (never modifies global system PATH)
            var bundledSpvBin = Path.Combine(AppContext.BaseDirectory, "toolchain", "spirv-tools", "bin");
            if (Directory.Exists(bundledSpvBin))
            {
                var currentPath = setup.Environment.TryGetValue("PATH", out var existingPath) ? existingPath : (Environment.GetEnvironmentVariable("PATH") ?? "");
                setup.Environment["PATH"] = bundledSpvBin + Path.PathSeparator + currentPath;
            }
            setup.ArgumentList.Add("-B");
            setup.ArgumentList.Add("-X");
            setup.ArgumentList.Add("utf8");
            setup.ArgumentList.Add(paths.Worker);
            setup.ArgumentList.Add("--cancel");
            setup.ArgumentList.Add(cancelFile);
            setup.ArgumentList.Add(command);
            foreach (var arg in args) setup.ArgumentList.Add(arg);

            using var task = Process.Start(setup) ?? throw new IOException($"Cannot start Python worker ({pythonExe}).");
            using var cancel = token.Register(() => { try { File.WriteAllText(cancelFile, "cancel"); } catch { } });
            var errors = task.StandardError.ReadToEndAsync();
            string? last = null;
            while (await task.StandardOutput.ReadLineAsync() is { } line)
            {
                last = line;
                AppendUiLogLine(line);
            }
            await task.WaitForExitAsync();
            var details = (await errors).Trim();
            if (!string.IsNullOrEmpty(details)) AppendPersistentLog("STDERR:\n" + details);
            if (token.IsCancellationRequested)
            {
                statusText = "Operation canceled safely.";
                statusIsError = false;
                return null;
            }
            if (task.ExitCode != 0 || last == null)
            {
                var errDetail = string.IsNullOrWhiteSpace(details) ? (last ?? "Process exited without output.") : details;
                if (command is "save-inspect" or "save-import" or "save-restore")
                {
                    statusText = T("Saves") + " · " + errDetail;
                    statusIsError = true;
                    Viewport.ScrollToTop();
                    return null;
                }
                var activityTail = log.ToString();
                var firstLine = ExtractMeaningfulErrorLine(activityTail + "\\n" + errDetail);
                SetInstallError(
                    string.IsNullOrWhiteSpace(installCurrentStage) ? $"Worker ({command})" : installCurrentStage,
                    firstLine,
                    task.ExitCode,
                    errDetail,
                    ClassifyInstallError(errDetail, task.ExitCode),
                    command == "build-install" ? () => InstallGameAsync(authorizedProvision: true) : null);
                return null;
            }

            using var document = JsonDocument.Parse(last);
            statusText = command == "validate" ? T("Verified XC3 3.0.0 · 040074F013262001") : "";
            statusIsError = false;
            if (command == "validate" && document.RootElement.TryGetProperty("resident_bytes", out var size) && size.GetInt64() > 0)
            {
                validatedResidentBytes = size.GetInt64();
                validatedKind = document.RootElement.TryGetProperty("kind", out var ke) ? ke.GetString() : "nup";
                statusText += " · " + (size.GetInt64() / 1073741824d).ToString("0.00", CultureInfo.CurrentCulture) + " GiB";
            }
            if (command is "verify" or "repair")
            {
                var healthVal = document.RootElement.GetProperty("health").GetString() ?? "";
                statusText = $"Installation health: {healthVal}";
                integrityFault = healthVal != "ready";
                statusIsError = integrityFault;
            }
            return document.RootElement.Clone();
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or JsonException or System.ComponentModel.Win32Exception)
        {
            var errText = e is System.ComponentModel.Win32Exception ? $"Cannot start Python worker ({pythonExe}): {e.Message}" : e.Message;
            SetInstallError(
                string.IsNullOrWhiteSpace(installCurrentStage) ? $"Worker ({command})" : installCurrentStage,
                errText,
                -1,
                e.ToString(),
                ClassifyInstallError(errText, -1, e));
            return null;
        }
        finally
        {
            if (File.Exists(cancelFile)) File.Delete(cancelFile);
            if (!installFlowActive) StopElapsedTimer();
            operation.Dispose();
            operation = null;
            Build();
        }
    }

    private async void Play(bool diagnostics = false)
    {
        if (!Ready || !Editable || Installed() is not { } m) return;
        try
        {
            game = await StartVerifiedGame(m, folder, language.Code, diagnostics);
            if (game == null) return;
            lastPlayed = DateTime.Now;
            Store();
            Build();
            WindowState = WindowState.Minimized;
            await game.WaitForExitAsync();
            AppendPersistentLog($"LAUNCH_EXIT pid={game.Id} exit_code=0x{game.ExitCode:X8} ({game.ExitCode})");
            statusText = game.ExitCode == 0x4F42
                ? T("Vulkan device lost. Restart the game to load your last save. See boot.log for details.")
                : T("XC3 exit · 0x") + game.ExitCode.ToString("X8", CultureInfo.InvariantCulture);
            statusIsError = game.ExitCode != 0;
            game.Dispose();
            game = null;
            WindowState = WindowState.Normal;
            Build();
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            ReportError(e.Message);
            Build();
        }
    }

    private static async Task<Process?> StartVerifiedGame(InstallMarker m, string directory, string locale, bool diagnostics)
    {
        using var stream = File.OpenRead(m.Exe);
        var sha = Convert.ToHexString(await SHA256.HashDataAsync(stream)).ToLowerInvariant();
        if (!sha.Equals(m.Exe_Sha256, StringComparison.OrdinalIgnoreCase))
            throw new IOException("Executable integrity check failed.");
        if (AnyGame()) return null;
        if (RuntimeConfig.Read(directory, InterfaceLanguage) != locale)
            RuntimeConfig.Write(directory, InterfaceLanguage, locale);

        var start = new ProcessStartInfo(m.Exe)
        {
            WorkingDirectory = directory,
            UseShellExecute = false,
            CreateNoWindow = !diagnostics
        };
        start.ArgumentList.Add(m.Exefs);
        start.ArgumentList.Add(m.Content);
        start.Environment["XC3_WINDOWED"] = "1";
        start.Environment["PATH"] = m.Media + ";" + Environment.GetEnvironmentVariable("PATH");
        if (diagnostics) start.Environment["NXRT_DIAG_HITCH_LOG"] = "1";
        NvidiaReconstruction.ApplyMissingDependencyFallback(start, directory, m.Exe, RuntimeConfig.Read(directory, Upscale));
        return Process.Start(start) ?? throw new IOException("Unable to launch XC3.");
    }

    private static string ResolveConfiguredFolder(LauncherState? state, LauncherPaths? sidecar, string localAppData)
    {
        if (!string.IsNullOrWhiteSpace(state?.Folder)) return Path.GetFullPath(state.Folder);
        if (!string.IsNullOrWhiteSpace(sidecar?.Root)) return Path.GetFullPath(sidecar.Root);
        return Path.Combine(localAppData, "Game");
    }

    private static string? ReadinessFailure(string folder, InstallMarker? marker)
    {
        if (string.IsNullOrWhiteSpace(folder) || !Directory.Exists(folder))
            return "Selected installation folder does not exist.";
        if (marker == null)
            return "Installation receipt (ouroboros-install.json) is missing or invalid.";
        if (!File.Exists(marker.Exe)) return $"Missing game executable: {marker.Exe}";
        if (!File.Exists(Path.Combine(marker.Exefs, "main.npdm"))) return "Missing ExeFS main.npdm.";
        if (!File.Exists(Path.Combine(marker.Content, "aoc", "010074f013263009", "romfs", "bf3.ard"))) return "Missing game content bf3.ard.";
        if (!File.Exists(marker.Shader_Pack)) return $"Missing shader pack: {marker.Shader_Pack}";
        if (!File.Exists(Path.Combine(marker.Media, "avcodec-63.dll"))) return "Missing FFmpeg media runtime (avcodec-63.dll).";
        if (!File.Exists(Path.Combine(folder, "controls.ini"))) return "Missing controls.ini.";
        if (!File.Exists(Path.Combine(folder, "nxrt.ini"))) return "Missing nxrt.ini.";
        if (!File.Exists(Path.Combine(folder, "relr.tsv"))) return "Missing relr.tsv.";
        return null;
    }

    private static void WriteSteamLaunchLog(string folder, string localAppData, string line)
    {
        var stamp = $"[{DateTime.Now:yyyy-MM-dd HH:mm:ss}] {line}{Environment.NewLine}";
        foreach (var root in new[] { folder, localAppData })
        {
            if (string.IsNullOrWhiteSpace(root) || !Directory.Exists(root)) continue;
            try
            {
                var logDir = Path.Combine(root, "logs");
                Directory.CreateDirectory(logDir);
                var logPath = Path.Combine(logDir, "steam-launch.log");
                if (File.Exists(logPath) && new FileInfo(logPath).Length > 524288)
                    File.WriteAllText(logPath, "", new UTF8Encoding(false));
                File.AppendAllText(logPath, stamp, new UTF8Encoding(false));
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        }
    }

    internal static async Task<int> PlayFromSteam(string[]? args = null)
    {
        var basePath = AppContext.BaseDirectory;
        var sidecar = Read<LauncherPaths>(Path.Combine(basePath, "launcher.paths.json"));
        var local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Ouroboros");
        var state = Read<LauncherState>(Path.Combine(sidecar == null ? local : basePath, "launcher.user.json"));
        string? explicitDir = null;
        if (args != null)
        {
            for (int i = 0; i < args.Length - 1; i++)
            {
                if (string.Equals(args[i], "--install-dir", StringComparison.OrdinalIgnoreCase) && !string.IsNullOrWhiteSpace(args[i + 1]))
                    explicitDir = Path.GetFullPath(args[i + 1]);
            }
        }
        var folder = explicitDir ?? ResolveConfiguredFolder(state, sidecar, local);
        var marker = Directory.Exists(folder) ? Read<InstallMarker>(Path.Combine(folder, "ouroboros-install.json")) : null;
        var problem = ReadinessFailure(folder, marker);
        if (problem != null || marker == null || !IsReady(folder, marker))
        {
            var reason = problem ?? "Installation readiness verification failed.";
            WriteSteamLaunchLog(folder, local, $"LAUNCH_BLOCKED launcher={basePath} folder={folder} reason={reason}");
            throw new IOException($"Open the launcher and select a ready installation first. ({reason})");
        }
        if (AnyGame())
        {
            WriteSteamLaunchLog(folder, local, $"LAUNCH_BLOCKED launcher={basePath} folder={folder} reason=xc3_already_running");
            throw new InvalidOperationException("Xenoblade Chronicles 3 is already running.");
        }
        var locale = new Locale();
        locale.Select(state?.UiLanguage ?? Locale.FromLegacyIndex(state?.Language));
        try
        {
            WriteSteamLaunchLog(folder, local,
                $"LAUNCH_START launcher={basePath} folder={folder} exe={marker.Exe} exefs={marker.Exefs} content={marker.Content} media={marker.Media} locale={locale.Code}");
            using var process = await StartVerifiedGame(marker, folder, locale.Code, false);
            if (process == null)
            {
                WriteSteamLaunchLog(folder, local, "LAUNCH_ABORTED reason=xc3_already_running");
                throw new InvalidOperationException("Xenoblade Chronicles 3 is already running.");
            }
            WriteSteamLaunchLog(folder, local, $"LAUNCH_ACTIVE pid={process.Id} waiting_for_exit=true");
            await process.WaitForExitAsync();
            WriteSteamLaunchLog(folder, local, $"LAUNCH_EXIT pid={process.Id} exit_code=0x{process.ExitCode:X8} ({process.ExitCode})");
            return process.ExitCode;
        }
        catch (Exception ex) when (ex is IOException or InvalidOperationException or System.ComponentModel.Win32Exception or ArgumentException)
        {
            WriteSteamLaunchLog(folder, local, $"LAUNCH_ERROR type={ex.GetType().Name} message={ex.Message}");
            throw;
        }
    }

    // ==================== TELEMETRY / HARDWARE READERS ====================
    private (string? Controller, string? Profile, string? Gpu, string? Shaders, string? UpscalerActive) ReadBootTelemetry()
    {
        var boot = Path.Combine(folder, "boot.log");
        if (!File.Exists(boot)) return (null, null, null, null, null);
        string? controller = null, profile = null, gpu = null, shaders = null, upscaler = null;
        try
        {
            using var stream = new FileStream(boot, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            using var reader = new StreamReader(stream);
            var headBuf = new char[Math.Min(200000, (int)Math.Min(int.MaxValue, stream.Length))];
            int n = reader.ReadBlock(headBuf, 0, headBuf.Length);
            var head = new string(headBuf, 0, n);
            var mGpu = Regex.Match(head, @"NVN back end up on ([^\r\n]+)");
            if (mGpu.Success) gpu = mGpu.Groups[1].Value.Trim();
            var mSh = Regex.Match(head, @"preload\.pack has (\d+) shaders");
            if (mSh.Success) shaders = mSh.Groups[1].Value;

            if (stream.Length > 4000000) stream.Seek(-4000000, SeekOrigin.End);
            else stream.Seek(0, SeekOrigin.Begin);
            using var tailReader = new StreamReader(stream);
            while (tailReader.ReadLine() is { } line)
            {
                if (line.Contains("prompts:"))
                {
                    var found = Regex.Match(line, @"SDL device \d+: (.+); current atlases remain mounted");
                    if (found.Success) controller = found.Groups[1].Value.Trim();
                    var mount = Regex.Match(line, @"prompts: /bf3\.ard: \d+ verified (.+) resources mounted");
                    if (mount.Success) profile = mount.Groups[1].Value.Trim();
                    if ((line.Contains("overlay rejected") && line.Contains("/bf3.ard"))
                        || line.Contains("startup profile: Nintendo")
                        || line.Contains("using Nintendo artwork"))
                        profile = "Nintendo";
                }
                upscaler = NvidiaReconstruction.ReadRenderedMode(line) ?? upscaler;
            }
        }
        catch (IOException) { }
        return (controller, profile, gpu, shaders, upscaler);
    }

    private static string DetectCpuName()
    {
        try
        {
            using var key = Registry.LocalMachine.OpenSubKey(@"HARDWARE\DESCRIPTION\System\CentralProcessor\0");
            var name = key?.GetValue("ProcessorNameString")?.ToString()?.Trim();
            if (!string.IsNullOrWhiteSpace(name)) return Regex.Replace(name, @"\s+", " ");
        }
        catch { }
        return $"{Environment.ProcessorCount} logical processors (x86-64)";
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MemoryStatus
    {
        public uint Length, Load;
        public ulong TotalPhysical, AvailablePhysical, TotalPageFile, AvailablePageFile, TotalVirtual, AvailableVirtual, AvailableExtendedVirtual;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GlobalMemoryStatusEx(ref MemoryStatus buffer);

    private static string FormatGiB(ulong bytes) =>
        (bytes / 1073741824d).ToString("0.0", CultureInfo.CurrentCulture) + " GiB";

    private bool IsFsr3Available()
    {
        var configured = ReadCfg(FsrDllSetting);
        if (!string.IsNullOrWhiteSpace(configured))
        {
            if (File.Exists(configured)) return true;
            if (Directory.Exists(configured) && File.Exists(Path.Combine(configured, "amd_fidelityfx_upscaler_vk.dll"))) return true;
        }
        var m = Installed();
        if (m != null)
        {
            var exeDir = Path.GetDirectoryName(m.Exe) ?? "";
            if (File.Exists(Path.Combine(exeDir, "amd_fidelityfx_upscaler_vk.dll"))
                || File.Exists(Path.Combine(exeDir, "upscalers", "fsr3", "amd_fidelityfx_upscaler_vk.dll")))
                return true;
        }
        return File.Exists(Path.Combine(folder, "amd_fidelityfx_upscaler_vk.dll"))
            || File.Exists(Path.Combine(folder, "upscalers", "fsr3", "amd_fidelityfx_upscaler_vk.dll"));
    }

    private string PromptName(string v) => v switch
    {
        "auto" => T("Automatic"),
        "xbox" => "Xbox",
        "ps4" => "PlayStation 4",
        "ps5" => "PlayStation 5",
        "nintendo" => "Nintendo",
        _ => v
    };
}
