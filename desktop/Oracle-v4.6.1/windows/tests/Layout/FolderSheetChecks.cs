using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using OracleWindows;

internal static class FolderSheetChecks
{
    static void Check(bool value, string detail)
    {
        if (!value) throw new InvalidOperationException("Folder sheet failed: " + detail);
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
        const string notes = "3f2a9c1b7d4e", away = "0123456789abcdef0123456789abcdef.aaaa9c1b7d4e", plans = "5555666677778888", gone = "9999666677778888";
        var service = new OracleService(19486);
        using var chats = new OracleChats(service);
        using var links = new MachineLinks(service);
        var sheet = new ChatFoldersSheet(owner, chats, links, [notes, gone], "abcdef99", true);
        var save = Children<Button>(Render(sheet, 580, 520, "folders", null)).Single(b => b.Content as string == "Save");
        Check(!save.IsEnabled, "nothing to save before the folders are known");
        sheet.Present([
            new(notes, "Notes", true, true, "", "/Users/alex/Notes", []),
            new(plans, "Plans", false, true, "", "/Users/alex/Plans", ["abcdef99"]),
            new(away, "Garden", false, false, "Gaming PC", "", [])]);
        var root = Render(sheet, 580, 520, "folders", output);
        var boxes = Children<CheckBox>(root).ToDictionary(b => (string)b.Tag);
        Check(save.IsEnabled && boxes[notes] is { IsChecked: true, IsEnabled: true }, "a chosen folder");
        Check(boxes[plans] is { IsChecked: true, IsEnabled: false }, "a project's folder is on and changed in the project");
        Check(boxes[away] is { IsChecked: false, IsEnabled: false }, "one that can't be found can't be switched on");
        Check(AutomationProperties.GetName(boxes[away]).Contains("On Gaming PC"), "says where it is");
        Check(sheet.Folders.SequenceEqual([notes]), "a removed folder and a project's folder aren't sent");
        boxes[notes].IsChecked = false;
        Check(sheet.Folders.Length == 0, "switched off");
        sheet.Present([]);
        Render(sheet, 475, 345, "folders-none", output);

        var access = new FolderAccessSheet(owner, "D:\\Notes", true);
        root = Render(access, 580, 470, "folder-access", output);
        Check(!access.Edit && Children<RadioButton>(root).Count() == 2, "read only unless chosen");
        Children<RadioButton>(root).Last().IsChecked = true;
        Check(access.Edit, "read and edit");
        Check(Children<TextBlock>(root).Any(t => t.Text.Contains("paired machines")), "says who else can use it");

        var think = new ThinkingSheet(owner, ["auto", "low", "high"], "auto");
        root = Render(think, 580, 480, "thinking-level", output);
        var levels = Children<RadioButton>(root).ToArray();
        Check(levels.Length == 3 && levels[0].IsChecked == true && think.Level == "auto", "the level in use");
        levels[2].IsChecked = true;
        Check(think.Level == "high" && levels[0].IsChecked == false, "one level at a time");

        // Permissions: nothing is chosen by opening it, and Bypass says what it risks before the button.
        var permissions = new PermissionsSheet(owner, "ask", "Broker bot");
        root = Render(permissions, 580, 640, "permissions", output);
        var modes = Children<RadioButton>(root).ToArray();
        string Shown() => string.Join(" ", Children<TextBlock>(root).Where(t => t.Visibility == Visibility.Visible).Select(t => t.Text));
        string Button() => (string)Children<Button>(root).Last().Content;
        Check(modes.Length == 3 && modes[0].IsChecked == true && permissions is { Mode: "ask", AlwaysAsk: "Broker bot" } && Button() == "Save", "the mode in use");
        modes[1].IsChecked = true;
        Check(permissions.Mode == "auto" && Button() == "Turn on Auto" && Shown().Contains("trading or money"), "Auto explains itself");
        modes[2].IsChecked = true;
        Check(permissions.Mode == "bypass" && Button() == "Bypass permissions" && Shown().Contains("without asking") && Shown().Contains("trading and money"), "Bypass warns");
        root = Render(permissions, 580, 640, "permissions-bypass", output);
        Check(Children<TextBox>(root).Single() is { Text: "Broker bot" } words && AutomationProperties.GetName(words) == "Always ask about", "the person's own list");
        var older = new PermissionsSheet(owner, "auto", null);
        root = Render(older, 580, 460, "permissions-older", output);
        Check(Children<RadioButton>(root).Count() == 2 && !Children<TextBox>(root).Any() && older is { Mode: "auto", AlwaysAsk: null }, "a service before 3.8 has neither Bypass nor the list");
        Console.WriteLine("Folder sheets passed.");
    }
}
