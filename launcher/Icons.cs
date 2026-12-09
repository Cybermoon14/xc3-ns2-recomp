using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Shapes;

namespace Ouroboros;

/// <summary>
/// Original vector geometry icons and controller glyph illustrations for Project Ouroboros.
/// Zero emoji dependencies; scales sharply across 100%..200% DPI.
/// </summary>
internal static class Icons
{
    public static UIElement Vector(string pathData, double size, Brush stroke, bool filled = false, double thickness = 1.65)
    {
        var geom = Geometry.Parse(pathData);
        var path = new System.Windows.Shapes.Path
        {
            Data = geom,
            Stretch = Stretch.Uniform,
            Width = size,
            Height = size,
            StrokeLineJoin = PenLineJoin.Round,
            StrokeStartLineCap = PenLineCap.Round,
            StrokeEndLineCap = PenLineCap.Round,
            VerticalAlignment = VerticalAlignment.Center,
            HorizontalAlignment = HorizontalAlignment.Center
        };
        if (filled) path.Fill = stroke;
        else { path.Stroke = stroke; path.StrokeThickness = thickness; }
        return path;
    }

    public static string NavGeometry(string page) => page switch
    {
        "Home" => "M3,10.5 L12,3 L21,10.5 M5,9.5 V20 H10 V14.5 H14 V20 H19 V9.5",
        "Updates" => Refresh,
        "Installation" => "M12,3 V15 M7,10 L12,15 L17,10 M4,19 H20",
        "Graphics" => "M3,5 H21 V16 H3 Z M8,20 H16 M12,16 V20",
        "Performance" => "M4,18 A9,9 0 1 1 20,18 M12,14 L17,9 M11,14 A1.2,1.2 0 1 0 13,14",
        "Controls" => "M6,9 H18 A4,4 0 0 1 21.5,14.5 L20.5,18 A2,2 0 0 1 17.2,18.6 L15,16.5 H9 L6.8,18.6 A2,2 0 0 1 3.5,18 L2.5,14.5 A4,4 0 0 1 6,9 Z M7.5,11.5 V14.5 M6,13 H9 M15.5,12.2 H15.6 M17.5,13.8 H17.6",
        "Audio" => "M4,10 H8 L13,5.5 V18.5 L8,14 H4 Z M16.5,8.5 A5,5 0 0 1 16.5,15.5 M19,6 A8.5,8.5 0 0 1 19,18",
        "Language" => "M12,3 A9,9 0 1 0 12,21 A9,9 0 1 0 12,3 Z M3.5,12 H20.5 M12,3 C14.8,6.2 14.8,17.8 12,21 C9.2,17.8 9.2,6.2 12,3",
        "Mods" => "M12,2.5 L20,7 V17 L12,21.5 L4,17 V7 Z M4,7 L12,11.5 L20,7 M12,11.5 V21.5",
        "Saves" => "M5,4 H16 L20,8 V20 H5 Z M8,4 V9 H15 V4 M8,20 V13 H17 V20",
        "Diagnostics" => "M3,12 H7 L9.5,5.5 L14,18.5 L16.5,12 H21",
        "About" => "M12,3 A9,9 0 1 0 12,21 A9,9 0 1 0 12,3 Z M12,11 V16.5 M12,7.8 V8.1",
        _ => "M4,12 H20"
    };

    public const string PlayTriangle = "M6,4 L20,12 L6,20 Z";
    public const string Folder = "M3,6 H9 L11,8 H21 V19 H3 Z";
    public const string Check = "M4,12.5 L9.5,18 L20,6.5";
    public const string Warning = "M12,3 L22,20 H2 Z M12,10 V14 M12,17 V17.3";
    public const string Refresh = "M20,12 A8,8 0 1 1 17.5,6.2 M20,4 V9 H15";
    public const string SettingsGear = "M12,8 A4,4 0 1 0 12,16 A4,4 0 1 0 12,8 Z M12,2 V4.5 M12,19.5 V22 M2,12 H4.5 M19.5,12 H22 M4.9,4.9 L6.7,6.7 M17.3,17.3 L19.1,19.1 M19.1,4.9 L17.3,6.7 M6.7,17.3 L4.9,19.1";
    public const string Chip = "M7,7 H17 V17 H7 Z M9,3 V7 M15,3 V7 M9,17 V21 M15,17 V21 M3,9 H7 M3,15 H7 M17,9 H21 M17,15 H21";
    public const string External = "M14,4 H20 V10 M10,14 L20,4 M18,14 V19 H5 V6 H10";
    public const string Archive = "M4,5 H20 V9 H4 Z M6,9 V19 H18 V9 M10,13 H14";
    public const string Clipboard = "M9,4 H15 V7 H9 Z M7,5 H5 V20 H19 V5 H17";

    private static SolidColorBrush B(string hex) => new((Color)ColorConverter.ConvertFromString(hex));

    /// <summary>
    /// Stylized original vector controller emblem + authentic face-button glyph row
    /// for Xbox, PlayStation 4, PlayStation 5, Nintendo, and Automatic profiles.
    /// </summary>
    public static UIElement ControllerBadge(string profile, bool compact = false)
    {
        var stack = new StackPanel { Orientation = Orientation.Vertical, HorizontalAlignment = HorizontalAlignment.Left };

        // Controller silhouette frame
        var silhouetteColor = profile switch
        {
            "xbox" => B("#58B68B"),
            "ps4" => B("#4389E8"),
            "ps5" => B("#88B4F8"),
            "nintendo" => B("#D12C50"),
            _ => B("#D1AE84")
        };

        var shell = new Border
        {
            Width = compact ? 42 : 52,
            Height = compact ? 32 : 38,
            CornerRadius = new CornerRadius(8),
            Background = B("#121722"),
            BorderBrush = new SolidColorBrush(((SolidColorBrush)silhouetteColor).Color) { Opacity = 0.45 },
            BorderThickness = new Thickness(1),
            HorizontalAlignment = HorizontalAlignment.Left,
            Margin = new Thickness(0, 0, 0, compact ? 6 : 8)
        };

        if (profile == "auto")
        {
            // Ouroboros dual-arc adaptive icon
            var canvas = new Canvas { Width = 28, Height = 20 };
            canvas.Children.Add(new System.Windows.Shapes.Path
            {
                Data = Geometry.Parse("M4,10 C4,4 13,4 14,10 C15,16 24,16 24,10"),
                Stroke = B("#D12C50"), StrokeThickness = 2.0, StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round
            });
            canvas.Children.Add(new System.Windows.Shapes.Path
            {
                Data = Geometry.Parse("M24,10 C24,4 15,4 14,10 C13,16 4,16 4,10"),
                Stroke = B("#4389E8"), StrokeThickness = 2.0, StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round
            });
            shell.Child = new Viewbox { Child = canvas, Width = compact ? 24 : 30, Height = compact ? 18 : 22 };
        }
        else
        {
            var padPath = profile switch
            {
                "ps5" => "M7,8 H17 C20,8 22,10.5 22.5,14.5 L23,18.5 C23.2,20 21.5,21 20.2,20 L17,17 H7 L3.8,20 C2.5,21 0.8,20 1,18.5 L1.5,14.5 C2,10.5 4,8 7,8 Z M9.5,10 H14.5 V13 H9.5 Z",
                "ps4" => "M6.5,8.5 H17.5 C20,8.5 21.8,11 22.2,15 L22.5,18.5 C22.5,20 20.8,20.8 19.6,19.8 L16.8,17 H7.2 L4.4,19.8 C3.2,20.8 1.5,20 1.5,18.5 L1.8,15 C2.2,11 4,8.5 6.5,8.5 Z M9,9.5 H15 V12.5 H9 Z",
                "xbox" => "M7,7.5 C9,7 15,7 17,7.5 C20,8.5 22,12 22,16.5 C22,19 20,20.5 18.5,19.5 L16,17 H8 L5.5,19.5 C4,20.5 2,19 2,16.5 C2,12 4,8.5 7,7.5 Z M12,9.5 A1.2,1.2 0 1 0 12,11.9 A1.2,1.2 0 1 0 12,9.5",
                _ => "M6.5,7.5 H17.5 C20.2,7.5 22,10.5 22,15 C22,18.5 20,20.2 18.2,19.2 L16,17 H8 L5.8,19.2 C4,20.2 2,18.5 2,15 C2,10.5 3.8,7.5 6.5,7.5 Z M7.5,11.5 A1.2,1.2 0 1 0 7.5,13.9 A1.2,1.2 0 1 0 7.5,11.5"
            };
            shell.Child = Vector(padPath, compact ? 22 : 26, silhouetteColor, filled: false, thickness: 1.5);
        }
        stack.Children.Add(shell);

        // Button glyph preview pills
        stack.Children.Add(GlyphRow(profile));
        return stack;
    }

    public static UIElement GlyphRow(string profile)
    {
        var row = new StackPanel { Orientation = Orientation.Horizontal };
        if (profile is "ps4" or "ps5")
        {
            // Authentic PlayStation geometric shapes: Cross, Circle, Square, Triangle
            row.Children.Add(GlyphShape("M4,4 L10,10 M10,4 L4,10", "#6AA8FF", "Cross"));
            row.Children.Add(GlyphShape("M7,3 A4,4 0 1 0 7,11 A4,4 0 1 0 7,3", "#F06478", "Circle"));
            row.Children.Add(GlyphShape("M3.5,3.5 H10.5 V10.5 H3.5 Z", "#D589D6", "Square"));
            row.Children.Add(GlyphShape("M7,3 L11,10.5 H3 Z", "#55CBA0", "Triangle"));
        }
        else if (profile == "xbox")
        {
            row.Children.Add(GlyphLetter("A", "#58B68B"));
            row.Children.Add(GlyphLetter("B", "#E54B63"));
            row.Children.Add(GlyphLetter("X", "#4389E8"));
            row.Children.Add(GlyphLetter("Y", "#E2B14C"));
        }
        else if (profile == "nintendo")
        {
            row.Children.Add(GlyphLetter("B", "#E5E7EF"));
            row.Children.Add(GlyphLetter("A", "#D12C50"));
            row.Children.Add(GlyphLetter("Y", "#E5E7EF"));
            row.Children.Add(GlyphLetter("X", "#E5E7EF"));
        }
        else
        {
            // Auto: compact dual-family indicator
            row.Children.Add(GlyphLetter("A", "#58B68B"));
            row.Children.Add(GlyphShape("M4,4 L10,10 M10,4 L4,10", "#6AA8FF", "Cross"));
            row.Children.Add(GlyphShape("M7,3 A4,4 0 1 0 7,11 A4,4 0 1 0 7,3", "#F06478", "Circle"));
            row.Children.Add(GlyphLetter("B", "#D1AE84"));
        }
        return row;
    }

    private static Border GlyphLetter(string ch, string hex) => new()
    {
        Width = 22,
        Height = 22,
        CornerRadius = new CornerRadius(11),
        Background = B("#111520"),
        BorderBrush = B(hex),
        BorderThickness = new Thickness(1.3),
        Margin = new Thickness(0, 0, 5, 0),
        Child = new TextBlock
        {
            Text = ch,
            FontSize = 10.5,
            FontWeight = FontWeights.Bold,
            Foreground = B(hex),
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center
        }
    };

    private static Border GlyphShape(string data, string hex, string tip) => new()
    {
        Width = 22,
        Height = 22,
        CornerRadius = new CornerRadius(11),
        Background = B("#111520"),
        BorderBrush = new SolidColorBrush(((SolidColorBrush)B(hex)).Color) { Opacity = 0.72 },
        BorderThickness = new Thickness(1.3),
        Margin = new Thickness(0, 0, 5, 0),
        ToolTip = tip,
        Child = new System.Windows.Shapes.Path
        {
            Data = Geometry.Parse(data),
            Stroke = B(hex),
            StrokeThickness = 1.5,
            Width = 10,
            Height = 10,
            Stretch = Stretch.Uniform,
            HorizontalAlignment = HorizontalAlignment.Center,
            VerticalAlignment = VerticalAlignment.Center,
            StrokeStartLineCap = PenLineCap.Round,
            StrokeEndLineCap = PenLineCap.Round,
            StrokeLineJoin = PenLineJoin.Round
        }
    };
}
