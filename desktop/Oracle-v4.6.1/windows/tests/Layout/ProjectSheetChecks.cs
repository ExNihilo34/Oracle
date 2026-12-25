using System.Text.Json;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using OracleWindows;

// The project sheet: its texts, its files and their states. Nothing is shown and no service runs.
internal static class ProjectSheetChecks
{
    static void Check(bool ok, string what) { if (!ok) throw new InvalidOperationException("Project sheet failed: " + what); }
    static IEnumerable<T> Children<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var nested in Children<T>(child)) yield return nested;
        }
    }
    static FrameworkElement Render(Window sheet, int width, int height, string name, string? output)
    {
        var root = (FrameworkElement)sheet.Content;
        root.Measure(new Size(width, height));
        root.Arrange(new Rect(0, 0, width, height));
        root.UpdateLayout();
        Check(!sheet.IsVisible && !sheet.IsLoaded, "preview must stay offscreen");
        Layout.Save(root, width, height, name, output);
        return root;
    }

    internal static void Run(MainWindow owner, string? output)
    {
        using var chats = new OracleChats(new OracleService(19488));
        ProjectDetails Project(params (string Name, string Status, string Note)[] files)
        {
            using var doc = JsonDocument.Parse(JsonSerializer.Serialize(new
            {
                id = "abcdef99", name = "Garden", description = "Beds and pots", instructions = "Answer briefly.\nUse °C.",
                files = files.Select((f, i) => new { id = "a1b2c3d4" + i, name = f.Name, kind = "pdf", sizeBytes = 482113 * (i + 1), status = f.Status, note = f.Note }),
                knowledge = new { mode = "full", tokens = 3277, contextSize = 32768, modelName = "Example 12B" }
            }));
            return ProjectFiles.Read(doc.RootElement);
        }
        var sheet = new ProjectSheet(owner, chats, "abcdef99");
        var root = Render(sheet, 660, 740, "project-loading", null);
        var save = Children<Button>(root).Single(b => b.Content as string == "Save");
        var add = Children<Button>(root).Single(b => b.Content as string == "Add files…");
        var texts = Children<TextBox>(root).ToArray();
        Check(!save.IsEnabled && !add.IsEnabled && texts.Length == 3 && texts.All(t => !t.IsEnabled), "nothing can be changed before the project is known");

        sheet.Present(Project());
        root = Render(sheet, 660, 740, "project-empty", output);
        Check(save.IsEnabled && add.IsEnabled && !sheet.Unsaved && Children<TextBlock>(root).Any(t => t.Text == ProjectFiles.Nothing), "an empty project says what files are for");

        texts[2].Text = "Answer briefly.\r\nUse °C.";
        Check(!sheet.Unsaved, "another way to end a line is no change");
        texts[2].Text += "\r\nName the bed.";
        Check(sheet.Unsaved, "a change is noticed");
        sheet.Present(Project(("Planting plan with a very long name that does not fit beside its three buttons 2027.pdf", "ready", ""),
            ("Soil report.pdf", "processing", ""), ("Scan.pdf", "failed", "This PDF is protected. Open it and use Print → Save as PDF to make a copy Oracle can read.")));
        Check(sheet.Unsaved && texts[2].Text.EndsWith("Name the bed."), "what was typed stays while files are read");
        foreach (int width in new[] { 475, 660 })
        {
            root = Render(sheet, width, 900, "project", output);
            foreach (var text in Children<TextBlock>(root).Where(t => t.ActualWidth > 0))
            {
                var p = text.TranslatePoint(new Point(), root);
                Check(p.X >= -1 && p.X + text.ActualWidth <= width + 1, "fits in " + width + ": " + text.Text);
            }
        }
        var tools = Children<Button>(root).Where(b => AutomationProperties.GetName(b).Contains(".pdf")).ToArray();
        Check(tools.Length == 9 && tools.Count(b => AutomationProperties.GetName(b).StartsWith("Read the text of") && b.IsEnabled) == 1, "only a file with text can be read");
        Check(tools.All(b => b.ActualWidth >= 32 && b.ActualHeight >= 30) && Children<TextBlock>(root).Any(t => t.Text == "3 of 50"), "buttons of a usable size, and the count");

        var full = Project(Enumerable.Range(1, ProjectFiles.MaxFiles).Select(i => ($"Note {i}.pdf", "ready", "")).ToArray());
        sheet.Present(full);
        Check(!add.IsEnabled && (add.ToolTip as string)!.Contains("50"), "a full project takes no more files");

        var reader = new FileTextSheet(owner, chats, "abcdef99", full.Files[0], ("Bed 1: tomatoes\nBed 2: beans", 28, 90));
        root = Render(reader, 700, 640, "project-file-text", output);
        var view = Children<TextBox>(root).Single();
        Check(view is { IsReadOnly: true, Text: "Bed 1: tomatoes\nBed 2: beans" } && Children<Button>(root).Any(b => b.Content as string == "Show more" && b.Visibility == Visibility.Visible), "the text, and more of it");
        var whole = new FileTextSheet(owner, chats, "abcdef99", full.Files[0], ("Bed 1", 5, 5));
        Check(Children<Button>(Render(whole, 700, 640, "project-file-text", null)).Single(b => b.Content as string == "Show more").Visibility == Visibility.Collapsed, "nothing more to show");
        Console.WriteLine("Project sheet passed its texts, files, widths and limits.");
    }
}
