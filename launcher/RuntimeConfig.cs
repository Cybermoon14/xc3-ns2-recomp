using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;

namespace Ouroboros;

internal sealed record RuntimeSetting(string File, string Section, string Key, string Label, string Default, string[]? Choices = null, double? Minimum = null, double? Maximum = null)
{
    public string Normalize(string value)
    {
        if (Choices != null && !Choices.Contains(value, StringComparer.Ordinal))
            throw new ArgumentException(Label);
        if (Minimum != null &&
            (!double.TryParse(value, NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out var number)
             || number < Minimum || number > Maximum))
            throw new ArgumentException(Label);
        return value;
    }
}

internal static class RuntimeConfig
{
    private static readonly Regex Header = new(@"^\s*\[([^\]]+)\]\s*(?:[;#].*)?$");
    private static readonly Regex Assignment = new(@"^(\s*([^=;#]+?)\s*=\s*)(.*?)\s*(?:\s+[;#].*)?$");

    private static (int Start, int End, int Entry) Locate(string[] lines, string section, string key)
    {
        int start = -1, end = lines.Length, entry = -1;
        for (int i = 0; i < lines.Length; i++)
        {
            var header = Header.Match(lines[i]);
            if (header.Success)
            {
                if (start >= 0) { end = i; break; }
                if (header.Groups[1].Value.Trim().Equals(section, StringComparison.OrdinalIgnoreCase)) start = i;
            }
            else if (start >= 0)
            {
                var assignment = Assignment.Match(lines[i]);
                if (assignment.Success && assignment.Groups[2].Value.Trim().Equals(key, StringComparison.OrdinalIgnoreCase))
                    entry = i;
            }
        }
        return (start, end, entry);
    }

    public static string Read(string root, RuntimeSetting setting)
    {
        var path = Path.Combine(root, setting.File);
        if (!File.Exists(path)) return setting.Default;
        var lines = File.ReadAllLines(path);
        var (_, _, entry) = Locate(lines, setting.Section, setting.Key);
        return entry < 0 ? setting.Default : Assignment.Match(lines[entry]).Groups[3].Value.Trim();
    }

    public static void Write(string root, RuntimeSetting setting, string value)
    {
        value = setting.Normalize(value);
        var path = Path.Combine(root, setting.File);
        var lines = File.ReadAllLines(path);
        var (start, end, entry) = Locate(lines, setting.Section, setting.Key);
        var modified = lines.ToList();
        var replacement = setting.Key + " = " + value;
        if (entry >= 0) modified[entry] = replacement;
        else if (start >= 0) modified.Insert(end, replacement);
        else modified.AddRange(["", "[" + setting.Section + "]", replacement]);
        AtomicText(path, string.Join(Environment.NewLine, modified) + Environment.NewLine);
    }

    public static void AtomicText(string path, string body)
    {
        var temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temp, body, new UTF8Encoding(false));
            File.Move(temp, path, overwrite: true);
        }
        finally { if (File.Exists(temp)) File.Delete(temp); }
    }
}
