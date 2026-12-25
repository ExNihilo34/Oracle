using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using OracleWindows;

// The window for what Oracle remembers, has learned, will remind of and how it behaves.
internal static class KnowledgeChecks
{
    static void Check(bool ok, string what) { if (!ok) throw new InvalidOperationException("Knowledge failed: " + what); }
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

    internal static void Run(MainWindow owner, string? output)
    {
        string[] parts = [KnowledgeSheet.Memory, KnowledgeSheet.Learning, KnowledgeSheet.Reminders, KnowledgeSheet.Personality];
        var now = DateTimeOffset.Now;
        const string longFact = "The person lives in a house with a small south-facing garden, grows tomatoes and beans, and prefers to water before eight in the morning.";
        var memory = new OracleMemory(true, true, [new("about-you", "About you", 4), new("garden", "The garden and everything that grows in it", 1)],
            [new("Remembered", "The garden", longFact, "When to water tomatoes"), new("Tidied", "About you", "", "")]);
        var lessons = new OracleLessons("ask",
            [new("a1", "Name the plant first, then say what to do with it.", "proposed", false), new("a2", "Use degrees Celsius and metric units in every answer, also in tables, unless the question itself uses other units.", "on", false), new("a3", "Keep answers short.", "off", true)],
            [new("b1", "Learned", "Use degrees Celsius.", "You corrected a reply that used Fahrenheit.", true), new("b2", "You added", "Keep answers short.", "", false)], false, 15, "Looked at 4 rated replies and learned 1 lesson.");
        OracleReminder[] reminders = [new("c1", "Call the dentist and ask about the bill from November", now.AddHours(20), "Dentist", false, false), new("c2", "Tea", now.AddDays(-2), "Kitchen", true, true)];
        var personality = new OraclePersonality("You are Oracle.\n- Speak plainly.\n- Say when you are not sure.", "You are Oracle.\n- Speak plainly.", true);

        foreach (int width in new[] { 475, 680 })
            foreach (var (part, show, expect, buttons) in new (string, Action<KnowledgeSheet>, string[], string[])[]
            {
                (parts[0], s => s.Present(memory), ["About you", "4 facts", "Learned lately"], ["Add a note…"]),
                (parts[1], s => s.Present(lessons), ["Suggested", "Paused", "Lessons   ·   follows 1 of at most 15", "What changed"], ["Keep", "Pause", "Resume", "Undo", "Add a lesson…"]),
                (parts[2], s => s.Present(reminders), ["Waiting", "Tea", "Shown in the last week"], []),
                (parts[3], s => s.Present(personality), [Knowledge.PersonalityHelp], ["Use Oracle’s own words"])
            })
            {
                var sheet = new KnowledgeSheet(owner, null, parts, "", part);
                show(sheet);
                var view = Arrange(sheet, width, 1500);
                Check(!sheet.IsVisible && !sheet.IsLoaded, "the window stays offscreen");
                var texts = Children<TextBlock>(view).Where(t => t.IsVisible || t.Visibility == Visibility.Visible).ToArray();
                foreach (string text in expect) Check(texts.Any(t => t.Text == text), $"{part} shows “{text}”");
                foreach (string text in buttons) Check(Children<Button>(view).Any(b => b.Content as string == text), $"{part} offers “{text}”");
                var tabs = Children<Button>(view).Where(b => b.Tag is string).ToArray();
                Check(KnowledgeSheet.Buttons(view).Count(b => b.Content as string != "Close") >= buttons.Length + parts.Length, "the keyboard finds its button again");
                Check(tabs.Select(t => (string)t.Tag).SequenceEqual(parts) && tabs.Single(t => AutomationProperties.GetItemStatus(t) == "Shown").Tag as string == part, "which page is shown");
                foreach (var button in Children<Button>(view)) Check((AutomationProperties.GetName(button) is { Length: > 0 } name ? name : button.Content as string ?? "") is { Length: > 1 }, part + ": every button has a name");
                foreach (var element in Children<FrameworkElement>(view).Where(e => e is TextBlock or Button or ComboBox && e.ActualWidth > 0))
                {
                    var p = element.TranslatePoint(new Point(), view);
                    Check(p.X >= -1 && p.X + element.ActualWidth <= width + 1, $"{part} fits in {width}: {(element as TextBlock)?.Text}");
                }
                Check(Children<Button>(view).Any(b => b.Content as string == "Save" && b.Visibility == Visibility.Visible) == (part == parts[3]), "only the personality has something to save");
                Layout.Save(view, width, part == parts[2] ? 620 : 900, "knows-" + part.ToLowerInvariant(), output);
            }

        // The personality is saved with Save, and only when it changed.
        var mine = new KnowledgeSheet(owner, null, parts, "", parts[3]);
        mine.Present(personality);
        var root = Arrange(mine, 680, 900);
        var words = Children<TextBox>(root).Single();
        var save = Children<Button>(root).Single(b => b.Content as string == "Save");
        Check(!mine.Unsaved && !save.IsEnabled, "nothing to save at first");
        words.Text += "\r\n- Be brief.";
        Check(mine.Unsaved && save.IsEnabled, "a change can be saved");
        Children<Button>(root).Single(b => b.Content as string == "Use Oracle’s own words").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Check(words.Text == personality.Usual && mine.Unsaved, "Oracle's own words wait for Save");
        words.Text = personality.Text.Replace("\n", "\r\n");
        Check(!mine.Unsaved, "line endings are no change");
        var use = Children<CheckBox>(root).Single();
        use.IsChecked = false;
        use.RaiseEvent(new RoutedEventArgs(CheckBox.ClickEvent));
        Check(mine.Unsaved && save.IsEnabled, "switched off");

        // Another machine's chats are shown: its notes can be changed here, its settings only there.
        foreach (string part in parts)
        {
            var far = new KnowledgeSheet(owner, null, parts, "Studio Mac", part);
            if (part == parts[0]) far.Present(memory); else if (part == parts[1]) far.Present(lessons); else if (part == parts[2]) far.Present(reminders); else far.Present(personality);
            var view = Arrange(far, 680, 1200);
            Check(part == parts[2] || Children<TextBlock>(view).Any(t => t.Text.Contains("in Oracle on Studio Mac")), part + " says where its settings are");
            Check(!Children<CheckBox>(view).Any() && !Children<ComboBox>(view).Any() && !Children<TextBox>(view).Any() && !far.Unsaved, part + " offers no setting of the wrong machine");
            Check(!Children<Button>(view).Any(b => b.Content as string == "Save" && b.Visibility == Visibility.Visible), "nothing to save there");
        }
        foreach (var (empty, text) in new (Action<KnowledgeSheet>, string)[]
        {
            (s => s.Present(new OracleMemory(false, true, [], [])), Knowledge.MemoryEmpty), (s => s.Present(new OracleLessons("off", [], [], false, 15, "")), Knowledge.LearningEmpty),
            (s => s.Present(Array.Empty<OracleReminder>()), Knowledge.RemindersEmpty)
        })
        {
            var sheet = new KnowledgeSheet(owner, null, parts, "", parts[0]);
            empty(sheet);
            Check(Children<TextBlock>(Arrange(sheet, 680, 900)).Any(t => t.Text == text), "what to do when there is nothing yet");
        }

        foreach (bool named in new[] { true, false })
        {
            var edit = new KnowledgeTextSheet(owner, named ? "Edit note" : "Add a lesson", named ? "Name" : "", named ? "The garden" : "", 60, named ? "What to remember, one fact per line" : "A rule for how Oracle should answer you",
                named ? "The beds face south.\nWater early." : "", 6000, (_, _, _) => Task.CompletedTask);
            var view = Arrange(edit, 580, named ? 560 : 400);
            var boxes = Children<TextBox>(view).ToArray();
            Check(boxes.Length == (named ? 2 : 1) && !edit.Unsaved, "one box for each text");
            boxes[^1].Text += "More";
            Check(edit.Unsaved, "typed text is protected");
            Layout.Save(view, 580, named ? 560 : 400, named ? "knows-edit-note" : "knows-add-lesson", output);
        }
        Console.WriteLine("Memory, learning, reminders and personality passed their width, switch, empty and unsaved checks.");
    }
}
