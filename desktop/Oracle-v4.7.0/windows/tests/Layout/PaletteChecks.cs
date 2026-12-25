using System.IO;
using System.Reflection;
using System.Windows;
using System.Windows.Automation;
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
            using var chats = (OracleChats)Field("chats").GetValue(owner)!;
            using var tools = (ServiceToolsApi)Field("modelTools").GetValue(owner)!;
            using var lifetime = (CancellationTokenSource)Field("lifetime").GetValue(owner)!;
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
            foreach (string name in new[] { "Eco", "Standard", "Fast", "Turbo", "Adaptive", "benchmark" })
            {
                palette.Query.Text = name;
                Check(palette.Highlighted?.Title == "Local model speed…", "find speed by " + name);
            }
            Check(!commands.Any(c => c.Key == Key.Y), "no question means no review");
            Draw(458, 390, "speed");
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
            Check(AutomationProperties.GetName(owner.ChatRouteButton).Contains("direct"),
                "the route chooser has an accessible label");
            // Exercise real route commands against the offscreen fixture. A synthetic
            // connection avoids both a service launch and a model discovery request.
            Field("connected").SetValue(owner, true);
            var model = new ServiceModel("demo", "Example model", "Delphi", "loaded",
                true, true, 32768, 65536, true, true, "Q4");
            Field("toolsState").SetValue(owner, new ServiceToolsState(model, [model], true, false,
                false, false, "", true, false));
            var off = new Options(SearchDefault: false);
            var on = off with { SearchDefault = true };
            Conversation Current() => (Conversation)Field("current").GetValue(owner)!;
            void CheckCaption(string mode)
            {
                owner.Surface.Measure(new Size(478, 610));
                owner.Surface.Arrange(new Rect(0, 0, 478, 610));
                owner.Surface.UpdateLayout();
                Check(owner.ChatMode.Text == mode && owner.ReplyDestination.Text == owner.Connection.Text &&
                    owner.ReplyDestination.ActualWidth > 20, "visible compact destination for " + mode);
            }
            commands.Single(c => c.Title == "New Oracle chat").Run();
            Check(Current().ServiceId == "" && owner.Web.IsChecked == false && owner.Connection.Text == "Delphi" &&
                !MainWindow.UpdateDirectSearch(Current(), off, on), "shared routing ignores direct search defaults");
            CheckCaption("ORACLE");
            commands.Single(c => c.Title == "New direct chat").Run();
            Check(Current().ServiceId == null && owner.ServiceChoice.Visibility == Visibility.Collapsed &&
                MainWindow.UpdateDirectSearch(Current(), off, on), "fresh direct chat accepts direct defaults");
            CheckCaption("DIRECT");
            Check(!MainWindow.UpdateDirectSearch(new Conversation { Draft = "Unsent" }, off, on) &&
                !MainWindow.UpdateDirectSearch(new Conversation { PendingImage = "fixture" }, off, on) &&
                !MainWindow.UpdateDirectSearch(new Conversation { Search = false }, off, on) &&
                !MainWindow.UpdateDirectSearch(new Conversation { Temporary = true }, off, on),
                "changes to direct search defaults preserve drafts, photos, per-chat choices and temporary privacy");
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
            Check(!owner.PaletteActions().Any(c => c.Title == "Local model speed…"), "no restart while busy");
            Check(!Has(Key.M) && !Has(Key.D0) && !Has(Key.N) && Has(Key.F11) && Has(Key.J), "busy controls");
            Check(!owner.PaletteActions().Any(item => item.Title is "New direct chat" or "New Oracle chat" or "Projects" or "Delphi server") &&
                owner.PaletteActions().Any(item => item.Title == "Parallel search"), "busy routing guards and isolated lookup");
            Check(!operation.IsCancellationRequested && !folder.GetFiles().Any(), "search has no side effects");
            Console.WriteLine("Quick actions passed routing, search, keyboard, privacy and offscreen layout checks.");
        }
        finally
        {
            foreach (var file in folder.GetFiles()) file.Delete();
            folder.Delete();
        }
    }
}
