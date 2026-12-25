using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using OracleWindows;

// Inert text fixtures. No dialog is shown and no tool request leaves this process.
internal static class ToolReviewChecks
{
    const string Scope = "Always allow for this reply…";
    static void Check(bool ok, string item)
    {
        if (!ok) throw new InvalidOperationException("Tool review failed: " + item);
    }

    static IEnumerable<T> Children<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T match) yield return match;
            foreach (var nested in Children<T>(child)) yield return nested;
        }
    }

    static Button? Find(FrameworkElement root, string text) =>
        Children<Button>(root).SingleOrDefault(b => b.Content as string == text);
    static bool Shows(FrameworkElement root, string text) =>
        Children<TextBlock>(root).Any(line => line.Text.Contains(text, StringComparison.OrdinalIgnoreCase));
    static void Click(Button button) => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, button));

    static FrameworkElement Draw(ToolReviewSheet sheet, string name, int width, int height, string? output)
    {
        var view = (FrameworkElement)sheet.Content;
        view.Measure(new Size(width, height));
        view.Arrange(new Rect(0, 0, width, height));
        view.UpdateLayout();
        Check(!sheet.IsVisible && !sheet.IsLoaded && sheet.Decision == null && !sheet.AllowReply, "undecided offscreen view");
        var close = Find(view, "Close without deciding");
        Check(close is { IsCancel: true } && FocusManager.GetFocusedElement(sheet) == close &&
            Find(view, "Deny") is { IsEnabled: true } && Children<Button>(view).All(b => !b.IsDefault),
            "initial focus, Escape and Enter never default to approving");
        foreach (var label in new[] { "Deny", "Close without deciding", "Allow once", "Allow for this reply", Scope, "Back to Allow once" })
        {
            if (Find(view, label) is not { } button) continue;
            var origin = button.TranslatePoint(new Point(), view);
            Check(origin.X >= 0 && origin.Y >= 0 && origin.X + button.ActualWidth <= width + 1 &&
                origin.Y + button.ActualHeight <= height + 1 && button.ActualHeight >= 32,
                $"all decisions fit at {width}");
        }
        Layout.Save(view, width, height, name, output);
        return view;
    }

    internal static void Run(MainWindow owner, string? output)
    {
        Check(Application.Current is App { LayoutOnly: true }, "offscreen owner");
        var code = new ToolApproval("aabbccdd00112233", "sample", "step", "request", "code", "run_python",
            "Run the program to summarize these measurements?", "Find the average of the example readings.",
            "readings = [14, 19, 22, 17]\naverage = sum(readings) / len(readings)\nprint(average)\n", true);
        var once = new ToolReviewSheet(owner, code);
        var view = Draw(once, "tool-review", 816, 675, output);
        var plain = Children<TextBox>(view).Single();
        Check(plain.IsReadOnly && !plain.AllowDrop && plain.Text == code.Preview && plain.TextWrapping == TextWrapping.NoWrap &&
            AutomationProperties.GetName(plain).Contains("read-only") && !Children<RichTextBox>(view).Any() &&
            Shows(view, code.Question) && Shows(view, code.Detail) && Shows(view, "Python") &&
            Shows(view, "hosting the Oracle service") && Shows(view, "network"),
            "exact inert program and host warning");
        Check(Find(view, "Allow once") != null && Find(view, Scope) == null && once.TryDecide(true) &&
            once.Decision == true && !once.AllowReply && !once.TryDecide(false), "approve one program at most once");

        // A part that looks like a key is covered and counted. The rest is read and can be allowed.
        var key = new ToolReviewSheet(owner, code with { Preview = "headers = {'Authorization': 'Bearer [covered]'}\nprint(headers)",
            Note = "One part looks like a key or password, so it says [covered] here (8 characters). Oracle uses the original." });
        var keyView = Draw(key, "tool-covered", 816, 675, output);
        Check(Shows(keyView, "looks like a key") && Children<TextBox>(keyView).Single().Text.Contains("[covered]") && Find(keyView, "Uncover") == null &&
            Find(keyView, "Allow once") is { IsEnabled: true } && key.TryDecide(true), "a covered key is no dead end");
        string whole = "password = \"one two; three 4\"\nprint(1)";
        var command = new ToolReviewSheet(owner, code with { Preview = "password = \"[covered]\"\nprint(1)", Uncovered = whole, Note = "Uncover it before you allow this." });
        var commandView = Draw(command, "tool-uncover", 475, 620, output);
        Check(Find(commandView, "Allow once") is { IsEnabled: false } && !command.TryDecide(true) && command.Decision == null &&
            !Children<TextBox>(commandView).Single().Text.Contains("three") && Shows(commandView, "Choose Uncover"), "covered text is never allowed unseen");
        Click(Find(commandView, "Uncover")!);
        Draw(command, "tool-uncovered", 475, 620, output);
        Check(Children<TextBox>(commandView).Single().Text == whole && Find(commandView, "Allow once") is { IsEnabled: true } &&
            command.TryDecide(true) && command.Decision == true, "allowed after it was looked at");

        var folder = code with
        {
            Kind = "folder", Tool = "edit_file", Question = "Change Notes/winter-notes.md?",
            Detail = "Notes/winter-notes.md",
            Preview = "--- Notes/winter-notes.md (before)\n+++ Notes/winter-notes.md (after)\n@@ -1 +1 @@\n-# Notes\n+# Winter field guide",
            CanAllowReply = true
        };
        var scoped = new ToolReviewSheet(owner, folder);
        var initial = Draw(scoped, "tool-folder", 816, 675, output);
        Check(Shows(initial, "Removed") && Shows(initial, "Added") && Shows(initial, "Edit text") &&
            Children<TextBox>(initial).Single().Text == folder.Preview, "readable edit and exact difference");
        var broader = Find(initial, Scope)!;
        Check(broader.IsEnabled && Find(initial, "Allow for this reply") == null,
            "longer access requires an explicit second step");
        Click(broader);
        var expanded = Draw(scoped, "tool-reply", 816, 675, output);
        Check(Find(expanded, "Allow for this reply") != null && Find(expanded, "Allow once") == null &&
            Shows(expanded, "all eligible folders") && Shows(expanded, "including deletions") && Shows(expanded, "one hour") && Shows(expanded, "Stop ends the reply"),
            "specific scope, time limit and Stop behavior before confirmation");
        Draw(scoped, "tool-reply-compact", 475, 475, output);
        Check(scoped.TryDecide(true) && scoped.Decision == true && scoped.AllowReply, "confirmed reply-only permission");

        var reduced = new ToolReviewSheet(owner, folder);
        var reducedView = Draw(reduced, "tool-reduce", 475, 540, null);
        Click(Find(reducedView, Scope)!);
        Click(Find(reducedView, "Back to Allow once")!);
        Check(reduced.TryDecide(true) && !reduced.AllowReply, "switching back cannot grant broader access");

        var longSource = "# https://example.invalid/   <b>literal text</b>\n" +
            string.Join("\n", Enumerable.Repeat("# " + new string('x', 290), 130)) + "\n# End of sample";
        var stale = new ToolReviewSheet(owner, code with { Preview = longSource, CanAllowReply = true });
        var narrow = Draw(stale, "tool-long", 475, 500, output);
        var preview = Children<TextBox>(narrow).Single();
        var scroll = Children<ScrollViewer>(preview).Single(v => v.Name == "PART_ContentHost");
        Check(preview.Text == longSource && scroll.ScrollableWidth > 0 && scroll.ScrollableHeight > 0 &&
            Children<ScrollBar>(preview).Any(b => b.Orientation == Orientation.Horizontal && b.ActualWidth > 100) &&
            Children<ScrollBar>(preview).Any(b => b.Orientation == Orientation.Vertical && b.ActualHeight > 60),
            "both axes of the full source are scrollable");
        Check(Find(narrow, Scope) == null, "a program cannot grant reply-wide permission");
        Check(Shows(narrow, "132 lines") && !Shows(narrow, "Read only"), "count physical source lines");
        preview.Select(12, 9);
        Click(Find(narrow, "Wrap lines")!);
        Draw(stale, "tool-wrapped", 475, 620, output);
        Check(preview.IsReadOnly && preview.Text == longSource && preview.TextWrapping == TextWrapping.Wrap &&
            preview.SelectionStart == 12 && preview.SelectionLength == 9 && scroll.ScrollableWidth == 0 &&
            scroll.ScrollableHeight > 0 && stale.Decision == null && Shows(narrow, "132 lines"),
            "wrap changes only the display and keeps selection, count and consent");
        Click(Find(narrow, "No wrap")!);
        Draw(stale, "tool-unwrapped", 475, 500, null);
        Check(preview.TextWrapping == TextWrapping.NoWrap && scroll.ScrollableWidth > 0 &&
            preview.Text == longSource && stale.Decision == null, "restore original breaks without a decision");
        stale.Invalidate();
        stale.Invalidate();
        Check(!stale.TryDecide(true) && !stale.TryDecide(false) && !stale.AllowReply && stale.Decision == null &&
            Find(narrow, "Allow once") is { IsEnabled: false }, "a stale decision cannot be submitted");

        var blocked = new ToolReviewSheet(owner, folder with { CanAllow = false, Preview = "password:" });
        var disabled = Draw(blocked, "tool-disabled", 475, 470, output);
        Check(Find(disabled, "Allow once") == null && Find(disabled, Scope) == null &&
            Shows(disabled, "Oracle’s page") && !Shows(disabled, "password:") && !blocked.TryDecide(true) &&
            blocked.TryDecide(false) && blocked.Decision == false && !blocked.AllowReply,
            "sensitive requests may be denied without exposing source");
        var missing = new ToolReviewSheet(owner, folder with { Preview = "", CanAllow = false });
        var unknown = Draw(missing, "tool-no-preview", 475, 475, null);
        Check(!Children<TextBox>(unknown).Any() && !missing.TryDecide(true),
            "a missing preview cannot be manufactured from a description");
        foreach (string tool in new[] { "move_file", "delete_file" })
        {
            var pathOnly = new ToolReviewSheet(owner, folder with
            {
                Tool = tool, Question = tool == "move_file" ? "Move note.md to draft.md?" : "Delete note.md (8 B)?",
                Detail = tool == "move_file" ? "note.md → draft.md" : "note.md", Preview = "", CanAllowReply = false
            });
            var paths = Draw(pathOnly, "tool-path", 475, 470, null);
            Check(Find(paths, "Allow once") != null && Find(paths, Scope) == null && !Children<TextBox>(paths).Any() &&
                pathOnly.TryDecide(true) && !pathOnly.AllowReply, "verified path-only change without a diff");
        }
        Console.WriteLine("Tool review passed exact source, scrolling, keyboard, consent scope, denial and stale checks.");
    }
}
