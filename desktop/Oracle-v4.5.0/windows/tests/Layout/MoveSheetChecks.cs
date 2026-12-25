using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using OracleWindows;

internal static class MoveSheetChecks
{
    static void Check(bool value, string detail)
    {
        if (!value) throw new InvalidOperationException("Move chat failed: " + detail);
    }

    static IEnumerable<T> Children<T>(DependencyObject root) where T : DependencyObject
    {
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
        {
            var child = VisualTreeHelper.GetChild(root, i);
            if (child is T item) yield return item;
            foreach (var nested in Children<T>(child)) yield return nested;
        }
    }

    static FrameworkElement Render(ProjectMoveSheet sheet, int width, int height, string? output = null)
    {
        var root = (FrameworkElement)sheet.Content;
        root.Measure(new Size(width, height));
        root.Arrange(new Rect(0, 0, width, height));
        root.UpdateLayout();
        Check(!sheet.IsVisible && !sheet.IsLoaded, "preview must stay offscreen");
        var move = Children<Button>(root).Single(b => b.Content as string == "Move chat");
        var origin = move.TranslatePoint(new Point(), root);
        Check(move.ActualWidth > 70 && move.ActualHeight > 30 && origin.X >= 0 && origin.Y >= 0 &&
            origin.X + move.ActualWidth <= width + 1 && origin.Y + move.ActualHeight <= height + 1,
            "confirmation stays in the footer at " + width);
        Layout.Save(root, width, height, "move-chat", output);
        return root;
    }

    internal static void Run(MainWindow owner, string? output)
    {
        Check(Application.Current is App { LayoutOnly: true }, "requires isolated layout mode");
        const string sky = "a102bcde01233456", coast = "a102bcde11233456";
        OracleProject[] projects =
        [
            new(sky, "Night sky atlas", "Field notes and star maps", 6, 12, DateTimeOffset.UnixEpoch, true),
            new(coast, "Coastal railway", "A slow trip along the Pacific", 4, 7, DateTimeOffset.UnixEpoch, false),
            new("a20189ef01230056", "Studio acoustics", "Listening room measurements", 2, 1, DateTimeOffset.UnixEpoch, false)
        ];
        var sheet = new ProjectMoveSheet(owner, projects, "");
        var visual = Render(sheet, 580, 590);
        var filter = Children<TextBox>(visual).Single();
        var confirm = Children<Button>(visual).Single(b => b.Content as string == "Move chat");
        Check(!confirm.IsEnabled && !confirm.IsDefault && Children<Button>(visual).Single(b => b.IsCancel).IsEnabled &&
            sheet.PendingDestination == null && sheet.Destination == null, "explicit confirmation with cancel");
        Check(AutomationProperties.GetName(filter) == "Search destinations" &&
            Children<RadioButton>(visual).Single(r => (string)r.Tag == "").IsEnabled == false,
            "current General location is unavailable");
        var first = sheet.Next(null, false)!;
        var last = sheet.Next(null, true)!;
        Check((string)first.Tag == sky && last != first && sheet.Next(last, false) == first &&
            sheet.Next(first, true) == last, "keyboard navigation skips current and wraps");
        first.IsChecked = true;
        Check(confirm.IsEnabled && sheet.PendingDestination == sky && sheet.Destination == null &&
            AutomationProperties.GetHelpText(confirm).Contains("files and instructions"),
            "selection previews project context without moving");
        Render(sheet, 580, 590, output);

        filter.Text = " PACIFIC ";
        Check(!confirm.IsEnabled && sheet.PendingDestination == null && sheet.Destination == null,
            "filter change clears a pending selection");
        var only = sheet.Next(null, false)!;
        Check((string)only.Tag == coast && sheet.Next(only, true) == only, "description filter and a single result");
        filter.Text = "no match in these projects";
        Check(sheet.Next(null, false) == null && !confirm.IsEnabled, "zero matches cannot move");
        filter.Clear();
        Check(sheet.Next(null, false) == first && sheet.PendingDestination == null, "clearing never selects a result");

        var duplicates = new ProjectMoveSheet(owner, [projects[0], projects[1] with { Name = "Night sky atlas" }], sky);
        var compact = Render(duplicates, 475, 425);
        var choices = Children<RadioButton>(compact).ToDictionary(r => (string)r.Tag);
        Check(!choices[sky].IsEnabled && choices[coast].IsEnabled &&
            AutomationProperties.GetName(choices[sky]).Contains("01233456") &&
            AutomationProperties.GetName(choices[coast]).Contains("11233456"),
            "same-name projects with matching suffixes are distinguishable");
        choices[coast].IsChecked = true;
        Check(duplicates.PendingDestination == coast && duplicates.Destination == null, "same name keeps exact ID");
        choices[""].IsChecked = true;
        Check(duplicates.PendingDestination == "" && duplicates.Destination == null && choices[coast].IsChecked != true,
            "General is a distinct choice from cancellation");
        Render(duplicates, 475, 425, output);
        Check(choices[""].Template.FindName("Tick", choices[""]) is FrameworkElement { Visibility: Visibility.Visible } &&
            choices[sky].Template.FindName("Mark", choices[sky]) is FrameworkElement { Visibility: Visibility.Collapsed } &&
            choices[coast].Template.FindName("Tick", choices[coast]) is FrameworkElement { Visibility: Visibility.Collapsed },
            "only the destination shows a checkmark");
        var invalid = new ProjectMoveSheet(owner, [projects[0], projects[0], projects[1] with { Id = "" }], "");
        Check(invalid.Next(null, false) == null && invalid.PendingDestination == null,
            "duplicate or missing project IDs cannot be selected");
        Console.WriteLine("Move chat checks passed for search, keyboard, duplicate names, General and confirmation.");
    }
}
