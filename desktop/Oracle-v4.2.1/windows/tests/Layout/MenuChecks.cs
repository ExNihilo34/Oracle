using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using OracleWindows;

// Render the actual menu controls unattached to an HWND. Loading the outer
// template alone doesn't exercise implicit row styles or shortcut columns.
internal static class MenuChecks
{
    static void Check(bool valid, string detail)
    {
        if (!valid) throw new Exception("Menu check failed. " + detail);
    }

    static MenuItem[] Entries(ContextMenu menu) => menu.Items.OfType<MenuItem>().ToArray();

    static void Render(ContextMenu menu, string name, string? output)
    {
        Check(!menu.IsOpen && PresentationSource.FromVisual(menu) == null, "Detached menu required");
        menu.ApplyTemplate();
        menu.Measure(new Size(390, 600));
        int width = Math.Max(290, (int)Math.Ceiling(menu.DesiredSize.Width));
        int height = (int)Math.Ceiling(menu.DesiredSize.Height);
        Check(height is >= 64 and <= 600 && width <= 390, $"{name} bounds {width} by {height}");
        menu.Arrange(new Rect(0, 0, width, height));
        menu.UpdateLayout();
        Check(!menu.IsOpen && PresentationSource.FromVisual(menu) == null, "Menu opened while measuring");
        Check(VisualTreeHelper.GetChildrenCount(menu) != 0 &&
            VisualTreeHelper.GetChild(menu, 0) is Border { Background: SolidColorBrush panel } &&
            panel.Color is { A: >= 235, R: < 64, G: < 76, B: < 80 }, $"{name} dark surface");
        var shortcuts = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var item in Entries(menu))
        {
            string label = item.Header as string ?? "";
            Check(label.Length > 0 && item.Focusable, $"{name} keyboard entry");
            Check(item.ActualWidth >= 168 && item.ActualHeight >= 30, $"{label} hit area {item.RenderSize}");
            var row = item.Template.FindName("Row", item) as Border;
            Check(row != null && row.ActualWidth >= 168 && row.ActualHeight >= 28,
                $"{label} must inherit the Oracle command row template");
            Check(item.Foreground is SolidColorBrush ink && ink.Color is { R: >= 160, G: >= 160, B: >= 160 },
                $"{label} foreground contrast");
            if (!item.IsEnabled) Check(row!.Opacity < .9, $"{label} visually disabled");
            if (!string.IsNullOrEmpty(item.InputGestureText))
            {
                Check(shortcuts.Add(item.InputGestureText), $"{label} duplicate shortcut");
                var gesture = Descendants<TextBlock>(item).FirstOrDefault(t => t.Text == item.InputGestureText);
                Check(gesture is { ActualWidth: > 6 }, $"{label} shortcut visible");
                var title = Descendants<ContentPresenter>(item).FirstOrDefault(t => Equals(t.Content, item.Header));
                Check(title is { ActualWidth: > 20 }, $"{label} rendered title");
                var end = title!.TranslatePoint(new Point(title.ActualWidth, 0), item);
                var start = gesture!.TranslatePoint(new Point(0, 0), item);
                Check(end.X <= start.X + 1 && start.X + gesture.ActualWidth <= item.ActualWidth + 1,
                    $"{label} shortcut collides with the title");
            }
        }
        if (output == null) return;
        var bitmap = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(menu);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(bitmap));
        using var file = File.Create(Path.Combine(output, $"menu-{name}.png"));
        encoder.Save(file);
    }

    static IEnumerable<T> Descendants<T>(DependencyObject parent) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
        {
            var child = VisualTreeHelper.GetChild(parent, i);
            if (child is T match) yield return match;
            foreach (var nested in Descendants<T>(child)) yield return nested;
        }
    }

    internal static void Run(string? output)
    {
        if (Application.Current is not App { LayoutOnly: true }) throw new InvalidOperationException("Only for the offscreen layout suite.");
        var folder = Directory.CreateTempSubdirectory("oracle-menu-");
        try
        {
            var owner = new MainWindow(new Workspace(folder.FullName));
            FieldInfo Member(string field) => typeof(MainWindow).GetField(field, BindingFlags.NonPublic | BindingFlags.Instance)!;
            using var gateway = (Gateway)Member("api").GetValue(owner)!;
            using var server = (LocalServer)Member("owned").GetValue(owner)!;
            Member("loaded").SetValue(owner, true);
            var chat = new Conversation { Turns = [new Turn("user", "Synthetic menu example")] };
            Member("current").SetValue(owner, chat);
            var saved = owner.ChatCommands();
            Check(saved.PlacementTarget == owner.Actions, "Commands anchored to the toolbar");
            Check(Entries(saved).All(item => item.Icon != null), "Saved chat action icons");
            static bool Has(ContextMenu menu, string label) => Entries(menu).Any(item => Equals(item.Header, label));
            Check(Has(saved, "Archive chat") && Has(saved, "Export text…") && !Has(saved, "Delete permanently…"),
                "Permanent deletion requires an archived conversation");
            Render(saved, "chat", output);
            chat.Archived = true;
            var archive = owner.ChatCommands();
            Check(Has(archive, "Restore chat") && Has(archive, "Delete permanently…") && !Has(archive, "Rename"), "Archive actions");
            chat.Archived = false;
            chat.Earlier = true;
            var earlier = owner.ChatCommands();
            Check(Has(earlier, "Branch conversation") && !Has(earlier, "Pin chat") && !Has(earlier, "Archive chat"),
                "Earlier conversations stay read-only");
            Member("current").SetValue(owner, new Conversation { Temporary = true, Turns = chat.Turns });
            var temporary = owner.ChatCommands();
            Check(!Has(temporary, "Export text…") && !Has(temporary, "Branch conversation") &&
                !Has(temporary, "Archive chat") && !Has(temporary, "Temporary chat"), "Temporary chat commands");
            using var request = new CancellationTokenSource();
            Member("operation").SetValue(owner, request);
            var busy = owner.ChatCommands();
            Check(Entries(busy).Any(item => Equals(item.Header, "New chat") && !item.IsEnabled) &&
                Entries(busy).Any(item => Equals(item.Header, "Session monitor") && item.IsEnabled), "Available actions while busy");
            Render(busy, "busy", output);
            Member("operation").SetValue(owner, null);

            // The real attachment handler opens a popup. Use equivalent sample
            // entries to exercise the shared template without invoking it.
            var plain = new ContextMenu { Style = (Style)owner.FindResource("Commands") };
            plain.Items.Add(new MenuItem { Header = "Attach a photo…", InputGestureText = "Ctrl+O" });
            plain.Items.Add(new MenuItem { Header = "Insert file text…", InputGestureText = "Ctrl+Shift+I" });
            Render(plain, "attachments", output);
            Check(!owner.IsLoaded && !owner.IsVisible && !request.IsCancellationRequested &&
                !folder.EnumerateFileSystemInfos().Any(), "No window, request, or profile changes");
            Console.WriteLine("OK closed command menus, keyboard hints, dark rows, disabled and history states");
        }
        finally { folder.Delete(); }
    }
}
