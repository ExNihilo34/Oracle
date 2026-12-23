using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using Path = System.Windows.Shapes.Path;

namespace OracleWindows;

internal sealed class SpeedSheet : Sheet
{
    sealed record Choice(SpeedMode Mode, Border Card, RadioButton Radio);
    const string BenchmarkNote = "Benchmarking reloads this local model for six tests per mode. Two rounds use fixed prompts in different orders, never your messages.";
    const string GainHelp = "For each round, Oracle compares matching tasks with Standard and takes the median speed change. This is the lower of the two results.";
    readonly List<Choice> choices = [];
    readonly bool local;
    readonly SpeedMode preference, active, recommendation;

    internal SpeedMode Selection { get; private set; }
    internal bool Benchmark { get; private set; }
    internal bool ChooseModel { get; private set; }

    internal SpeedSheet(MainWindow owner, string? modelName, SpeedMode preference, SpeedMode active, SpeedReport? report)
        : base(owner, "Local model speed", "Restart model", modelName == null || report?.Valid != true ? 666 : 876)
    {
        Width = Math.Min(750, SystemParameters.WorkArea.Width - 30);
        MinHeight = 430;
        local = !string.IsNullOrWhiteSpace(modelName);
        this.preference = preference;
        this.active = active;
        if (!local) report = null;
        bool measured = report?.Valid == true;
        bool turbo = measured && report!.TurboReady;
        recommendation = measured ? report!.Winner : SpeedMode.Standard;

        var hero = new DockPanel();
        var artwork = SpeedIcon("M2,2 L11,11 2,20 M11,2 L20,11 11,20 M20,2 L29,11 20,20", "FocusEdge", 45);
        artwork.Margin = new Thickness(5, 0, 19, 0);
        hero.Children.Add(artwork);
        var summary = new StackPanel();
        var title = Line(local ? modelName! : "Start a model on this PC", 18, "Ink");
        title.TextWrapping = TextWrapping.NoWrap;
        title.TextTrimming = TextTrimming.CharacterEllipsis;
        title.ToolTip = title.Text;
        AutomationProperties.SetHeadingLevel(title, AutomationHeadingLevel.Level1);
        summary.Children.Add(title);
        string caption = !local ? "These controls only work with models Oracle starts on this PC. Other servers keep their own settings."
            : !measured ? $"Running {active}   ·   No benchmark yet"
            : active == recommendation ? $"{active} is running   ·   Recommended"
            : $"Running {active}   ·   Recommended {recommendation}";
        summary.Children.Add(Line(caption, 14, local ? "Mint" : "Soft"));
        hero.Children.Add(summary);
        Body.Children.Add(new Border
        {
            Child = hero, CornerRadius = new CornerRadius(16), Background = ColorOf("InputSurface"),
            BorderBrush = ColorOf("InputEdge"), BorderThickness = new Thickness(1),
            Padding = new Thickness(14, 12, 14, 12), Margin = new Thickness(0, 0, 0, 13)
        });

        var list = new StackPanel();
        KeyboardNavigation.SetTabNavigation(list, KeyboardNavigationMode.Once);
        Body.Children.Add(list);
        void Add(SpeedMode mode, string symbol, string text, string help)
        {
            bool enabled = local && (mode != SpeedMode.Turbo || turbo);
            var panel = new DockPanel();
            var radio = new RadioButton
            {
                Tag = mode, GroupName = "LocalSpeed", IsEnabled = enabled,
                Style = (Style)FindResource("SpeedChoiceMark"), Width = 20, Height = 20,
                Margin = new Thickness(12, 0, 2, 0), VerticalAlignment = VerticalAlignment.Center,
                Cursor = enabled ? Cursors.Hand : Cursors.Arrow
            };
            DockPanel.SetDock(radio, Dock.Right);
            panel.Children.Add(radio);
            panel.Children.Add(new Border
            {
                CornerRadius = new CornerRadius(10), Width = 36, Height = 36,
                Margin = new Thickness(0, 0, 12, 0), Background = ColorOf("Raised"),
                Child = SpeedIcon(symbol, enabled ? "Mint" : "Soft", 18)
            });
            var copy = new StackPanel();
            var name = new StackPanel { Orientation = Orientation.Horizontal };
            var label = Line(mode.ToString(), 15, "Ink");
            label.FontWeight = FontWeights.SemiBold;
            name.Children.Add(label);
            string marker = !local ? "" : mode == SpeedMode.Turbo && !turbo ? "Locked"
                : measured && mode == recommendation ? "Recommended" : mode == active ? "Running" : "";
            if (marker != "")
            {
                var tag = Line(marker, 12, enabled ? "Mint" : "Warn");
                tag.Margin = new Thickness(11, 1, 0, 0);
                name.Children.Add(tag);
            }
            copy.Children.Add(name);
            copy.Children.Add(Line(text, 13));
            panel.Children.Add(copy);
            var card = new Border
            {
                BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(13), Child = panel,
                Padding = new Thickness(12, 7, 12, 7), Margin = new Thickness(0, 0, 0, 6),
                Cursor = enabled ? Cursors.Hand : Cursors.Arrow, ToolTip = help
            };
            int key = choices.Count + 1;
            AutomationProperties.SetName(radio, mode + (marker == "" ? "" : ", " + marker));
            AutomationProperties.SetHelpText(radio, text + " " + help);
            AutomationProperties.SetAcceleratorKey(radio, key.ToString());
            var item = new Choice(mode, card, radio);
            choices.Add(item);
            card.MouseEnter += (_, _) => Paint(item);
            card.MouseLeave += (_, _) => Paint(item);
            radio.IsKeyboardFocusedChanged += (_, _) => Paint(item);
            radio.Checked += (_, _) =>
            {
                if (!enabled) { radio.IsChecked = false; return; }
                Selection = mode;
                foreach (var choice in choices) Paint(choice);
                var target = mode == SpeedMode.Adaptive ? recommendation : mode;
                bool restart = target != this.active;
                Apply.IsEnabled = mode != this.preference || restart;
                Apply.Content = restart ? "Restart model" : Apply.IsEnabled ? "Apply preference" : "In use";
                string change = restart ? $"Restart this local model in {target} mode."
                    : Apply.IsEnabled && mode == target ? $"Keep {target} as your preference without restarting."
                    : Apply.IsEnabled ? $"Choose {mode} and keep {target} running without a restart."
                    : mode == SpeedMode.Adaptive ? $"Adaptive is using {target}." : $"{target} is already in use.";
                Apply.ToolTip = change;
                Status.Text = change + " " + BenchmarkNote;
                AutomationProperties.SetHelpText(Apply, change);
            };
            card.MouseLeftButtonUp += (_, e) =>
            {
                if (!enabled || e.Handled) return;
                radio.Focus();
                radio.IsChecked = true;
                e.Handled = true;
            };
            list.Children.Add(card);
            Paint(item);
        }

        Add(SpeedMode.Standard, "M1,4 H19 M1,10 H19 M1,16 H19",
            "Use the engine’s normal settings.",
            "A reliable starting point without extra prediction steps.");
        Add(SpeedMode.Eco, "M3,16 C-2,3 12,5 18,1 C20,15 14,21 3,16 M1,19 L13,8",
            "Limit CPU threads and cache use to leave room for other apps.",
            "Uses up to four CPU threads, smaller batches and less polling. Replies may take longer.");
        Add(SpeedMode.Fast, "M12,1 L3,12 H9 L8,20 18,8 H11 Z",
            "Predict repeated phrases and check up to 6 tokens at once.",
            "The same model checks each prediction. Repetitive replies may benefit most.");
        Add(SpeedMode.Turbo, "M1,2 L9,10 1,18 M10,2 L18,10 10,18",
            !local || turbo ? "Try longer predictions of up to 12 tokens at a time."
                : measured ? TurboDetail(report!)
                : "Run a benchmark to check whether longer predictions help.",
            "Turbo needs at least a 5% speed gain over Standard in each round and overall, with similar time to first text and total reply time.");
        Add(SpeedMode.Adaptive, "M1,5 H7 M13,5 H19 M1,15 H4 M10,15 H19 M10,2 A3,3 0 1 0 10,8 A3,3 0 1 0 10,2 M7,12 A3,3 0 1 0 7,18 A3,3 0 1 0 7,12",
            measured ? $"Use the recommended setting for this model, currently {recommendation}."
                : "Use Standard until a benchmark recommends a setting.",
            "Uses the benchmark result for this model and PC. No second model or remote service is required.");

        Apply.IsDefault = false;
        ToolTipService.SetShowOnDisabled(Apply, true);
        if (!local)
        {
            Apply.Content = "Local models";
            Status.Text = "Choose a local model first. Opening the model list won’t change this chat.";
            Loaded += (_, _) => Apply.Focus();
            return;
        }

        if (measured) ShowReport(report!);
        var run = ActionButton(measured ? "Benchmark again" : "Run benchmark", (_, _) =>
        {
            Benchmark = true;
            base.Commit();
        });
        Actions.Children.Insert(0, run);
        run.ToolTip = BenchmarkNote;
        AutomationProperties.SetHelpText(run, BenchmarkNote);
        var initial = choices.FirstOrDefault(c => c.Mode == preference && c.Radio.IsEnabled) ?? choices[0];
        initial.Radio.IsChecked = true;
        PreviewKeyDown += OnKey;
        Loaded += (_, _) => initial.Radio.Focus();
    }

    TextBlock Line(string text, int size, string tone = "Soft")
    {
        var line = Note(text, size, tone);
        line.Margin = new Thickness(0);
        return line;
    }

    static string TurboDetail(SpeedReport report)
    {
        var standard = report.Rows.Single(r => r.Mode == SpeedMode.Standard);
        var trial = report.Rows.FirstOrDefault(r => r.Mode == SpeedMode.Turbo);
        if (trial == null || trial.Runs != standard.Runs) return "No complete comparison with Standard. Run the benchmark again.";
        if (trial.TokensPerSecond <= standard.TokensPerSecond) return "Turbo was no faster than Standard in the benchmark.";
        if (trial.TokensPerSecond < standard.TokensPerSecond * 1.05) return "The overall speed gain over Standard was below 5%.";
        if (trial.ConservativeGain is < .05) return "Turbo needs a 5% gain in both rounds. At least one fell short.";
        if (trial.ConservativeGain == null && trial.Runs != 3) return "Run the benchmark again to compare both rounds.";
        return trial.TotalMs > standard.TotalMs * 1.05 ? "Standard finished replies sooner in the benchmark."
            : "Standard showed the first text sooner in the benchmark.";
    }

    Path SpeedIcon(string geometry, string brush, double width) => new()
    {
        Data = Geometry.Parse(geometry), Stretch = Stretch.Uniform, Width = width, Height = width,
        Stroke = ColorOf(brush), StrokeThickness = width > 24 ? 3 : 1.65, StrokeLineJoin = PenLineJoin.Round,
        StrokeStartLineCap = PenLineCap.Round, StrokeEndLineCap = PenLineCap.Round,
        HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center,
        IsHitTestVisible = false
    };

    void Paint(Choice choice)
    {
        bool selected = choice.Mode == Selection && choice.Radio.IsChecked == true;
        choice.Card.BorderBrush = ColorOf(choice.Radio.IsKeyboardFocused ? "Ink" : selected ? "FocusEdge" :
            choice.Radio.IsEnabled && choice.Card.IsMouseOver ? "Mint" : "Edge");
        choice.Card.Background = ColorOf(selected ? "InputSurface" : choice.Radio.IsEnabled ? "Panel" : "Side");
    }

    internal bool SelectKey(Key key)
    {
        if (!local) return false;
        var enabled = choices.Where(c => c.Radio.IsEnabled).ToList();
        int index = enabled.FindIndex(c => c.Mode == Selection);
        var choice = key switch
        {
            >= Key.D1 and <= Key.D5 => choices[key - Key.D1],
            Key.Down or Key.Right => enabled[(index + 1) % enabled.Count],
            Key.Up or Key.Left => enabled[(index + enabled.Count - 1) % enabled.Count],
            _ => null
        };
        if (choice == null || !choice.Radio.IsEnabled) return false;
        choice.Radio.Focus();
        choice.Radio.IsChecked = true;
        return true;
    }

    void OnKey(object sender, KeyEventArgs e)
    {
        if (Keyboard.Modifiers != ModifierKeys.None) return;
        if (e.Key is >= Key.D1 and <= Key.D5 || Keyboard.FocusedElement is RadioButton)
            e.Handled = SelectKey(e.Key);
    }

    protected override void Commit()
    {
        if (!Apply.IsEnabled) return;
        ChooseModel = !local;
        base.Commit();
    }

    // Never round an ineligible 4.99% up to the 5% threshold in the UI.
    static string Gain(double value) => value switch
    {
        > .049 and < .05 => "<5%",
        > 0 and < .001 => "<+0.1%",
        < 0 and > -.001 => ">−0.1%",
        _ => value.ToString("+0.#%;−0.#%;0%")
    };

    FrameworkElement SpeedCell(SpeedRow result, double fastest, TextBlock value)
    {
        var cell = new StackPanel { Margin = new Thickness(4, 2, 2, 5) };
        cell.Children.Add(value);
        // Every row uses the same zero baseline and the fastest measured rate.
        double fraction = result.TokensPerSecond / fastest;
        var track = new Grid { Height = 4 };
        track.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(fraction, GridUnitType.Star) });
        track.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1 - fraction, GridUnitType.Star) });
        var rail = new Border { Background = ColorOf("Edge"), CornerRadius = new CornerRadius(2) };
        Grid.SetColumnSpan(rail, 2);
        track.Children.Add(rail);
        track.Children.Add(new Border
        {
            Tag = result.Mode, CornerRadius = new CornerRadius(2),
            Background = ColorOf(result.Mode == recommendation ? "Lumen" : "Soft")
        });
        cell.Children.Add(track);
        return cell;
    }

    void ShowReport(SpeedReport report)
    {
        static string Time(double ms) => ms < 1 ? "<1 ms" : ms < 1000 ? $"{ms:N0} ms" : $"{ms / 1000:N2} s";
        static string Ram(long bytes) => bytes >= 1L << 30
            ? $"{bytes / (double)(1L << 30):N2} GiB" : bytes < 1L << 20 ? "<1 MiB" : $"{bytes / (double)(1L << 20):N0} MiB";
        var rows = report.Rows.ToDictionary(r => r.Mode);
        double fastest = report.Rows.Max(r => r.TokensPerSecond);
        bool legacy = report.Rows.Any(r => r.Mode != SpeedMode.Standard && r.ConservativeGain == null);
        var header = new DockPanel { Margin = new Thickness(2, 6, 2, 0) };
        if (recommendation != SpeedMode.Standard)
        {
            double gain = rows[recommendation].TokensPerSecond / rows[SpeedMode.Standard].TokensPerSecond - 1;
            var summary = Line($"{recommendation}   {Gain(gain)} vs Standard", 13, "Mint");
            summary.VerticalAlignment = VerticalAlignment.Center;
            summary.ToolTip = "Overall change in median tokens per second.";
            AutomationProperties.SetName(summary, $"{recommendation} generated {Gain(gain)} more tokens per second than Standard.");
            DockPanel.SetDock(summary, Dock.Right);
            header.Children.Add(summary);
        }
        var heading = Line("Benchmark results", 15, "Ink");
        heading.FontWeight = FontWeights.SemiBold;
        AutomationProperties.SetHeadingLevel(heading, AutomationHeadingLevel.Level2);
        header.Children.Add(heading);
        Body.Children.Add(header);
        var note = Line(legacy ? "Earlier results lack per-round gains. Run the benchmark again to compare both rounds."
            : "Min. gain shows the smaller of two speed changes against Standard. Times and speed are medians.", 13);
        note.Margin = new Thickness(2, 1, 0, 6);
        Body.Children.Add(note);

        var grid = new Grid();
        foreach (double weight in new[] { 1.31, .60, 1.17, 1.02, 1.08, .90, 1.33 })
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(weight, GridUnitType.Star) });
        grid.ColumnDefinitions[0].MinWidth = 68;
        string[] columns = ["Mode", "Runs", "Tokens/s", "Min. gain", "First text", "Total", "Peak RAM"];
        string[] details = ["Local speed setting", "Completed tests for this mode",
            "Median tokens per second. Longer bars mean faster generation.", GainHelp,
            "Time until the first text appeared", "Time to complete the reply", "Peak RAM used by the local model engine"];
        void Place(FrameworkElement element, int row, int col, int span = 1)
        {
            Grid.SetRow(element, row);
            Grid.SetColumn(element, col);
            Grid.SetColumnSpan(element, span);
            grid.Children.Add(element);
        }
        void Row(SpeedMode? mode)
        {
            int row = grid.RowDefinitions.Count;
            grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            bool winner = mode == recommendation;
            bool labels = mode == null;
            var result = mode == null ? null : rows.GetValueOrDefault(mode.Value);
            if (winner)
                Place(new Border { Background = ColorOf("InputSurface"), CornerRadius = new CornerRadius(7) },
                    row, 0, columns.Length);
            if (!labels && result == null)
            {
                var missing = Line("No complete measurement. Try the benchmark again.", 13, "Warn");
                missing.Margin = new Thickness(4, 6, 0, 6);
                AutomationProperties.SetName(missing, mode + ". " + missing.Text);
                Place(missing, row, 1, columns.Length - 1);
            }
            string[] values = labels ? columns : result == null ? [mode.ToString()!] :
                [result.Mode.ToString(), result.Runs.ToString(),
                    result.TokensPerSecond < .1 ? "<0.1" : result.TokensPerSecond.ToString("N1"),
                    result.Mode == SpeedMode.Standard ? "Base" : result.ConservativeGain is double delta ? Gain(delta) : "—",
                    Time(result.FirstMs), Time(result.TotalMs), Ram(result.PeakBytes)];
            for (int col = 0; col < values.Length; col++)
            {
                var cell = Line(values[col], labels ? 12 : 13, labels ? "Soft" : winner ? "Mint" : "Ink");
                cell.FontWeight = labels || col == 0 ? FontWeights.SemiBold : FontWeights.Normal;
                cell.VerticalAlignment = VerticalAlignment.Center;
                cell.ToolTip = details[col];
                cell.TextAlignment = col == 0 ? TextAlignment.Left : TextAlignment.Right;
                cell.Margin = new Thickness(col == 0 ? 6 : 0, 3, col == columns.Length - 1 ? 6 : 1, 3);
                if (!labels) AutomationProperties.SetName(cell, $"{mode} {columns[col]} {values[col]}");
                if (col == 2 && result != null)
                {
                    cell.Margin = new Thickness(0, 0, 0, 1);
                    Place(SpeedCell(result, fastest, cell), row, col);
                }
                else Place(cell, row, col);
            }
        }
        Row(null);
        foreach (var mode in new[] { SpeedMode.Standard, SpeedMode.Eco, SpeedMode.Fast, SpeedMode.Turbo })
            Row(mode);
        Body.Children.Add(new Border
        {
            Child = grid, Background = ColorOf("Side"), BorderBrush = ColorOf("Edge"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(12), Padding = new Thickness(6, 4, 6, 4)
        });
    }
}
