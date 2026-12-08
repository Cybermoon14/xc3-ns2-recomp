using System.Reflection;
using System.Text.Json;

namespace Ouroboros;

internal sealed class Locale
{
    public const string Default = "en-US";
    public static readonly string[] Names = ["English", "Português (Brasil)", "简体中文", "日本語", "Español"];
    public static readonly string[] Codes = [Default, "pt-BR", "zh-CN", "ja-JP", "es-ES"];

    private readonly Dictionary<string, string> english = Read(Default);
    private Dictionary<string, string> selected = new();
    public string Code { get; private set; } = Default;
    public int Index => Array.IndexOf(Codes, Code);

    public void Select(string? code)
    {
        Code = Codes.Contains(code, StringComparer.Ordinal) ? code! : Default;
        selected = Code == Default ? english : Read(Code);
    }

    public static string FromLegacyIndex(int? value) =>
        value is >= 0 && value < Codes.Length ? Codes[value.Value] : Default;

    private static Dictionary<string, string> Read(string code)
    {
        using var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream($"Localization.{code}.json");
        return stream is null ? new() : JsonSerializer.Deserialize<Dictionary<string, string>>(stream) ?? new();
    }

    internal static string Resolve(string key, IReadOnlyDictionary<string, string> localized, IReadOnlyDictionary<string, string> fallback)
    {
        if (localized.TryGetValue(key, out var value) && !string.IsNullOrWhiteSpace(value))
            return value;
        return fallback.GetValueOrDefault(key, key);
    }

    public string this[string key] => Resolve(key, selected, english);
}
