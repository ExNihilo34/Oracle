using System.Text.Json;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Documents;
using System.Windows.Media;
using OracleWindows;

// Several models on one reply: the choice for a chat, and the row that opens to each seat's work.
internal static class CouncilChecks
{
    static void Check(bool ok, string what) { if (!ok) throw new InvalidOperationException("Council failed: " + what); }
    static IEnumerable<T> Children<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var nested in Children<T>(child)) yield return nested;
        }
    }
    static void Arrange(FrameworkElement view, int width, int height)
    {
        view.Measure(new Size(width, height));
        view.Arrange(new Rect(0, 0, width, height));
        view.UpdateLayout();
    }
    static ButtonBase Toggle(DependencyObject root) => Children<ButtonBase>(root).Single(b => AutomationProperties.GetAutomationId(b) == "CouncilToggle");
    static void Press(ButtonBase button) => button.RaiseEvent(new RoutedEventArgs(ButtonBase.ClickEvent));
    static bool Shown(DependencyObject root, string text) =>
        Children<TextBlock>(root).Any(t => Seen(t) && t.Text.Contains(text)) ||
        Children<RichTextBox>(root).Any(t => Seen(t) && new TextRange(t.Document.ContentStart, t.Document.ContentEnd).Text.Contains(text));
    // Nothing here is on a screen, so visibility is read from the tree.
    static bool Seen(DependencyObject? node)
    {
        for (; node != null; node = VisualTreeHelper.GetParent(node)) if (node is UIElement { Visibility: not Visibility.Visible }) return false;
        return true;
    }

    static CouncilWork Work(string id, bool live, string second)
    {
        object[] turns =
        [
            new { id = "c1", kind = "proposal", status = "done", seat = 0, text = "Water them **early**, before the sun is high.", tokens = 214, ms = 4100 },
            new { id = "c2", kind = "vote", status = "done", seat = 1, vote = "approve", ms = 6100, text = "REASONS: Less water evaporates.\nCONDITIONS: None\nSTAKES: ROUTINE\nVOTE: APPROVE" },
            live ? new { id = "c3", kind = "vote", status = "running", seat = 2, text = second, thinking = second == "" }
                 : new { id = "c3", kind = "vote", status = "done", seat = 2, vote = "deny", ms = 5200, text = second }
        ];
        object magi = live ? new { } : new { result = "approved", approvals = 1, denials = 1, of = 2, stakes = "routine", required = 1 };
        using var doc = JsonDocument.Parse(JsonSerializer.Serialize(new
        {
            id, role = "assistant", pending = live,
            council = new
            {
                style = "magi", phase = live ? "seats" : "done", ms = live ? 0 : 16400, turns, magi,
                chair = new { modelName = "Example 12B" }, final = new { modelName = "Example 12B" },
                seats = new object[] { new { n = 1, name = "Melchior", modelName = "Example 12B" }, new { n = 2, name = "Balthasar", modelName = "Second example with a much longer name 27B Q4_K_M" } }
            }
        }));
        return CouncilWork.Parse(doc.RootElement) ?? throw new Exception("No council");
    }

    static void Choice(MainWindow owner, string? output)
    {
        var seats = new Dictionary<string, string> { ["merge"] = "Analyst, Creative, Skeptic", ["magi"] = "Melchior, Balthasar, Casper" };
        foreach (bool on in new[] { true, false })
        {
            var sheet = new CouncilSheet(owner, new CouncilSetup(on, "merge", seats), "merge");
            var root = (FrameworkElement)sheet.Content;
            Arrange(root, 640, 900);
            Check(!sheet.IsVisible && !sheet.IsLoaded, "the sheet stays offscreen");
            var options = Children<RadioButton>(root).ToArray();
            Check(options.Length == CouncilStyles.All.Count() && options.Single(o => o.IsChecked == true).Tag as string == "merge", "every style, and the current one chosen");
            Check(options.All(o => o.IsEnabled && AutomationProperties.GetName(o).Length > 10), "each has a full name for a screen reader");
            Check(Shown(root, "Seats: Melchior, Balthasar, Casper"), "who sits in it");
            Check(Shown(root, CouncilStyles.Off) == !on, "a council that is switched off says so");
            Check(sheet.Chosen == "merge", "nothing changes by itself");
            options.Single(o => o.Tag as string == "magi").IsChecked = true;
            Check(sheet.Chosen == "magi" && options.Count(o => o.IsChecked == true) == 1, "one choice");
            Layout.Save(root, 640, 900, on ? "council-choice" : "council-choice-off", output);
        }
    }

    static CouncilSetup Seated()
    {
        CouncilSeat Seat(string role, string name = "", string model = "", string words = "") => new("seat-" + role, name.Length > 0 ? name : CouncilSeats.Role(role).Label, role, model, words);
        CouncilLineup Of(string style, params CouncilSeat[] seats) => new(style, seats, "", CouncilSeats.Options(style).ToDictionary(o => o.Key, o => o.Usual));
        var lineups = new[]
        {
            Of("merge", Seat("analyst"), Seat("creative", model: "m2"), Seat("custom", "Family doctor", "gone", "Answer as a careful family doctor.")),
            Of("triumvirate", Seat("builder", model: "m1"), Seat("reviewer", model: "m2"), Seat("optimizer", model: "m2")),
            Of("magi", Seat("scientist", "Melchior"), Seat("protector", "Balthasar"), Seat("intuitive", "Casper"))
        };
        return new CouncilSetup(true, "off", lineups.ToDictionary(l => l.Style, l => string.Join(", ", l.Seats.Select(s => s.Name)))) { Lineups = lineups.ToDictionary(l => l.Style) };
    }

    static void Seats(MainWindow owner, string? output)
    {
        var setup = Seated();
        CouncilModel[] models = [new("m1", "Example 12B", true), new("m2", "Second example with a much longer name 27B Q4_K_M", true), new("m3", "Broken", false)];
        CouncilSeatsSheet Open(string style) => new(owner, setup, style, models, (_, _, _) => throw new InvalidOperationException("Nothing is saved here"));
        foreach (string style in setup.Lineups.Keys)
            foreach (int width in new[] { 475, 660 })
            {
                var sheet = Open(style);
                var root = (FrameworkElement)sheet.Content;
                Arrange(root, width, 1900);
                Check(!sheet.IsVisible && !sheet.IsLoaded, "the seats stay offscreen");
                Check(sheet.Lineup == setup.Lineups[style] && sheet.Pace == setup.Pace && !sheet.Unsaved, "shown exactly as stored: " + style);
                var shown = Children<FrameworkElement>(root).Where(e => e is TextBlock or TextBox or ComboBox or Button or CheckBox && Seen(e) && e.ActualWidth > 0).ToArray();
                foreach (var part in shown)
                {
                    var p = part.TranslatePoint(new Point(), root);
                    Check(p.X >= -1 && p.X + part.ActualWidth <= width + 1, $"{style} fits in {width}: {part}");
                }
                foreach (var control in shown.OfType<Control>().Where(c => c.Focusable))
                    Check(AutomationProperties.GetName(control).Length > 0 || (control as ContentControl)?.Content is string { Length: > 2 }, $"{style}: a name for a screen reader: {control}");
                Check(shown.OfType<TextBox>().Count() == (style == "merge" ? 4 : 3), "own words only where there are some");
                Check(shown.OfType<ComboBox>().Count() == (style == "merge" ? 9 : style == "magi" ? 6 : 7), $"{style}: roles, models, chair and rounds: {shown.OfType<ComboBox>().Count()}");
                Layout.Save(root, width, 1900, "council-seats-" + style, output);
            }
        Check(Shown(Rendered(Open("merge")), "The seat sits out until you choose another one."), "a missing model says what happens");
        Check(Shown(Rendered(Open("triumvirate")), "Reviewer and Optimizer use the same model."), "two roles on one model");

        // Another seat, another role, and a seat less.
        var edited = Open("merge");
        var view = Rendered(edited);
        Button Command(string text) => Children<Button>(view).Single(b => b.Content as string == text && Seen(b) || AutomationProperties.GetName(b) == text && Seen(b));
        Press(Command("Add a seat"));
        Arrange(view, 660, 2400);
        Check(edited.Unsaved && edited.Lineup.Seats is { Length: 4 } four && four[3] is { Role: "skeptic", Name: "Skeptic", Model: "" }, "one more seat");
        var role = Children<ComboBox>(view).Single(c => AutomationProperties.GetName(c) == "Role of Skeptic");
        role.SelectedItem = role.Items.Cast<CouncilChoice>().Single(c => c.Value == "teacher");
        Check(edited.Lineup.Seats[3] is { Role: "teacher", Name: "Teacher" }, "a seat is called after its new role");
        role.SelectedItem = role.Items.Cast<CouncilChoice>().Single(c => c.Value == "custom");
        Arrange(view, 660, 2400);
        Check(Shown(view, CouncilSeats.NeedsWords) && CouncilSeats.Problem(edited.Lineup).Length > 0, "a role of its own needs words");
        Children<TextBox>(view).Single(t => AutomationProperties.GetName(t) == "Own words for Custom").Text = "Be brief.";
        Check(!Shown(view, CouncilSeats.NeedsWords) && CouncilSeats.Problem(edited.Lineup) == "", "and has them");
        foreach (string name in new[] { "Remove Custom", "Remove Family doctor", "Remove Creative" }) { Press(Command(name)); Arrange(view, 660, 2400); }
        Check(edited.Lineup.Seats is [{ Role: "analyst" }] && !Children<Button>(view).Any(b => Seen(b) && AutomationProperties.GetName(b).StartsWith("Remove")), "the last seat stays");
        for (int i = 1; i < CouncilSeats.Most; i++) Press(Command("Add a seat"));
        Check(edited.Lineup.Seats.Length == 8 && !Command("Add a seat").IsEnabled && edited.Lineup.Seats.Select(s => s.Name).Distinct().Count() == 8, "eight at most, each with its own name");

        // From the choice of a council: open its seats and see the change there.
        string asked = "";
        var choice = new CouncilSheet(owner, setup, "off", (_, known, style) =>
        {
            asked = style;
            return known with { Seats = new Dictionary<string, string>(known.Seats) { [style] = "Somebody new" } };
        });
        view = (FrameworkElement)choice.Content;
        Arrange(view, 640, 900);
        Check(!Command("Seats and models…").IsEnabled && Command("Seats and models…").ToolTip as string == "Choose a council first", "one model has no seats");
        Children<RadioButton>(view).Single(o => o.Tag as string == "debate").IsChecked = true;
        Check(!Command("Seats and models…").IsEnabled && Command("Seats and models…").ToolTip as string == CouncilSeats.Newer, "a council this app can't store whole says why");
        Children<RadioButton>(view).Single(o => o.Tag as string == "magi").IsChecked = true;
        Press(Command("Seats and models…"));
        Arrange(view, 640, 900);
        Check(asked == "magi" && Shown(view, "Seats: Somebody new") && choice.Chosen == "magi" && Children<RadioButton>(view).Single(o => o.IsChecked == true).Tag as string == "magi", "the choice stays");
        Layout.Save(view, 640, 900, "council-choice-seats", output);

        // Another machine's chats: that machine answers with its own seats, so these aren't shown or offered.
        view = (FrameworkElement)new CouncilSheet(owner, setup, "merge", (_, known, _) => known, "Studio Mac").Content;
        Arrange(view, 640, 900);
        Check(Shown(view, CouncilSeats.Elsewhere("Studio Mac")) && !Children<Button>(view).Any(b => b.Content as string == "Seats and models…") &&
            !Children<TextBlock>(view).Any(t => t.Text.StartsWith("Seats:")), "the seats of the machine that answers are chosen there");
    }
    static FrameworkElement Rendered(Window sheet)
    {
        var root = (FrameworkElement)sheet.Content;
        Arrange(root, 660, 2400);
        return root;
    }

    internal static void Run(MainWindow owner, string? output)
    {
        Choice(owner, output);
        Seats(owner, output);
        foreach (int width in new[] { 330, 755 })
        {
            string id = "reply" + width;
            var view = new MainWindow.CouncilView(owner, Work(id, true, ""));
            var panel = new StackPanel { Background = owner.Background, Children = { view } };
            Arrange(panel, width, 900);
            double closed = view.ActualHeight;
            var toggle = Toggle(panel);
            Check(!view.Open && closed is > 15 and < 90 && toggle.Focusable && AutomationProperties.GetName(toggle).Contains("Show the council"), "one row at first");
            Layout.Save(panel, width, (int)Math.Ceiling(closed + 14), "council-closed", output);
            Press(toggle);
            Arrange(panel, width, 900);
            Check(view.Open && view.ActualHeight > closed + 60 && Shown(panel, "Balthasar") && !Shown(panel, "before the sun"), "the seats, their text closed");
            var rows = Children<Button>(view).Where(b => b != toggle).ToArray();
            Check(rows.Length == 3 && rows[0].IsEnabled && !rows[2].IsEnabled, "a seat that wrote nothing can't be opened");
            Press(rows[0]);
            Arrange(panel, width, 900);
            Check(Shown(panel, "before the sun is high") && !Shown(panel, "**early**"), "a seat's text is formatted");

            // The next state of the same reply: what was opened stays open, in the same controls.
            view.Show(Work(id, true, "REASONS: Leaves can scorch."));
            Arrange(panel, width, 900);
            var after = Children<Button>(view).Where(b => b != toggle && rows.Contains(b)).ToArray();
            Check(after.SequenceEqual(rows) && rows[2].IsEnabled && Shown(panel, "before the sun is high"), "rows stay in place while a seat writes");
            var done = Work(id, false, "REASONS: Leaves can scorch.\nCONDITIONS: None\nSTAKES: ROUTINE\nVOTE: DENY");
            view.Show(done);
            Arrange(panel, width, 900);
            Check(Shown(panel, done.Outcome) && done.Outcome.Length > 0 && Shown(panel, "Final answer by Example 12B"), "the outcome and who wrote the answer");
            foreach (var text in Children<TextBlock>(panel).Where(t => Seen(t) && t.ActualWidth > 0))
            {
                var p = text.TranslatePoint(new Point(), panel);
                Check(p.X >= -1 && p.X + text.ActualWidth <= width + 1, "fits in " + width + ": " + text.Text);
            }
            Layout.Save(panel, width, (int)Math.Ceiling(view.ActualHeight + 14), "council-open", output);

            // The finished reply is drawn anew by the conversation: still open.
            var again = new MainWindow.CouncilView(owner, done);
            Check(again.Open, "open again after the reply is drawn anew");
            var fresh = new StackPanel { Children = { again } };
            Arrange(fresh, width, 900);
            Check(Shown(fresh, "before the sun is high"), "and so is the seat's text");
            Press(Toggle(fresh));
            Arrange(fresh, width, 900);
            Check(!again.Open && Math.Abs(again.ActualHeight - closed) < 30, "closed again");
        }
        var live = new MainWindow.LiveReply(owner);
        live.Together(null);
        int before = live.Children.Count;
        live.Together(Work("reply", true, ""));
        live.Together(Work("reply", true, "REASONS: Leaves can scorch."));
        Check(live.Children.Count == before + 1 && live.Children[0] is MainWindow.CouncilView { Work.Turns: [_, _, { Text.Length: > 0 }] }, "one council above a reply being written");
        Console.WriteLine("Council passed its choice, seats, width, focus and reopening checks.");
    }
}
