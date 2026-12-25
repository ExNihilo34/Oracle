using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace OracleWindows;

internal sealed record ModelChoice(LocalModel File, bool Loaded)
{
    public string State => Loaded ? "Loaded" : File.Projector != null ? "Text + photos" : "Text only";
    public string Size => $"{File.Bytes / 1073741824d:0.0} GiB";
    public string Symbol => Loaded ? "\uE73E" : File.Projector != null ? "\uEB9F" : "\uE8A5";
    public string Source
    {
        get
        {
            var parent = Path.GetDirectoryName(File.Path) ?? "";
            var label = Path.GetFileName(parent);
            if (label.Length > 17 && label.All(Uri.IsHexDigit)) label = "Snapshot " + label[..9];
            return (File.Projector != null ? "Vision available" : "Language model") +
                (File.PartCount > 1 ? $"   ·   {File.PartCount} parts" : "") + "   ·   " + label;
        }
    }
    public string Description => $"{File.Label}. {Size}. {State}. {Source}";
    public override string ToString() => File.Label;
}

internal sealed class LibrarySheet : Sheet
{
    readonly ListBox choices = new() { Background = Brushes.Transparent, BorderThickness = new Thickness(0) };
    readonly CheckBox vision = new() { Content = "Include photo support", Margin = new Thickness(0, 9, 0, 5) };
    readonly TextBlock note, location, tally;
    readonly TextBox filter = new() { MaxLength = 140, Padding = new Thickness(12, 8, 12, 8) };
    readonly ModelLibrary catalog;
    readonly ModelChoice[] rows;
    readonly LocalModel? previous;
    readonly bool hasVision;
    readonly bool running;
    readonly Dictionary<string, bool> preferences = new(StringComparer.OrdinalIgnoreCase);
    string? preferredPath;
    bool updatingMatches;
    internal LocalModel? Selection => (choices.SelectedItem as ModelChoice)?.File;
    internal string? Projector => vision.IsChecked == true ? Selection?.Projector : null;
    internal bool CanStart => Apply.IsEnabled;
    internal bool UseSettings, Unload;

    internal LibrarySheet(Window owner, ModelLibrary library, bool running, LocalModel? active = null,
        bool activeVision = false, bool ownsPort = false) : base(owner, "Local models", "Start model", 745)
    {
        catalog = library;
        this.running = running;
        previous = ownsPort ? active : null;
        hasVision = activeVision;
        preferredPath = active?.Path;
        if (active != null) preferences[active.Path] = activeVision;
        rows = library.Files.Select(f => new ModelChoice(f, Same(previous?.Path, f.Path))).ToArray();
        var header = new DockPanel { Margin = new Thickness(0, 0, 0, 7) };
        tally = Note("", 13, "Mint");
        DockPanel.SetDock(tally, Dock.Right); header.Children.Add(tally);
        header.Children.Add(Note("On this PC", 15, "Ink"));
        Body.Children.Add(header);
        if (rows.Length > 3)
        {
            var finder = new Grid { Margin = new Thickness(0, 0, 0, 9) };
            finder.Children.Add(filter);
            var hint = Note("Search name, folder or capability");
            hint.Margin = new Thickness(13, 0, 0, 0);
            hint.VerticalAlignment = VerticalAlignment.Center;
            hint.IsHitTestVisible = false;
            finder.Children.Add(hint);
            Body.Children.Add(finder);
            AutomationProperties.SetName(filter, "Search installed models");
            filter.TextChanged += (_, _) =>
            {
                hint.Visibility = filter.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
                Filter(filter.Text);
            };
            filter.PreviewKeyDown += (_, e) =>
            {
                if (e.Key is Key.Down or Key.Enter && choices.SelectedItem is ModelChoice row)
                {
                    choices.ScrollIntoView(row);
                    choices.UpdateLayout();
                    (choices.ItemContainerGenerator.ContainerFromItem(row) as ListBoxItem)?.Focus();
                    e.Handled = true;
                }
            };
        }
        choices.ItemContainerStyle = (Style)FindResource("ModelOption");
        ScrollViewer.SetHorizontalScrollBarVisibility(choices, ScrollBarVisibility.Disabled);
        ScrollViewer.SetVerticalScrollBarVisibility(choices, ScrollBarVisibility.Auto);
        VirtualizingPanel.SetVirtualizationMode(choices, VirtualizationMode.Recycling);
        VirtualizingPanel.SetScrollUnit(choices, ScrollUnit.Pixel);
        choices.MaxHeight = 240;
        AutomationProperties.SetName(choices, "Available model files");
        Body.Children.Add(choices);
        Body.Children.Add(vision);
        note = Note("", 13);
        Body.Children.Add(note);
        location = Note("", 12);
        Body.Children.Add(location);
        var engine = Note(library.Engine == null ? "Choose a trusted llama-server.exe in Settings." :
            "Engine   ·   " + library.Engine, 12, library.Engine == null ? "Warn" : "Soft");
        Body.Children.Add(engine);
        if (catalog.LinkedFolders > 0) Body.Children.Add(Note(
            catalog.LinkedFolders == 1 ? "One linked folder was skipped. Add the original folder in Settings." :
            $"{catalog.LinkedFolders:N0} linked folders were skipped. Add the original folders in Settings.", 13, "Warn"));
        if (catalog.Truncated) Body.Children.Add(Note("The folder scan reached its limit. You can choose another file in Settings.", 13, "Warn"));
        var browse = ActionButton("Choose files in Settings", (_, _) => { UseSettings = true; DialogResult = true; });
        browse.HorizontalAlignment = HorizontalAlignment.Left; browse.Margin = new Thickness(0, 10, 0, 0);
        Body.Children.Add(browse);
        if (running) Actions.Children.Insert(0, ActionButton("Unload", (_, _) => { Unload = true; DialogResult = true; }));
        choices.SelectionChanged += (_, _) =>
        {
            var file = Selection;
            if (file == null) return;
            if (!updatingMatches) preferredPath = file.Path;
            vision.IsChecked = file.Projector != null && preferences.GetValueOrDefault(file.Path, true);
            Refresh();
        };
        vision.Click += (_, _) =>
        {
            if (Selection != null) preferences[Selection.Path] = vision.IsChecked == true;
            Refresh();
        };
        Filter("");
        Loaded += (_, _) =>
        {
            if (filter.IsVisible) filter.Focus();
            else if (Selection != null) choices.Focus();
            else browse.Focus();
        };
    }
    static bool Same(string? left, string? right) => string.Equals(left, right, StringComparison.OrdinalIgnoreCase);
    internal void Filter(string text)
    {
        string[] terms = text.Split(' ', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries);
        var matches = terms.Length == 0 ? rows : rows.Where(row => terms.All(term =>
            row.Description.Contains(term, StringComparison.CurrentCultureIgnoreCase) ||
            row.File.Path.Contains(term, StringComparison.OrdinalIgnoreCase))).ToArray();
        tally.Text = matches.Length == rows.Length ? $"{matches.Length} installed" : $"{matches.Length} of {rows.Length}";
        updatingMatches = true;
        try
        {
            choices.ItemsSource = matches;
            choices.SelectedItem = matches.FirstOrDefault(x => Same(x.File.Path, preferredPath)) ?? matches.FirstOrDefault();
        }
        finally { updatingMatches = false; }
        if (choices.SelectedItem is ModelChoice row) choices.ScrollIntoView(row);
        Refresh();
    }
    void Refresh()
    {
        var file = Selection;
        vision.Visibility = file?.Projector != null ? Visibility.Visible : Visibility.Collapsed;
        vision.ToolTip = file?.Projector;
        location.Text = file == null ? rows.Length == 0 ? "No models found. Add a model folder or choose a GGUF in Settings." :
            "No matching models. Try another search." : "File   ·   " + file.Path;
        note.Text = file?.MemoryAdvice(Projector != null) ?? "";
        bool active = previous != null && file != null && Same(file.Path, previous.Path);
        bool unchanged = active && (Projector != null) == hasVision && (!hasVision || Same(Projector, previous!.Projector));
        Apply.IsEnabled = catalog.Engine != null && file != null && !unchanged;
        Apply.Content = unchanged ? "Running" : active ? "Reload model" : running ? "Switch model" : "Start model";
        Status.Text = unchanged ? "Already running. Close this panel to continue chatting." :
            running ? "Starting another model unloads the current one." :
            "Check the files before starting. Closing Oracle releases the model.";
    }
}
