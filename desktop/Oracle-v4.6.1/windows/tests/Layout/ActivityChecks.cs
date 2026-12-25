using System.Text.Json;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using OracleWindows;

static class ActivityChecks
{
    static void Check(bool ok, string what)
    {
        if (!ok) throw new InvalidOperationException("Reply activity failed at " + what);
    }

    static IEnumerable<T> Children<T>(DependencyObject parent) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(parent); i++)
        {
            var item = VisualTreeHelper.GetChild(parent, i);
            if (item is T found) yield return found;
            foreach (var next in Children<T>(item)) yield return next;
        }
    }

    static ButtonBase Toggle(FrameworkElement root) => Children<ButtonBase>(root)
        .Single(control => AutomationProperties.GetAutomationId(control) == "ActivityToggle");

    static void Arrange(FrameworkElement view, int width, int height)
    {
        view.Measure(new Size(width, height));
        view.Arrange(new Rect(0, 0, width, height));
        view.UpdateLayout();
    }

    internal static void Final(MainWindow window, string? output)
    {
        var surface = (FrameworkElement)window.Content;
        Arrange(surface, 1280, 720);
        var button = Toggle(window.Messages);
        Check(button.Focusable && button.IsEnabled && !window.IsLoaded && !window.IsVisible, "focus and offscreen");
        button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
        Arrange(surface, 1280, 720);
        Check(Children<TextBlock>(window.Messages).All(b =>
            !b.Text.Contains("private fixture") && !b.Text.Contains("print(2+2)")), "no command or output in activity");
        Layout.Save(surface, 1280, 720, "activity-completed", output);
    }

    internal static void Run(MainWindow window, string? output)
    {
        Check(MainWindow.StepTime(0) == "" && MainWindow.StepTime(320) == "320 ms" &&
            MainWindow.StepTime(4000) == "4 s" && MainWindow.StepTime(600000) == "10 min" &&
            MainWindow.StepTime(613000) == "10 min 13 s", "readable elapsed time");
        var sample = JsonSerializer.SerializeToElement(new
        {
            role = "assistant",
            steps = new object[]
            {
                new { kind = "search", status = "done", ms = 562, detail = "private fixture" },
                new { kind = "page", status = "done", ms = 1720 },
                new { kind = "code", status = "refused", ms = 600000,
                    error = "No answer within 10 minutes, so the program wasn't run." }
            },
            stats = new { completionTokens = 164, tokensPerSecond = 83.6 }
        });
        var data = ReplyActivity.Parse(sample) ?? throw new Exception("No activity");
        Check(data.Steps.Length == 3 && data.Steps[^1].Attention, "timeout retained");
        var turn = new Turn("assistant", "Example") { Activity = data };
        Check(!JsonSerializer.Serialize(turn).Contains("Activity"), "service-only data not persisted");
        foreach (int width in new[] { 330, 755 })
        {
            var element = window.ActivityView(data);
            var panel = new StackPanel { Background = window.Background, Children = { element } };
            int height = 420;
            Arrange(panel, width, height);
            var button = Toggle(panel);
            double closed = element.ActualHeight;
            Check(button.Focusable && button.IsEnabled && closed > 15 && closed < 180, "compact");
            Check(AutomationProperties.GetName(button).Length > 0, "accessible summary");
            Layout.Save(panel, width, (int)Math.Ceiling(closed + 22), "activity-closed", output);
            button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
            Arrange(panel, width, height);
            Check(Children<TextBlock>(panel).Any(t => t.Text.Contains("didn’t run") &&
                t.Text.Contains("Ctrl+Shift+Y")), "guide after an approval timeout");
            Check(element.ActualHeight > closed && element.ActualHeight <= height, "expanded");
            foreach (var text in Children<TextBlock>(panel).Where(t => t.ActualWidth > 0))
            {
                var p = text.TranslatePoint(new Point(), panel);
                Check(p.X >= -1 && p.X + text.ActualWidth <= width + 1 && !text.Text.Contains("private fixture"),
                    "labels fit and omit raw input");
            }
            Layout.Save(panel, width, (int)Math.Ceiling(element.ActualHeight + 22), "activity-open", output);
            button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
            Arrange(panel, width, height);
            Check(Math.Abs(element.ActualHeight - closed) < 1, "collapse restores original height");
        }
        foreach (var (state, missing, expected) in new[]
        {
            ("Timed out", false, "started"), ("Declined", false, "didn’t run"),
            ("Stopped", false, "partial changes"), ("", true, "no usable tool record"),
            ("", false, "no usable tool record")
        })
        {
            var stateData = new ReplyActivity(state == "" ? [] : [new ActivityStep("Program", state, true, 0)],
                0, missing ? 0 : 124, 0);
            var panel = new StackPanel { Background = window.Background, Children = { window.ActivityView(stateData, missing) } };
            Arrange(panel, 330, 370);
            var toggle = Toggle(panel);
            if (state == "") Check(AutomationProperties.GetName(toggle).Contains("No recorded steps"), "no inferred calls");
            toggle.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
            Arrange(panel, 330, 370);
            var guide = Children<TextBlock>(panel).Single(t => AutomationProperties.GetAutomationId(t) == "ActivityGuide");
            Check(guide.Text.Contains(expected) && !guide.Text.Contains("Ctrl+Shift+Y"), "specific guidance for " + state);
            if (missing || state == "Timed out")
                Layout.Save(panel, 330, (int)Math.Ceiling(panel.DesiredSize.Height + 15),
                    missing ? "activity-unconfirmed" : "activity-time-limit", output);
        }
        // The service's own lines stand under the reply, and so does the reason when it ended early.
        const string reason = "Oracle can't reach llama.cpp. It may still be starting.", correction = "No program was run for this reply, although it says so.";
        // Read again with every update of the chat: the same words are the same message, or a selection in it is lost.
        Turn Noted(string note) => new("assistant", "The command timed out.", "Example") { Notes = [note] };
        Check(MainWindow.SameMessage(Noted(correction), Noted(new string(correction.ToCharArray()))), "an unchanged reply with a note stays as it is");
        Check(!MainWindow.SameMessage(Noted(correction), Noted("Something else.")), "a new note is shown");
        foreach (var said in new[]
        {
            new Turn("assistant", "This reply ended before it had an answer.", "Example", true) { Ended = reason },
            new Turn("assistant", "The command timed out.", "Example") { Notes = [correction] }
        })
        {
            var panel = new StackPanel { Background = window.Background };
            foreach (var line in window.ReplyNotes(said)) panel.Children.Add(line);
            Arrange(panel, 460, 120);
            var text = Children<TextBlock>(panel).Single();
            Check(text.Text == (said.Ended == "" ? correction : reason) && text.ActualWidth <= 460 && text.ActualHeight > 10 &&
                AutomationProperties.GetAutomationId(text) == "ReplyNote", "notes under a reply");
        }
        Console.WriteLine("Reply activity passed narrow, wide, keyboard, outcome and privacy checks.");
    }
}
