using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using OracleWindows;

// The window that downloads and deletes models.
internal static class ModelStoreChecks
{
    static void Check(bool ok, string what) { if (!ok) throw new InvalidOperationException("Get models failed: " + what); }
    static IEnumerable<T> Children<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var nested in Children<T>(child)) yield return nested;
        }
    }

    internal static void Run(MainWindow owner, string? output)
    {
        StoreModel[] offered =
        [
            new("acme/small-GGUF:Q4_K_M", "Small 4B", "4B", "Quick answers on any PC.", 2_684_354_560, true, "Fits your graphics card", true),
            new("acme/coming-GGUF:Q4_K_M", "Coming 9B", "9B", "Good at everyday questions, longer texts and pictures, with a description that needs more than one line.", 6_000_000_000, true, "Fits your graphics card", false),
            new("acme/middle-GGUF:Q4_K_M", "Middle", "12B", "Careful answers.", 7_500_000_000, true, "Partly on the processor, slower", false),
            new("acme/huge-GGUF:Q4_K_M", "Huge 400B", "400B", "The largest.", 240_000_000_000, false, "Too big for this PC", false)
        ];
        KeptModel[] kept = [new("acme/small-GGUF:Q4_K_M", "Small 4B Q4_K_M", 2_684_354_560, true), new("acme/stopped-GGUF:Q8_0", "Stopped", 100, false)];
        StoreDownload[] now = [new("acme/coming-GGUF:Q4_K_M", "Coming 9B", 1_500_000_000, 6_000_000_000, "downloading", ""), new("acme/stopped-GGUF:Q8_0", "Stopped", 5, 10, "failed", ModelStore.Stopped)];
        foreach (int width in new[] { 475, 680 })
            foreach (bool some in new[] { true, false })
            {
                var sheet = new ModelStoreSheet(owner, null);
                sheet.Present(offered, some ? kept : [], some ? now : []);
                var view = (FrameworkElement)sheet.Content;
                void Arrange() { view.Measure(new Size(width, 1200)); view.Arrange(new Rect(0, 0, width, 1200)); view.UpdateLayout(); }
                Arrange();
                Check(!sheet.IsVisible && !sheet.IsLoaded, "the window stays offscreen");
                string[] Names() => [.. Children<Button>(view).Select(b => AutomationProperties.GetName(b)).Where(n => n.Contains(": "))];
                string[] expected = some ? ["Cancel download: Coming 9B", "Continue download: Stopped", "Delete partial files: Stopped", "Download: Middle   ·   12B", "Delete: Small 4B Q4_K_M"]
                    : ["Download: Coming 9B", "Download: Middle   ·   12B"];
                Check(Names().SequenceEqual(expected), "what can be done: " + string.Join(", ", Names()));
                Check(Children<TextBlock>(view).Any(t => t.Text == ModelStore.NoneKept) != some, "nothing downloaded yet");
                foreach (var element in Children<FrameworkElement>(view).Where(e => e is TextBlock or Button or TextBox or ProgressBar && e.ActualWidth > 0))
                {
                    var p = element.TranslatePoint(new Point(), view);
                    Check(p.X >= -1 && p.X + element.ActualWidth <= width + 1, $"fits in {width}: {(element as TextBlock)?.Text}");
                }
                Layout.Save(view, width, 1200, some ? "models-get" : "models-get-first", output);
                if (!some) continue;
                // Numbers change in place. Anything else asks for the rows anew.
                var bar = Children<ProgressBar>(view).Single();
                Check(sheet.Follow([now[0] with { Done = 3_000_000_000 }, now[1]]) && bar.Value == 0.5 && Children<TextBlock>(view).Any(t => t.Text.StartsWith("50%", StringComparison.Ordinal)), "the bar follows");
                Check(!sheet.Follow([now[1]]) && !sheet.Follow([now[0] with { State = "failed" }, now[1]]), "a download that ended");
                Arrange();
                Check(Children<ProgressBar>(view).Single() == bar, "the same bar");
            }
        Console.WriteLine("Downloading and deleting models passed its width, state and name checks.");
    }
}
