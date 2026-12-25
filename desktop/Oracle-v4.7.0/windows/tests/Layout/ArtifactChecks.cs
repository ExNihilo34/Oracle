using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using OracleWindows;

// Documents, pages and programs that a reply wrote: their card in the chat, their window and their list.
internal static class ArtifactChecks
{
    static void Check(bool ok, string what) { if (!ok) throw new InvalidOperationException("Documents failed: " + what); }
    static IEnumerable<T> Children<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var nested in Children<T>(child)) yield return nested;
        }
    }
    static FrameworkElement Arrange(FrameworkElement view, int width, int height)
    {
        view.Measure(new Size(width, height));
        view.Arrange(new Rect(0, 0, width, height));
        view.UpdateLayout();
        return view;
    }
    static void Fits(FrameworkElement view, int width, string what)
    {
        foreach (var element in Children<FrameworkElement>(view).Where(e => e is TextBlock or Button && e.ActualWidth > 0))
        {
            var p = element.TranslatePoint(new Point(), view);
            Check(p.X >= -1 && p.X + element.ActualWidth <= width + 1, $"{what} fits in {width}: {(element as TextBlock)?.Text}");
        }
    }
    static Button Named(DependencyObject view, string text) => Children<Button>(view).Single(b => b.Content as string == text);
    static void Press(Button button) => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));

    internal static void Run(MainWindow owner, string? output)
    {
        const string plan = "# Garden plan\n\n**Beds** face south.\n\n| Bed | Plant |\n|---|---|\n| 1 | Tomatoes |\n| 2 | Beans |\n\n- Water early\n- Mulch in May\n\n```python\nprint('inside')\n```\nEnd of the plan.";
        const string text = "Here is the plan.\n\nArtifact: Garden plan for a small south-facing garden with tomatoes, beans and herbs\n```markdown\n" + plan + "\n```\n\nAnd a page:\n\nArtifact: Watering page\n```html\n<h1>Water</h1>\n```\nAn ordinary example:\n```python\nprint('kept as code')\n```\nTell me what to change.";
        const string longTitle = "Garden plan for a small south-facing garden with tomatoes, beans and herbs";
        ArtifactLink first = new("0123456789abcdef", 2, longTitle, "markdown", "markdown", 0), second = new("0123456789abcde0", 1, "Watering page", "html", "html", 1);
        var turn = new Turn("assistant", text, "Example") { Made = [first, second] };

        foreach (int width in new[] { 330, 710 })
        {
            var panel = new StackPanel { Background = owner.Background };
            owner.AddReply(panel, turn);
            Arrange(panel, width, 900);
            var cards = Children<Border>(panel).Where(b => AutomationProperties.GetAutomationId(b) == "ArtifactCard").ToArray();
            Check(cards.Length == 2 && Children<Button>(panel).Count(b => AutomationProperties.GetName(b).StartsWith("Open ")) == 2, "a card for each");
            Check(Children<TextBlock>(cards[0]).Any(t => t.Text == "Document   ·   Version 2") && Children<TextBlock>(cards[1]).Any(t => t.Text == "Page"), "what it is");
            Check(!Said(panel).Contains("<h1>") && !Said(panel).Contains("face south") && Said(panel).Contains("kept as code") && Said(panel).Contains("Here is the plan.") && Said(panel).Contains("Tell me what to change."), "only the document gives way to its card");
            Fits(panel, width, "the reply");
            Layout.Save(panel, width, 520, "artifact-cards-" + width, output);
        }
        // Where the note and the text don't agree, the text stays as it is.
        foreach (var wrong in new ArtifactLink[][] { [first with { At = 5 }], [second with { At = 0 }], [] })
        {
            var panel = new StackPanel();
            owner.AddReply(panel, turn with { Made = wrong });
            Arrange(panel, 710, 1500);
            Check(!Children<Border>(panel).Any(b => AutomationProperties.GetAutomationId(b) == "ArtifactCard") && Said(panel).Contains("<h1>Water</h1>"), "nothing is hidden behind a wrong card");
        }
        Check(MainWindow.SameMessage(turn, turn with { Made = [first with { }, second with { }] }) && !MainWindow.SameMessage(turn, turn with { Made = [first] }), "an unchanged reply stays as it is");

        var at = new DateTimeOffset(new DateTime(2026, 12, 25, 6, 0, 0, DateTimeKind.Local));
        var item = new Artifact(first.Id, longTitle, "markdown", "markdown", [new(1, "# First", at, "Example"), new(2, plan, at.AddMinutes(4), "Example"), new(3, "# Third", at.AddMinutes(9), "Example")]);
        foreach (int width in new[] { 475, 840 })
        {
            var sheet = new ArtifactSheet(owner, item, 2, owner.Formatted, () => Task.CompletedTask);
            var view = Arrange((FrameworkElement)sheet.Content, width, 800);
            Check(!sheet.IsVisible && !sheet.IsLoaded, "the window stays offscreen");
            Check(sheet.Shown == plan && Children<TextBlock>(view).Any(t => t.Text == "Document   ·   Version 2 of 3   ·   25 Dec 2026, 6:04 AM"), "the version of the reply");
            Check(Said(view).Contains("Tomatoes") && Said(view).Contains("inside") && !Said(view).Contains("**Beds**"), "formatted");
            Fits(view, width, "the document");
            Layout.Save(view, width, 800, "artifact-document-" + width, output);
            Press(Named(view, "Show as text"));
            Arrange(view, width, 800);
            Check(Children<TextBox>(view).Any(t => t.Text.Contains("**Beds** face south.") && t.IsReadOnly), "as it was written");
            Press(Named(view, "Newer version"));
            Arrange(view, width, 800);
            Check(sheet.Shown == "# Third" && !Named(view, "Newer version").IsEnabled && Named(view, "Older version").IsEnabled, "the newest");
            Press(Named(view, "Older version")); Press(Named(view, "Older version"));
            Check(sheet.Shown == "# First" && !Named(view, "Older version").IsEnabled, "the oldest");
        }
        var page = new ArtifactSheet(owner, new(second.Id, "Watering page", "html", "html", [new(1, "<h1>Water</h1><script>alert(1)</script>", default, "")]), 9, owner.Formatted, null, "That artifact doesn’t exist any more. This is the text from the reply.");
        var shown = Arrange((FrameworkElement)page.Content, 700, 700);
        Check(Children<TextBox>(shown).Any(t => t.Text.StartsWith("<h1>Water") && t.IsReadOnly) && !Children<Button>(shown).Any(b => b.Content as string is "Delete…" && b.IsVisible), "a page is shown as its code");
        Check(Children<TextBlock>(shown).Any(t => t.Text.Contains("Save a copy to open it in your browser")) && Children<TextBlock>(shown).Any(t => t.Text.Contains("text from the reply")), "what can be done with it");
        Check(Children<Button>(shown).Where(b => b.Content as string is "Older version" or "Newer version" or "Show as text").All(b => b.Visibility != Visibility.Visible), "nothing to choose from");
        Layout.Save(shown, 700, 700, "artifact-page", output);

        string folder = Directory.CreateTempSubdirectory("oracle-documents-").FullName;
        try
        {
            string target = Path.Combine(folder, "Watering page.html");
            File.WriteAllText(target, "old");
            Check(page.Save(target) && File.ReadAllText(target) == page.Shown && Directory.GetFiles(folder).Length == 1, "a copy replaces the old one");
            Check(!page.Save(Path.Combine(folder, "missing", "x.html")) && Directory.GetFiles(folder).Length == 1, "a folder that is gone");
            Check(Children<TextBlock>(shown).Any(t => t.Text.Contains("couldn’t be saved there")), "and it says so");
        }
        finally { Directory.Delete(folder, true); }

        ArtifactInfo[] many = [new(first.Id, longTitle, "markdown", "markdown", 3, "Planning the garden for next spring with the neighbours", at), new(second.Id, "Watering page", "html", "html", 1, "", at), new("0123456789abcde1", "Water timer", "code", "python", 1, "Tools", default)];
        foreach (int width in new[] { 475, 640 })
        {
            var sheet = new ArtifactListSheet(owner, ["This chat", "This project", "Everything"], (_, _) => Task.FromResult(many));
            sheet.Present(many, "This chat");
            var view = Arrange((FrameworkElement)sheet.Content, width, 560);
            Check(Children<Button>(view).Count(b => AutomationProperties.GetName(b).StartsWith("Open ")) == 3 && Children<TextBlock>(view).Any(t => t.Text == "Python   ·   From “Tools”"), "each one is listed");
            Fits(view, width, "the list");
            Layout.Save(view, width, 560, "artifact-list-" + width, output);
            sheet.Present([], "Everything");
            Check(Children<TextBlock>(Arrange(view, width, 560)).Any(t => t.Text.StartsWith("Nothing yet.")), "nothing yet");
        }
        Console.WriteLine("Documents in replies passed their card, version, copy, width and disagreement checks.");
    }

    // Everything there is to read, whatever kind of box it stands in.
    static string Said(DependencyObject root) => string.Join("\n", Children<FrameworkElement>(root).Select(e => e switch
    {
        TextBlock t => t.Text, RichTextBox r => new System.Windows.Documents.TextRange(r.Document.ContentStart, r.Document.ContentEnd).Text, TextBox b => b.Text, _ => ""
    }));
}
