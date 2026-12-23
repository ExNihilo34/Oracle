using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using OracleWindows;

// Synthetic measurements only. No model process, real dialog or benchmark starts.
internal static class SpeedSheetChecks
{
    static void Check(bool ok, string item)
    {
        if (!ok) throw new InvalidOperationException("Local speed picker failed: " + item);
    }

    static IEnumerable<T> Visuals<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var descendant in Visuals<T>(child)) yield return descendant;
        }
    }

    static FrameworkElement Draw(SpeedSheet sheet, string name, int width, int height, string? output)
    {
        var view = (FrameworkElement)sheet.Content;
        view.Measure(new Size(width, height));
        view.Arrange(new Rect(0, 0, width, height));
        view.UpdateLayout();
        Check(!sheet.IsVisible && !sheet.IsLoaded && sheet.DialogResult == null, "offscreen " + name);
        foreach (var b in Visuals<Button>(view))
        {
            var p = b.TranslatePoint(new Point(), view);
            Check(p.X >= 0 && p.Y >= 0 && p.X + b.ActualWidth <= width + 1 && p.Y + b.ActualHeight <= height + 1,
                "footer action within " + name);
        }
        var controls = Visuals<RadioButton>(view).ToArray();
        Check(controls.Length == 5 && controls.All(r => r.ActualWidth == 20 && r.ActualHeight == 20),
            "all five selection marks");
        Layout.Save(view, width, height, name, output);
        return view;
    }

    internal static void Run(MainWindow owner, string? output)
    {
        Check(Application.Current is App { LayoutOnly: true }, "isolated preview");
        const string model = "Example local model";
        static RadioButton Radio(FrameworkElement root, SpeedMode mode) =>
            Visuals<RadioButton>(root).Single(r => r.Tag is SpeedMode value && value == mode);
        static Button ButtonFor(FrameworkElement root, string name) =>
            Visuals<Button>(root).Single(b => b.Content as string == name);
        static bool Text(FrameworkElement root, string phrase) =>
            Visuals<TextBlock>(root).Any(t => t.Text.Contains(phrase, StringComparison.OrdinalIgnoreCase));
        static Dictionary<SpeedMode, Border> Bars(FrameworkElement root) =>
            Visuals<Border>(root).Where(b => b.Tag is SpeedMode).ToDictionary(b => (SpeedMode)b.Tag);

        var first = new SpeedSheet(owner, model, SpeedMode.Standard, SpeedMode.Standard, null);
        var firstView = Draw(first, "speed-first", 750, 620, output);
        var restart = ButtonFor(firstView, "In use");
        Check(first.Selection == SpeedMode.Standard && !restart.IsEnabled && !restart.IsDefault &&
            ButtonFor(firstView, "Run benchmark").IsEnabled && !Radio(firstView, SpeedMode.Turbo).IsEnabled &&
            !Text(firstView, "Tokens/s") && Text(firstView, "fixed prompts"), "unmeasured modes and benchmark consent");
        Check(Text(firstView, "six tests per mode") && Text(firstView, "different orders") &&
            Bars(firstView).Count == 0, "explain the two rounds without unmeasured bars");
        Check(first.SelectKey(Key.Down) && first.Selection == SpeedMode.Eco && restart.IsEnabled &&
            restart.Content as string == "Restart model" &&
            first.SelectKey(Key.D3) && first.Selection == SpeedMode.Fast, "keyboard selection");
        Check(!first.SelectKey(Key.D4) && first.Selection == SpeedMode.Fast && first.SelectKey(Key.Down) &&
            first.Selection == SpeedMode.Adaptive && AutomationProperties.GetHelpText(restart).Contains("Standard") &&
            restart.Content as string == "Apply preference",
            "skip locked Turbo and explain Adaptive fallback");
        Check(first.SelectKey(Key.Down) && first.Selection == SpeedMode.Standard && !restart.IsEnabled &&
            first.DialogResult == null && !first.Benchmark && !first.ChooseModel, "navigation cannot restart or benchmark");

        var standard = new SpeedRow(SpeedMode.Standard, 20, 540, 4200, 4L << 30, 3);
        var eco = new SpeedRow(SpeedMode.Eco, 17, 630, 4800, 3L << 30, 3);
        var fast = new SpeedRow(SpeedMode.Fast, 24, 510, 3600, 4L << 30, 3);
        var turbo = new SpeedRow(SpeedMode.Turbo, 26, 570, 3300, 5L << 30, 3);
        var legacy = new SpeedReport([standard, eco, fast, turbo]);
        var prior = new SpeedSheet(owner, model, SpeedMode.Standard, SpeedMode.Standard, legacy);
        var oldView = Draw(prior, "speed-earlier", 750, 810, output);
        Check(Text(oldView, "Earlier results") && Text(oldView, "—") && Bars(oldView).Count == 4,
            "keep earlier speeds without inventing per-round gains");
        standard = standard with { Runs = 6, ConservativeGain = 0 };
        eco = eco with { Runs = 6, ConservativeGain = -.18 };
        fast = fast with { Runs = 6, ConservativeGain = .16 };
        turbo = turbo with { Runs = 6, ConservativeGain = .25 };
        var measured = new SpeedReport([standard, eco, fast, turbo]);
        var sheet = new SpeedSheet(owner, model, SpeedMode.Adaptive, SpeedMode.Turbo, measured);
        var view = Draw(sheet, "speed", 750, 810, output);
        Check(measured.TurboReady && measured.Winner == SpeedMode.Turbo && Radio(view, SpeedMode.Turbo).IsEnabled &&
            Text(view, "Turbo is running") &&
            AutomationProperties.GetName(Radio(view, SpeedMode.Turbo)).Contains("Recommended") &&
            sheet.Selection == SpeedMode.Adaptive && !ButtonFor(view, "In use").IsEnabled,
            "selected preference differs from running recommendation");
        Check(Text(view, turbo.TokensPerSecond.ToString("N1")) && Text(view, "570 ms") &&
            Text(view, (turbo.TotalMs / 1000).ToString("N2") + " s") && Text(view, (5d).ToString("N2") + " GiB") &&
            Text(view, "Runs") && ButtonFor(view, "Benchmark again").IsEnabled, "actual supplied values and units");
        var bars = Bars(view);
        Check(bars.Count == 4 && bars[SpeedMode.Turbo].ActualWidth > 50 && measured.Rows.All(r =>
            Math.Abs(bars[r.Mode].ActualWidth - bars[SpeedMode.Turbo].ActualWidth *
                r.TokensPerSecond / turbo.TokensPerSecond) <= 1.5), "speed bars share zero and scale to measured throughput");
        Check(Text(view, "Min. gain") && Text(view, "+25%") && Text(view, "−18%") &&
            Text(view, "+30% vs Standard"), "separate overall median improvement from the smaller round gain");
        Check(sheet.SelectKey(Key.D4) && sheet.Selection == SpeedMode.Turbo && ButtonFor(view, "Apply preference").IsEnabled,
            "eligible explicit Turbo choice");
        Radio(view, SpeedMode.Fast).IsChecked = true;
        Check(sheet.Selection == SpeedMode.Fast && sheet.DialogResult == null &&
            Visuals<RadioButton>(view).Count(r => r.IsChecked == true) == 1, "one pending radio selection");
        Draw(sheet, "speed-compact", 475, 480, output);
        var viewport = Visuals<ScrollViewer>(view).Single(v => v.Content is StackPanel);
        viewport.ScrollToEnd();
        view.UpdateLayout();
        var baselineLabel = Visuals<TextBlock>(view).Single(t => AutomationProperties.GetName(t) == "Standard Mode Standard");
        Check(baselineLabel.ActualHeight <= baselineLabel.LineHeight + 1, "Standard stays on one line at minimum width");
        Check(Bars(view).Values.All(b => b.ActualWidth > 10 && b.TranslatePoint(new Point(), view).Y > 0 &&
            b.TranslatePoint(new Point(), view).Y < 480), "comparison stays reachable at the narrowest size");
        Layout.Save(view, 475, 480, "speed-table-compact", output);

        var slow = new SpeedReport([standard, fast, turbo with { FirstMs = 1900 }]);
        var limited = new SpeedSheet(owner, model, SpeedMode.Turbo, SpeedMode.Standard, slow);
        var lockedView = Draw(limited, "speed-locked", 750, 810, output);
        Check(limited.Selection == SpeedMode.Standard && !limited.SelectKey(Key.D4) &&
            slow.Winner == SpeedMode.Fast && !slow.TurboReady && Text(lockedView, "first text sooner"),
            "explain a failed benchmark and ignore a stale Turbo preference");
        Check(!Bars(lockedView).ContainsKey(SpeedMode.Eco) && Text(lockedView, "No complete measurement") &&
            Text(lockedView, "Recommended Fast"), "a missing result is marked and has no speed bar");
        var uneven = new SpeedReport([standard, eco, fast, turbo with { ConservativeGain = .04999 }]);
        var mixed = new SpeedSheet(owner, model, SpeedMode.Adaptive, SpeedMode.Fast, uneven);
        var mixedView = Draw(mixed, "speed-mixed", 750, 810, output);
        Check(!mixed.SelectKey(Key.D4) && Text(mixedView, "both rounds") && Text(mixedView, "<5%") &&
            AutomationProperties.GetName(Radio(mixedView, SpeedMode.Fast)).Contains("Recommended"),
            "faster aggregate speed cannot hide a missed round or round up to eligibility");
        var invalid = new SpeedSheet(owner, model, SpeedMode.Standard, SpeedMode.Standard, new SpeedReport([turbo]));
        Check(!invalid.SelectKey(Key.D4), "missing baseline cannot unlock Turbo");

        var offline = new SpeedSheet(owner, null, SpeedMode.Adaptive, SpeedMode.Fast, measured);
        var offlineView = Draw(offline, "speed-no-model", 635, 615, output);
        Check(Visuals<RadioButton>(offlineView).All(r => !r.IsEnabled) && !offline.SelectKey(Key.D2) &&
            ButtonFor(offlineView, "Local models").IsEnabled && !Text(offlineView, "Tokens/s") &&
            Visuals<Button>(offlineView).All(b => b.Content is not ("Run benchmark" or "Benchmark again" or "Restart model")),
            "other servers cannot be restarted or attributed local results");
        Console.WriteLine("Speed picker passed local-only, keyboard, measured results, Turbo and compact layout checks.");
    }
}
