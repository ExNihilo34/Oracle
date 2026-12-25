using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace OracleWindows;

public partial class MainWindow
{
    internal static string StepTime(int ms)
    {
        if (ms < 1) return "";
        if (ms < 1000) return $"{ms:N0} ms";
        if (ms < 60000) return $"{ms / 1000d:0.###} s";
        int seconds = ms / 1000 % 60;
        return seconds == 0 ? $"{ms / 60000} min" : $"{ms / 60000} min {seconds} s";
    }

    internal FrameworkElement ActivityView(ReplyActivity activity, bool incomplete = false)
    {
        long total = activity.Steps.LongLength + Math.Max(0, activity.Omitted);
        bool hasRate = double.IsFinite(activity.Rate) && activity.Rate > 0;
        if (total == 0 && activity.Tokens <= 0 && !hasRate && !incomplete) return new Border { Visibility = Visibility.Collapsed };

        // An earlier skipped step must not obscure a later failure. The expanded
        // list always keeps the original order, including limited or undone work.
        var problem = activity.Steps.FirstOrDefault(step => step.Attention &&
            step.Outcome is "Failed" or "Timed out" or "Approval timed out" or "Reported an error")
            ?? activity.Steps.FirstOrDefault(step => step.Attention);
        string accent = problem != null || incomplete ? "Warn" : total == 0 ? "Soft" : "Mint";
        string title = total == 0 ? "No recorded steps" : total == 1 ? "1 step" : $"{total:N0} steps";
        string alert = problem == null ? "" : $"{problem.Label} · {problem.Outcome}";
        string tokens = activity.Tokens <= 0 ? "" : activity.Tokens == 1 ? "1 token" : $"{activity.Tokens:N0} tokens";
        string rate = !hasRate ? "" : activity.Rate < .01 ? "<0.01 tokens/s" : $"{activity.Rate:0.##} tokens/s";
        string metrics = string.Join("   ·   ", new[] { tokens, rate }.Where(t => t.Length > 0));
        int automatic = activity.Steps.Count(step => step.Auto);
        string auto = automatic == 0 ? "" : automatic == 1 ? "Auto allowed 1 action" : $"Auto allowed {automatic:N0} actions";
        string summary = string.Join(". ", new[] { title, alert, auto, metrics }.Where(t => t.Length > 0));

        TextBlock Label(string text, string tone, bool strong = false) => new()
        {
            Text = text, Foreground = B(tone), FontSize = 13, VerticalAlignment = VerticalAlignment.Center,
            TextWrapping = TextWrapping.Wrap, FontWeight = strong ? FontWeights.SemiBold : FontWeights.Normal
        };
        var view = new StackPanel { Margin = new Thickness(0, 7, 0, 0) };
        var toggle = new Button
        {
            Style = (Style)FindResource("Quiet"), HorizontalAlignment = HorizontalAlignment.Left,
            HorizontalContentAlignment = HorizontalAlignment.Stretch, Padding = new Thickness(10, 6, 10, 6),
            MinHeight = 35, Background = B("Side"), BorderBrush = B("Subtle")
        };
        AutomationProperties.SetAutomationId(toggle, "ActivityToggle");
        var strip = new DockPanel();
        var chevron = Label("\uE70D", "Soft");
        chevron.FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets");
        DockPanel.SetDock(chevron, Dock.Right);
        strip.Children.Add(chevron);
        strip.Children.Add(new System.Windows.Shapes.Path
        {
            Data = Geometry.Parse("M0,9 H4 L7,2 11,15 14,9 H18"), Stroke = B(accent),
            StrokeThickness = 1.5, StrokeLineJoin = PenLineJoin.Round, VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(0, 0, 9, 0)
        });
        var pieces = new WrapPanel();
        void Piece(string text, string tone, bool bold)
        {
            if (text.Length == 0) return;
            var item = Label(text, tone, bold);
            item.Margin = new Thickness(0, 1, 13, 1);
            pieces.Children.Add(item);
        }
        Piece(title, "Ink", true);
        Piece(alert, "Warn", true);
        Piece(auto, "Mint", false);
        Piece(metrics, "Soft", false);
        strip.Children.Add(pieces);
        toggle.Content = strip;
        view.Children.Add(toggle);

        var details = new StackPanel
        {
            Margin = new Thickness(9, 6, 4, 2), Visibility = Visibility.Collapsed,
            HorizontalAlignment = HorizontalAlignment.Left, MaxWidth = 520
        };
        view.SizeChanged += (_, e) =>
        {
            if (e.WidthChanged) details.Width = Math.Clamp(e.NewSize.Width - 13, 1, 520);
        };
        AutomationProperties.SetAutomationId(details, "ActivityDetails");
        view.Children.Add(details);
        void Expand(bool open)
        {
            // Most chats are only skimmed. Build the step rows on first use.
            if (open && details.Children.Count == 0) Populate();
            details.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
            chevron.Text = open ? "\uE70E" : "\uE70D";
            string action = open ? "Hide reply activity" : "Show reply activity";
            toggle.ToolTip = action;
            AutomationProperties.SetName(toggle, action + ". " + summary);
            AutomationProperties.SetHelpText(toggle, open ? "Expanded. Press Enter to collapse." : "Collapsed. Press Enter for details.");
        }
        toggle.Click += (_, _) => Expand(details.Visibility != Visibility.Visible);
        Expand(false);
        return view;

        void Populate()
        {
            if (activity.Omitted > 0)
            {
                var omitted = Label(activity.Omitted == 1 ? "1 earlier step omitted" :
                    $"{activity.Omitted:N0} earlier steps omitted", "Soft");
                omitted.Margin = new Thickness(10, 1, 0, 5);
                details.Children.Add(omitted);
            }
            var outcomes = new List<WrapPanel>();
            foreach (var step in activity.Steps)
            {
                var row = new Grid { Margin = new Thickness(1, 6, 0, 6) };
                row.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                row.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                row.ColumnDefinitions.Add(new ColumnDefinition());
                row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
                row.Children.Add(new System.Windows.Shapes.Ellipse
                {
                    Width = 6, Height = 6, Fill = B(step.Attention ? "Warn" : "Mint"),
                    Margin = new Thickness(0, 6, 11, 0), VerticalAlignment = VerticalAlignment.Top
                });
                var name = Label(step.Label, "Ink");
                name.Margin = new Thickness(0, 0, 10, 0);
                Grid.SetColumn(name, 1);
                row.Children.Add(name);
                var result = new WrapPanel();
                result.Children.Add(Label(step.Outcome, step.Attention ? "Warn" : "Soft", step.Attention));
                if (step.Auto)
                {
                    var allowed = Label(AutoWords.Allowed, "Mint");
                    allowed.Margin = new Thickness(10, 0, 0, 0);
                    result.Children.Add(allowed);
                }
                if (step.Change.Length > 0 && UsingService && current.ServiceId is { Length: > 0 } home)
                {
                    var undo = new Button
                    {
                        Style = (Style)FindResource("Quiet"), Content = "Undo", Foreground = B("Mint"), FontSize = 13, MinHeight = 0,
                        Padding = new Thickness(8, 0, 8, 1), Margin = new Thickness(8, -1, 0, 0), ToolTip = "Put the earlier version back"
                    };
                    AutomationProperties.SetName(undo, "Undo this folder change");
                    undo.Click += (_, _) => UndoChange(undo, step.Change, home);
                    result.Children.Add(undo);
                }
                if (step.Milliseconds > 0)
                {
                    var elapsed = Label(StepTime(step.Milliseconds), "Soft");
                    elapsed.MinWidth = 71;
                    elapsed.TextAlignment = TextAlignment.Right;
                    elapsed.Margin = new Thickness(10, 0, 0, 0);
                    result.Children.Add(elapsed);
                }
                Grid.SetColumn(result, 2);
                row.Children.Add(result);
                outcomes.Add(result);
                details.Children.Add(row);
            }
            string guidance = (problem?.Label, problem?.Outcome) switch
            {
                ("Program", "Approval timed out") => "This program didn’t run. An older version of the service stopped waiting. For a new request, choose Review above the message box or press Ctrl+Shift+Y.",
                (_, "Approval timed out") => "This request expired without an answer. Check the original device for a new request.",
                ("Program", "Timed out") => "The program started and was stopped after its time limit. Check for partial changes before trying again.",
                ("Program", "Declined") => "Permission was declined. This program didn’t run.",
                (_, "Incomplete" or "Stopped") => "Check for partial changes before asking Oracle to repeat the task.",
                _ when total == 0 => "The service supplied no usable tool record for this reply. A message alone can’t confirm that an action ran.",
                _ => ""
            };
            if (guidance.Length > 0)
            {
                var tip = Label(guidance, "Ink");
                AutomationProperties.SetAutomationId(tip, "ActivityGuide");
                details.Children.Add(new Border
                {
                    Child = tip, Padding = new Thickness(12, 9, 12, 9), Margin = new Thickness(0, 6, 0, 2),
                    Background = B("Panel"), BorderBrush = B(accent), BorderThickness = new Thickness(2, 0, 0, 0),
                    CornerRadius = new CornerRadius(3, 10, 10, 3)
                });
            }
            if (metrics.Length > 0)
            {
                string exact = hasRate ? "Generation speed   " + rate : "";
                string count = tokens == "" ? "" : "Reply length   " + tokens;
                var stats = Label(string.Join("\n", new[] { count, exact }.Where(t => t.Length > 0)), "Soft");
                stats.Margin = new Thickness(0, 5, 0, 1);
                stats.ToolTip = hasRate ? "Reported by the service. A reply may also include time waiting for tools or approval."
                    : "The service counts pieces of text called tokens.";
                details.Children.Add(stats);
            }
            if (outcomes.Count == 0) return;
            details.SizeChanged += (_, args) =>
            {
                if (!args.WidthChanged) return;
                bool stack = args.NewSize.Width < 430;
                foreach (var outcome in outcomes)
                {
                    Grid.SetRow(outcome, stack ? 1 : 0);
                    Grid.SetColumn(outcome, stack ? 1 : 2);
                }
            };
        }
    }
}
