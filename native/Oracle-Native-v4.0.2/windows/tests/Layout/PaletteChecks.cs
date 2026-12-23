using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using OracleWindows;

internal static class PaletteChecks
{
    static void Check(bool valid, string detail)
    {
        if (!valid) throw new Exception("Quick actions failed: " + detail);
    }

    internal static void Run(string? output)
    {
        if (Application.Current is not App { LayoutOnly: true }) throw new InvalidOperationException();
        var folder = Directory.CreateTempSubdirectory("oracle-palette-");
        try
        {
            var owner = new MainWindow(new Workspace(folder.FullName));
            FieldInfo Field(string name) => typeof(MainWindow).GetField(name, BindingFlags.NonPublic | BindingFlags.Instance)!;
            using var api = (Gateway)Field("api").GetValue(owner)!;
            using var local = (LocalServer)Field("owned").GetValue(owner)!;
            Field("loaded").SetValue(owner, true);
            var commands = owner.PaletteActions();
            var palette = new CommandPalette(owner, commands);
            var surface = (FrameworkElement)palette.Content;
            void Draw(int width, int height, string name)
            {
                surface.Measure(new Size(width, height));
                surface.Arrange(new Rect(0, 0, width, height));
                surface.UpdateLayout();
                Check(!palette.IsLoaded && !palette.IsVisible && !owner.IsLoaded, "palette must stay offscreen");
                Check(palette.Query.ActualWidth > 180 && palette.Query.ActualHeight >= 26, "search field sizing");
                if (output == null) return;
                var bitmap = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
                bitmap.Render(surface);
                var png = new PngBitmapEncoder();
                png.Frames.Add(BitmapFrame.Create(bitmap));
                using var file = File.Create(Path.Combine(output, $"palette-{name}-{width}.png"));
                png.Save(file);
            }
            Check(palette.Title.EndsWith(" – Oracle") && palette.Highlighted?.Key == Key.N, "initial action");
            Check(commands.Where(c => c.Key != Key.None).GroupBy(c => c.Shortcut).All(g => g.Count() == 1),
                "shortcuts are unique");
            Check(commands.All(c => !c.Title.Contains("Delete") && !c.Title.Contains("Send")), "no destructive shortcuts");
            Draw(650, 568, "all");
            palette.Move(-1);
            Check(palette.Highlighted == commands.Last(), "up wraps");
            palette.Move(1);
            Check(palette.Highlighted == commands.First(), "down wraps");
            palette.Query.Text = "  GGuF  PC ";
            Check(palette.Count == 1 && palette.Highlighted?.Key == Key.M, "multiple keyword match");
            palette.Query.Text = "ctrl+shift+o";
            Check(palette.Highlighted?.Key == Key.O && palette.Highlighted.Shift, "workspace shortcut");
            palette.Query.Text = "zoom";
            Check(palette.Count == 3, "reading controls");
            palette.Query.Text = "workspace";
            Check(palette.Count >= 5, "workspace commands");
            Draw(458, 390, "filtered");
            palette.Query.Text = "no match in catalogue";
            palette.Move(1);
            Check(palette.Count == 0 && palette.Highlighted == null && palette.Choice == null, "empty search cannot run");
            palette.Query.Clear();
            Check(palette.Count == commands.Count && palette.Highlighted == commands[0], "clearing restores list");
            bool Has(Key key) => owner.PaletteActions().Any(item => item.Key == key);
            var saved = new Conversation { Turns = [new Turn("user", "Sample")] };
            Field("current").SetValue(owner, saved);
            Check(Has(Key.F2) && Has(Key.S), "saved chat actions");
            saved.Earlier = true;
            Check(!Has(Key.F2) && !Has(Key.I) && Has(Key.S), "earlier chat restrictions");
            Field("current").SetValue(owner, new Conversation { Temporary = true, Turns = saved.Turns });
            Check(!Has(Key.F2) && !Has(Key.S) && !owner.PaletteActions().Any(x => x.Title.Contains("Branch")),
                "temporary history guards");
            using var operation = new CancellationTokenSource();
            Field("operation").SetValue(owner, operation);
            Check(!Has(Key.M) && !Has(Key.D0) && !Has(Key.N) && Has(Key.F11) && Has(Key.J), "busy controls");
            Check(!operation.IsCancellationRequested && !folder.GetFiles().Any(), "search has no side effects");
            Console.WriteLine("Quick actions passed search, keyboard, privacy and offscreen layout checks.");
        }
        finally
        {
            foreach (var file in folder.GetFiles()) file.Delete();
            folder.Delete();
        }
    }
}
