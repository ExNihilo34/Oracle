using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace OracleWindows;

internal sealed class ProjectMoveSheet : Sheet
{
    sealed record Place(string Id, string Label, string Search, Border Card, RadioButton Option);
    readonly List<Place> places = [];
    readonly TextBlock count, empty;
    readonly Button clear;
    readonly string current;
    readonly TextBox filter = new() { MaxLength = 200, MinHeight = 40, VerticalContentAlignment = VerticalAlignment.Center };
    Place? chosen;
    string? confirmed;

    // Only the explicit Move chat action can commit. An empty ID means General chats.
    internal string? Destination => DialogResult == true ? confirmed : null;
    internal string? PendingDestination => chosen is { Option.IsChecked: true, Option.IsEnabled: true,
        Card.Visibility: Visibility.Visible } ? chosen.Id : null;

    internal ProjectMoveSheet(MainWindow owner, OracleProject[] projects, string currentProject)
        : base(owner, "Move chat", "Move chat", 664)
    {
        MinHeight = 423;
        Apply.IsDefault = false;
        Apply.IsEnabled = false;
        var heading = new DockPanel { Margin = new Thickness(0, 0, 0, 4) };
        count = Note("", 13, "Mint");
        DockPanel.SetDock(count, Dock.Right);
        AutomationProperties.SetLiveSetting(count, AutomationLiveSetting.Polite);
        heading.Children.Add(count);
        var label = Note("Choose a destination", 15, "Ink");
        label.FontWeight = FontWeights.SemiBold;
        heading.Children.Add(label);
        Body.Children.Add(heading);

        var search = new DockPanel { Margin = new Thickness(0, 0, 0, 13) };
        clear = ActionButton("Clear", (_, _) => { filter.Clear(); filter.Focus(); });
        clear.Style = (Style)FindResource("Quiet");
        clear.MinWidth = 54;
        AutomationProperties.SetName(clear, "Clear destination filter");
        DockPanel.SetDock(clear, Dock.Right);
        search.Children.Add(clear);
        var box = new Grid();
        var hint = Note("Search names and descriptions", 14);
        hint.Margin = new Thickness(12, 0, 6, 0);
        hint.VerticalAlignment = VerticalAlignment.Center;
        hint.IsHitTestVisible = false;
        box.Children.Add(filter);
        box.Children.Add(hint);
        search.Children.Add(box);
        Body.Children.Add(search);
        AutomationProperties.SetName(filter, "Search destinations");
        AutomationProperties.SetAcceleratorKey(filter, "Ctrl+F");
        AutomationProperties.SetHelpText(filter, "Down focuses a destination. Choose one, then use Move chat to confirm.");
        empty = Note("", 14);
        Body.Children.Add(empty);

        // The service validates IDs. Discard ambiguous IDs and keep identically
        // named projects distinct even when filtering hides one of them.
        var unique = projects.Where(p => p.Id.Length > 0).GroupBy(p => p.Id)
            .Where(group => group.Count() == 1).Select(group => group.Single()).ToArray();
        var byName = unique.ToLookup(p => p.Name.Trim(), StringComparer.OrdinalIgnoreCase);
        string Label(OracleProject project)
        {
            var sameName = byName[project.Name.Trim()];
            if (sameName.Count() == 1 && !project.Name.Trim().Equals("General chats", StringComparison.OrdinalIgnoreCase))
                return project.Name;
            int length = Math.Min(4, project.Id.Length);
            while (length < project.Id.Length && sameName.Any(other =>
                other.Id != project.Id && other.Id.EndsWith(project.Id[^length..], StringComparison.Ordinal))) length++;
            return "Project " + project.Id[^length..] + "   ·   " + project.Name;
        }

        var list = new StackPanel();
        KeyboardNavigation.SetTabNavigation(list, KeyboardNavigationMode.Once);
        Body.Children.Add(list);
        void Add(string id, string title, string detail)
        {
            var text = new StackPanel();
            var name = Note(title, 15, "Ink");
            name.FontWeight = FontWeights.SemiBold;
            var summary = Note(detail, 13);
            foreach (var line in new[] { name, summary })
            {
                line.Margin = new Thickness(0);
                line.TextWrapping = TextWrapping.NoWrap;
                line.TextTrimming = TextTrimming.CharacterEllipsis;
                text.Children.Add(line);
            }
            var row = new DockPanel();
            bool here = id == currentProject;
            if (here)
            {
                var badge = Note("Current", 13, "Soft");
                badge.Margin = new Thickness(10, 0, 0, 0);
                badge.VerticalAlignment = VerticalAlignment.Center;
                DockPanel.SetDock(badge, Dock.Right);
                row.Children.Add(badge);
            }
            row.Children.Add(text);
            var option = new RadioButton
            {
                Style = (Style)FindResource("DestinationChoice"),
                GroupName = "Destination", Tag = id, Content = row, IsEnabled = !here,
                HorizontalContentAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Center,
                Background = Brushes.Transparent, Padding = new Thickness(10, 0, 0, 0),
                Cursor = here ? Cursors.Arrow : Cursors.Hand
            };
            AutomationProperties.SetName(option, title + (here ? ", current location" : ""));
            AutomationProperties.SetHelpText(option, detail);
            var card = new Border
            {
                Background = ColorOf(here ? "Side" : "Panel"), BorderBrush = ColorOf("Edge"),
                BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(12),
                Padding = new Thickness(14, 9, 14, 9), Margin = new Thickness(0, 0, 4, 7),
                Child = option, ToolTip = title + "\n" + detail
            };
            var place = new Place(id, title, title + " " + detail, card, option);
            option.Checked += (_, _) => Select(place);
            option.IsKeyboardFocusedChanged += (_, _) => Paint(place);
            card.MouseEnter += (_, _) => Paint(place);
            card.MouseLeave += (_, _) => Paint(place);
            card.MouseLeftButtonUp += (_, e) =>
            {
                if (!option.IsEnabled || e.Handled) return;
                option.Focus();
                option.IsChecked = true;
                e.Handled = true;
            };
            places.Add(place);
            list.Children.Add(card);
        }
        Add("", "General chats", "Outside projects, in your main chat list");
        static string Amount(int number, string name) => $"{number:N0} {name}" + (number == 1 ? "" : "s");
        foreach (var project in unique.OrderByDescending(p => p.Starred).ThenByDescending(p => p.Updated))
        {
            var info = Amount(project.Chats, "chat") + "   ·   " + Amount(project.Files, "file");
            if (!string.IsNullOrWhiteSpace(project.Description)) info += "   ·   " + project.Description;
            Add(project.Id, Label(project), info);
        }
        current = places.FirstOrDefault(p => p.Id == currentProject)?.Label ?? "Unavailable project";
        filter.TextChanged += (_, _) =>
        {
            hint.Visibility = filter.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
            Filter();
        };
        PreviewKeyDown += Keys;
        Loaded += (_, _) => filter.Focus();
        Filter();
    }

    void Paint(Place place)
    {
        var (card, radio) = (place.Card, place.Option);
        card.Background = ColorOf(!radio.IsEnabled ? "Side" : place == chosen ? "InputSurface" : "Panel");
        card.BorderBrush = ColorOf(radio.IsKeyboardFocused ? "Ink" : place == chosen ? "FocusEdge" :
            radio.IsEnabled && card.IsMouseOver ? "Mint" : "Edge");
    }

    void Select(Place? place)
    {
        var old = chosen;
        chosen = place;
        if (old != null)
        {
            if (old != place) old.Option.IsChecked = false;
            Paint(old);
        }
        if (place != null) Paint(place);
        Apply.IsEnabled = PendingDestination != null;
        string destination = place == null ? "Current location   ·   " + Privacy.Short(current, 48) : "Moving to   ·   " + Privacy.Short(place.Label, 48);
        Status.Text = destination + "\n" + (place == null ? "Select a destination to review the move." : place.Id == ""
            ? "Future replies won’t use project files or instructions."
            : "Future replies can use the destination project’s files and instructions.");
        Status.ToolTip = place?.Label ?? current;
        AutomationProperties.SetHelpText(Apply, Status.Text);
    }

    void Filter()
    {
        Select(null);
        string term = filter.Text.Trim();
        clear.Visibility = filter.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        int available = 0;
        foreach (var place in places)
        {
            bool show = place.Search.Contains(term, StringComparison.CurrentCultureIgnoreCase);
            place.Card.Visibility = show ? Visibility.Visible : Visibility.Collapsed;
            if (show && place.Option.IsEnabled) available++;
        }
        count.Text = $"{available:N0} available";
        empty.Visibility = available == 0 ? Visibility.Visible : Visibility.Collapsed;
        empty.Text = term.Length == 0 ? "Create a project first to move this chat."
            : "No other destinations match. Try another name or clear the filter.";
    }

    void Keys(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.F && Keyboard.Modifiers == ModifierKeys.Control)
        {
            filter.Focus();
            filter.SelectAll();
            e.Handled = true;
        }
        else if (Keyboard.Modifiers == ModifierKeys.None && (filter.IsKeyboardFocused || Keyboard.FocusedElement is RadioButton) &&
                 (e.Key is Key.Down or Key.Up || filter.IsKeyboardFocused && e.Key == Key.Enter))
        {
            Next(Keyboard.FocusedElement as RadioButton, e.Key == Key.Up)?.Focus();
            e.Handled = true;
        }
        else if (e.Key == Key.Enter && Keyboard.FocusedElement is RadioButton radio && radio.IsEnabled)
        {
            radio.IsChecked = true;
            e.Handled = true;
        }
    }

    internal RadioButton? Next(RadioButton? from, bool backwards)
    {
        var options = places.Where(p => p.Option.IsEnabled && p.Card.Visibility == Visibility.Visible)
            .Select(p => p.Option).ToArray();
        if (options.Length == 0) return null;
        int index = from == null ? -1 : Array.IndexOf(options, from);
        if (index < 0) return backwards ? options[^1] : options[0];
        return options[(index + (backwards ? -1 : 1) + options.Length) % options.Length];
    }

    protected override void Commit()
    {
        if (PendingDestination is not string id) return;
        confirmed = id;
        base.Commit();
    }
}
