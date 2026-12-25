using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;

namespace OracleWindows;

// Who sits on one council: each seat's name, role, model and own words, the chair, and how the
// seats work. Nothing changes until Save, which the service checks again.
internal sealed class CouncilSeatsSheet : Sheet
{
    sealed class Card(string id)
    {
        internal readonly string Id = id;
        internal required Border View;
        internal required TextBlock Number, Help, Trouble;
        internal required TextBox Name, Words;
        internal required ComboBox Model;
        internal ComboBox? Role;
        internal required FrameworkElement WordsBox;
        internal required Button AddWords;
        internal Button? Remove;
        internal string Was = "";
        // (A judge without a name gets its usual one from the service: Melchior, Balthasar or Casper.)
        internal CouncilSeat Seat => new(Id, Name.Text.Trim() is { Length: > 0 } name || Role == null ? Name.Text.Trim() : CouncilSeats.Role(Was).Label, Was,
            ((CouncilChoice)Model.SelectedItem).Value, ProjectFiles.Lines(Words.Text).Trim());
    }

    readonly CouncilSetup before;
    readonly string style;
    readonly IReadOnlyList<CouncilModel> models;
    readonly Func<CouncilLineup, CouncilPace, CancellationToken, Task<CouncilSetup>> save;
    readonly CancellationTokenSource lifetime = new();
    readonly List<Card> cards = [];
    readonly StackPanel list = new();
    readonly TextBlock count, shared, chairTrouble, memory;
    readonly Button? add;
    readonly ComboBox? chair;
    readonly Dictionary<string, FrameworkElement> options = [];
    readonly ComboBox length, atOnce;
    readonly CheckBox together;
    readonly CouncilLineup opened;
    readonly CouncilPace openedPace;
    bool saving;
    internal CouncilSetup Result { get; private set; }

    internal CouncilSeatsSheet(Window owner, CouncilSetup setup, string style, IReadOnlyList<CouncilModel> models,
        Func<CouncilLineup, CouncilPace, CancellationToken, Task<CouncilSetup>> save) : base(owner, "Council seats", "Save", 760)
    {
        before = Result = setup; this.style = style; this.models = models; this.save = save;
        Width = Math.Min(660, SystemParameters.WorkArea.Width - 30);
        var lineup = setup.Lineups[style];
        var (label, help) = CouncilStyles.Words(style);
        Body.Children.Add(Note($"{label}. {help}.", 15, "Ink"));
        Body.Children.Add(Note(CouncilSeats.Intro, 13));

        var head = new DockPanel { Margin = new Thickness(0, 12, 0, 2) };
        if (!CouncilSeats.Fixed(style))
        {
            add = ActionButton("Add a seat", (_, _) => AddSeat());
            add.Style = (Style)FindResource("Quiet");
            add.Foreground = ColorOf("Mint");
            add.Margin = new Thickness(0);
            DockPanel.SetDock(add, Dock.Right);
            head.Children.Add(add);
        }
        var title = Note("Seats", 15, "Ink");
        title.FontWeight = FontWeights.SemiBold;
        title.VerticalAlignment = VerticalAlignment.Center;
        head.Children.Add(title);
        DockPanel.SetDock(title, Dock.Left);
        head.Children.Add(count = Note("", 13));
        count.Margin = new Thickness(10, 1, 0, 0);
        count.VerticalAlignment = VerticalAlignment.Center;
        Body.Children.Add(head);
        AutomationProperties.SetName(list, "Seats");
        Body.Children.Add(list);
        shared = Trouble();
        Body.Children.Add(shared);
        if (CouncilSeats.Note(style) is { Length: > 0 } note) Body.Children.Add(Note(note, 13));

        chairTrouble = Trouble();
        if (CouncilSeats.HasChair(style))
        {
            Field("Chair’s model", chair = Combo(CouncilSeats.Models(models, lineup.Chair), lineup.Chair, (_, _) => Refresh()));
            Body.Children.Add(chairTrouble);
            Body.Children.Add(Note(CouncilSeats.ChairWork(style), 13));
        }
        foreach (var option in CouncilSeats.Options(style))
        {
            int now = lineup.Options.GetValueOrDefault(option.Key, option.Usual);
            if (option.Switch)
            {
                var box = new CheckBox { Content = option.Label, IsChecked = now == 1, Margin = new Thickness(0, 14, 0, 0) };
                AutomationProperties.SetHelpText(box, option.Help);
                Body.Children.Add(options[option.Key] = box);
            }
            else Field(option.Label, options[option.Key] = Numbers(option.Least, option.Most, now));
            Body.Children.Add(Note(option.Help, 13));
        }

        var every = Note("For every council", 17, "Mint");
        every.Margin = new Thickness(0, 20, 0, 0);
        Body.Children.Add(every);
        Field("How long a seat’s answer may be", length = Combo(CouncilSeats.Lengths, setup.Pace.Length));
        Body.Children.Add(Note("The final reply isn’t limited by this.", 13));
        Body.Children.Add(together = new CheckBox { Content = "Run seats at the same time", IsChecked = setup.Pace.SideBySide, Margin = new Thickness(0, 14, 0, 0) });
        Body.Children.Add(Note("Seats that share a model write together. Needs plenty of memory.", 13));
        Field("Models loaded at once", atOnce = Numbers(1, 3, setup.Pace.AtOnce));
        atOnce.SelectionChanged += (_, _) => Refresh();
        Body.Children.Add(memory = Note("", 13));

        foreach (var seat in lineup.Seats) AddCard(seat);
        Refresh();
        opened = Lineup; openedPace = Pace;
        Loaded += (_, _) => Dismiss.Focus();
        Closing += (_, e) =>
        {
            if (Unsaved && !saving && !Confirm(this, "Discard your changes?", "What you changed in this council will be lost.", "Discard")) { e.Cancel = true; return; }
            lifetime.Cancel();
        };
    }

    TextBlock Trouble()
    {
        var line = Note("", 13, "Warn");
        line.Visibility = Visibility.Collapsed;
        return line;
    }
    static void Say(TextBlock line, string text) { line.Text = text; line.Visibility = text.Length > 0 ? Visibility.Visible : Visibility.Collapsed; }

    ComboBox Combo(CouncilChoice[] choices, string now, SelectionChangedEventHandler? changed = null)
    {
        var combo = new ComboBox { ItemsSource = choices, SelectedItem = choices.FirstOrDefault(c => c.Value == now) ?? choices[0] };
        if (changed != null) combo.SelectionChanged += changed;
        // Scrolling the window over a closed list must not choose another model unseen.
        combo.PreviewMouseWheel += (_, e) =>
        {
            if (combo.IsDropDownOpen) return;
            e.Handled = true;
            Body.RaiseEvent(new MouseWheelEventArgs(e.MouseDevice, e.Timestamp, e.Delta) { RoutedEvent = MouseWheelEvent, Source = combo });
        };
        return combo;
    }
    ComboBox Numbers(int least, int most, int now) =>
        Combo([.. Enumerable.Range(least, most - least + 1).Select(n => new CouncilChoice(n.ToString(), n.ToString()))], now.ToString());
    static string Chosen(ComboBox combo) => ((CouncilChoice)combo.SelectedItem).Value;

    internal CouncilLineup Lineup => new(style, [.. cards.Select(c => c.Seat)], chair == null ? "" : Chosen(chair), options.ToDictionary(o => o.Key,
        o => o.Value is ComboBox number ? int.Parse(Chosen(number)) : ((CheckBox)o.Value).IsChecked == true ? 1 : 0));
    internal CouncilPace Pace => new(Chosen(length), together.IsChecked == true, int.Parse(Chosen(atOnce)));
    internal bool Unsaved => DialogResult != true && (Lineup != opened || Pace != openedPace);

    void AddSeat()
    {
        if (cards.Count >= CouncilSeats.Most) return;
        var card = AddCard(CouncilSeats.Another([.. cards.Select(c => c.Seat)]));
        Refresh();
        card.View.BringIntoView();
        card.Name.Focus(); card.Name.SelectAll();
    }

    Card AddCard(CouncilSeat seat)
    {
        bool set = CouncilSeats.Fixed(style);
        var number = Note("", 14, "Mint");
        number.FontWeight = FontWeights.SemiBold;
        number.VerticalAlignment = VerticalAlignment.Center;
        number.Margin = new Thickness(2, 0, 12, 0);
        var name = new TextBox { Text = seat.Name, MaxLength = CouncilSeats.MaxName, MinHeight = 37 };
        var top = new DockPanel();
        Button? remove = null;
        if (!set)
        {
            remove = new Button
            {
                Style = (Style)FindResource("Quiet"), FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"), Content = "\uE74D", FontSize = 14,
                MinWidth = 34, MinHeight = 32, Padding = new Thickness(7, 4, 7, 4), Margin = new Thickness(6, 0, 0, 0), ToolTip = "Remove this seat"
            };
            DockPanel.SetDock(remove, Dock.Right);
            top.Children.Add(remove);
        }
        DockPanel.SetDock(number, Dock.Left);
        top.Children.Add(number); top.Children.Add(name);

        var model = Combo(CouncilSeats.Models(models, seat.Model), seat.Model, (_, _) => Refresh());
        ComboBox? role = set ? null : Combo([.. CouncilSeats.Roles.Select(r => new CouncilChoice(r, CouncilSeats.Role(r).Label))], seat.Role);
        FrameworkElement what = role ?? (FrameworkElement)Note(CouncilSeats.Role(seat.Role).Label, 14, "Ink");
        if (role == null) what.VerticalAlignment = VerticalAlignment.Center;
        var pair = new Grid { Margin = new Thickness(0, 9, 0, 0) };
        pair.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(150) });
        pair.ColumnDefinitions.Add(new ColumnDefinition());
        void Cell(int column, string caption, FrameworkElement element)
        {
            var text = Note(caption, 12);
            text.Margin = new Thickness(1, 0, 0, 3);
            var cell = new DockPanel { Margin = new Thickness(column == 0 ? 0 : 12, 0, 0, 0) };
            DockPanel.SetDock(text, Dock.Top);
            cell.Children.Add(text); cell.Children.Add(element);
            Grid.SetColumn(cell, column);
            pair.Children.Add(cell);
        }
        Cell(0, "Role", what); Cell(1, "Model", model);

        var words = new TextBox
        {
            Text = seat.Instructions, MaxLength = CouncilSeats.MaxWords, AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 62, MaxHeight = 130,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto, VerticalContentAlignment = VerticalAlignment.Top, Padding = new Thickness(10, 7, 10, 7)
        };
        var box = new StackPanel { Children = { Note("How this seat should work, in your own words", 12), words } };
        var more = new Button { Content = "Add own words", Style = (Style)FindResource("Quiet"), Foreground = ColorOf("Mint"), FontSize = 13, MinHeight = 30, Padding = new Thickness(9, 3, 9, 3) };
        var about = Note("", 13);
        about.VerticalAlignment = VerticalAlignment.Center;
        var line = new DockPanel { Margin = new Thickness(0, 6, 0, 0) };
        DockPanel.SetDock(more, Dock.Right);
        line.Children.Add(more); line.Children.Add(about);
        var trouble = Trouble();
        var card = new Card(seat.Id)
        {
            Number = number, Name = name, Role = role, Model = model, Words = words, WordsBox = box, AddWords = more, Help = about, Trouble = trouble, Remove = remove, Was = seat.Role,
            View = new Border
            {
                Child = new StackPanel { Children = { top, pair, line, box, trouble } }, Background = ColorOf("Panel"), BorderBrush = ColorOf("Subtle"),
                BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(10), Padding = new Thickness(13, 11, 12, 11), Margin = new Thickness(0, 5, 0, 4)
            }
        };
        box.Visibility = seat.Instructions.Length > 0 || seat.Role == "custom" ? Visibility.Visible : Visibility.Collapsed;
        name.TextChanged += (_, _) => Refresh();
        words.TextChanged += (_, _) => Refresh();
        more.Click += (_, _) => { box.Visibility = Visibility.Visible; Refresh(); words.Focus(); };
        if (role != null) role.SelectionChanged += (_, _) =>
        {
            string next = Chosen(role);
            name.Text = CouncilSeats.Renamed(name.Text, card.Was, next, cards.Where(c => c != card).Select(c => c.Name.Text));
            card.Was = next;
            if (next == "custom") box.Visibility = Visibility.Visible;
            Refresh();
        };
        if (remove != null) remove.Click += (_, _) =>
        {
            if (cards.Count < 2) return;
            cards.Remove(card); list.Children.Remove(card.View);
            Refresh();
            add!.Focus();
        };
        cards.Add(card);
        list.Children.Add(card.View);
        return card;
    }

    void Refresh()
    {
        if (cards.Count == 0) return;
        for (int i = 0; i < cards.Count; i++)
        {
            var card = cards[i];
            string who = card.Name.Text.Trim().Length > 0 ? card.Name.Text.Trim() : "seat " + (i + 1);
            card.Number.Text = (i + 1).ToString();
            card.Help.Text = CouncilSeats.Role(card.Was).Help + ".";
            card.AddWords.Visibility = card.WordsBox.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
            Say(card.Trouble, card.Was == "custom" && card.Words.Text.Trim().Length == 0 ? CouncilSeats.NeedsWords
                : CouncilSeats.ModelProblem(models, Chosen(card.Model), style));
            AutomationProperties.SetName(card.Name, "Name of seat " + (i + 1));
            AutomationProperties.SetName(card.Model, "Model of " + who);
            AutomationProperties.SetName(card.Words, "Own words for " + who);
            AutomationProperties.SetName(card.AddWords, "Add own words for " + who);
            if (card.Role != null) AutomationProperties.SetName(card.Role, "Role of " + who);
            if (card.Remove == null) continue;
            card.Remove.Visibility = cards.Count > 1 ? Visibility.Visible : Visibility.Collapsed;
            AutomationProperties.SetName(card.Remove, "Remove " + who);
        }
        var lineup = Lineup;
        count.Text = CouncilSeats.Fixed(style) ? "One for each role" : $"{cards.Count} of {CouncilSeats.Most}";
        if (add != null) add.IsEnabled = cards.Count < CouncilSeats.Most;
        Say(shared, CouncilSeats.SameModel(lineup));
        Say(chairTrouble, CouncilSeats.ModelProblem(models, lineup.Chair, style, true));
        int many = int.Parse(Chosen(atOnce));
        memory.Text = (many == 1 ? CouncilSeats.OneModel : $"Up to {many} models stay in memory together, so seats with different models wait less.") +
            " The model is loaded again when you change this.";
    }

    protected override async void Commit()
    {
        if (saving) return;
        var lineup = Lineup;
        if (CouncilSeats.Problem(lineup) is { Length: > 0 } problem)
        {
            Warn(problem);
            cards.First(c => c.Was == "custom" && c.Words.Text.Trim().Length == 0).Words.Focus();
            return;
        }
        if (!Unsaved) { DialogResult = true; return; }
        saving = true;
        Apply.IsEnabled = Body.IsEnabled = false;
        Status.Foreground = ColorOf("Soft"); Status.Text = "Saving…";
        try
        {
            Result = await save(lineup, Pace, lifetime.Token);
            if (!lifetime.IsCancellationRequested) DialogResult = true;
        }
        catch (Notice reason) { if (!lifetime.IsCancellationRequested) Warn(reason.Message); }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
        finally { saving = false; Apply.IsEnabled = Body.IsEnabled = true; }
    }
}
