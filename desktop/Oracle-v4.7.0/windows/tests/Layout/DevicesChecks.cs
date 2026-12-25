using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using OracleWindows;

// The windows for phones and for the programs a model left running.
internal static class DevicesChecks
{
    static void Check(bool ok, string what) { if (!ok) throw new InvalidOperationException("Devices failed: " + what); }
    static IEnumerable<T> Children<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var nested in Children<T>(child)) yield return nested;
        }
    }
    static FrameworkElement Arrange(Window sheet, int width, int height)
    {
        var view = (FrameworkElement)sheet.Content;
        view.Measure(new Size(width, height));
        view.Arrange(new Rect(0, 0, width, height));
        view.UpdateLayout();
        return view;
    }
    static byte[] Checkered()
    {
        var pixels = Enumerable.Range(0, 29 * 29).Select(i => (byte)((i * 7 + i / 29) % 3 == 0 ? 0 : 255)).ToArray();
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(BitmapSource.Create(29, 29, 96, 96, PixelFormats.Gray8, null, pixels, 29)));
        using var stream = new System.IO.MemoryStream();
        encoder.Save(stream);
        return stream.ToArray();
    }
    static void Fits(FrameworkElement view, int width, string name)
    {
        foreach (var button in Children<Button>(view).Where(b => b.Visibility == Visibility.Visible)) Check((AutomationProperties.GetName(button) is { Length: > 0 } said ? said : button.Content as string ?? "") is { Length: > 1 }, name + ": every button has a name");
        foreach (var element in Children<FrameworkElement>(view).Where(e => e is TextBlock or Button or ComboBox or TextBox or Image && e.ActualWidth > 0))
        {
            var p = element.TranslatePoint(new Point(), view);
            Check(p.X >= -1 && p.X + element.ActualWidth <= width + 1, $"{name} fits in {width}: {(element as TextBlock)?.Text}");
        }
    }

    internal static void Run(MainWindow owner, string? output)
    {
        var now = DateTimeOffset.Now;
        PairedDevice[] devices = [new("0a1b2c3d4e5f6071", "Alex’s iPhone with a long name that somebody typed", "app", now.AddMinutes(-20)), new("0a1b2c3d4e5f6072", "Kitchen iPad", "browser", now.AddDays(-3))];
        var on = new RemoteAccess("tailscale", "on", "https://gaming-pc.example-name.ts.net", "", "", [], []);
        var taken = new RemoteAccess("tailscale", "error", "", "Another program already uses this PC’s Tailscale address.", "", [new("Give Oracle its own address", "Leaves the other one as it is. Oracle will be at https://gaming-pc.example-name.ts.net:8443.", "Keep both", ""), new("Use this address for Oracle", "Stops sharing what is there now through Tailscale. Oracle will be at https://gaming-pc.example-name.ts.net.", "Replace", "x")], ["Or remove it yourself: in a terminal, run tailscale serve reset, then choose Tailscale again."]);
        foreach (int width in new[] { 475, 680 })
            foreach (var (name, access, paired, expect, missing, buttons) in new (string, RemoteAccess, PairedDevice[], string[], string[], string[])[]
            {
                ("off", new("off", "off", "", "", "", [], []), [], [Devices.RemoteOff, Devices.NoDevices, "Paired devices"], ["On"], []),
                ("install", new("tailscale", "needs-install", "", "Install Tailscale on this PC, then sign in.", "https://tailscale.com/download", [], []), [], ["Tailscale isn’t installed", Devices.RemoteOff], [], ["Download Tailscale…"]),
                ("taken", taken, devices[..1], ["Something else uses this PC’s Tailscale address", "Give Oracle its own address"], [], ["Keep both", "Replace"]),
                ("on", on, devices, ["On", "Paired devices   ·   2", "Kitchen iPad"], [Devices.RemoteOff], ["Make a pairing code"])
            })
            {
                var sheet = new DevicesSheet(owner, null);
                sheet.Present(access, paired);
                var view = Arrange(sheet, width, 1100);
                Check(!sheet.IsVisible && !sheet.IsLoaded, "the window stays offscreen");
                string[] texts = [.. Children<TextBlock>(view).Select(t => t.Text)];
                foreach (string text in expect) Check(texts.Contains(text), $"{name} shows “{text}”");
                foreach (string text in missing) Check(!texts.Contains(text), $"{name} does not show “{text}”");
                foreach (string text in buttons) Check(Children<Button>(view).Any(b => b.Content as string == text), $"{name} offers “{text}”");
                Check(Children<Button>(view).Any(b => b.Content as string == "Make a pairing code") == access.On, "a code only when a phone can reach this PC");
                Check(((CouncilChoice)Children<ComboBox>(view).Single().SelectedItem).Value == access.Mode, "how it is set");
                Fits(view, width, name);
                Layout.Save(view, width, 780, "devices-" + name, output);
                if (!access.On) continue;
                foreach (bool pictured in new[] { true, false })
                {
                    sheet.Present(new PhoneCode("ABCD-EF23", now.AddMinutes(9.5), access.Address, pictured ? Checkered() : [1, 2, 3]));
                    view = Arrange(sheet, width, 1100);
                    string[] typed = [.. Children<TextBox>(view).Where(b => b.IsReadOnly).Select(b => b.Text)];
                    Check(typed.SequenceEqual(["ABCD-EF23", access.Address]), "the code and the address can be copied: " + string.Join(", ", typed));
                    Check(Children<Image>(view).Any(i => i.Width == 168) == pictured, "the code as a picture, when it is one");
                    Check(Children<TextBlock>(view).Any(t => t.Text.StartsWith("Expires in 9:", StringComparison.Ordinal)) && Children<Button>(view).Any(b => b.Content as string == "Make a new code"), "how long it lasts");
                    Fits(view, width, "code");
                    if (pictured) Layout.Save(view, width, 900, "devices-code", output);
                }
                sheet.Present(access with { State = "error" }, paired);
                Check(!Children<TextBox>(Arrange(sheet, width, 1100)).Any(b => b.Text == "ABCD-EF23"), "a code that no longer works is gone");
            }

        foreach (int width in new[] { 475, 680 })
            foreach (bool some in new[] { true, false })
            {
                var sheet = new ProgramsSheet(owner, null);
                sheet.Present(some ? [new("p3", "python -m http.server 8000 --directory \"C:\\Example\\A folder with a long name\\public\"", @"C:\Example\A folder with a long name", now.AddMinutes(-40)), new("p1", "npm run dev", "", now.AddDays(-1))] : []);
                var view = Arrange(sheet, width, 480);
                Check(Children<TextBlock>(view).Any(t => t.Text == (some ? Devices.ProgramsHelp : Devices.NoPrograms)), "what this list is");
                Check(Children<Button>(view).Count(b => b.Content as string == "Stop") == (some ? 2 : 0), "each can be stopped");
                Fits(view, width, "programs");
                if (some) Layout.Save(view, width, 480, "programs", output);
            }
        Console.WriteLine("Phones, pairing code, remote access and running programs passed their width, state and name checks.");
    }
}
