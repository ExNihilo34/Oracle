using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace OracleWindows;

// Which council answers in one chat. Nothing changes until the button is pressed.
internal sealed class CouncilSheet : Sheet
{
    internal string Chosen { get; private set; }
    readonly Button? seating;
    readonly string home;
    CouncilSetup setup;

    // edit: opens who sits on the chosen council, and gives back what was saved.
    // home: the machine whose chats are shown here. It answers with its own seats, not with those of this PC.
    internal CouncilSheet(Window owner, CouncilSetup setup, string now, Func<Window, CouncilSetup, string, CouncilSetup>? edit = null, string home = "") : base(owner, "Council", "Use this council", 680)
    {
        Chosen = now; this.setup = setup; this.home = home;
        if (edit != null && home.Length == 0)
        {
            seating = ActionButton("Seats and models…", (_, _) => { this.setup = edit(this, this.setup, Chosen); Fill(); });
            seating.Style = (Style)FindResource("Quiet");
            seating.Foreground = ColorOf("Mint");
            ToolTipService.SetShowOnDisabled(seating, true);
            Actions.Children.Insert(0, seating);
        }
        Fill();
    }

    void Offer()
    {
        if (seating == null) return;
        seating.IsEnabled = setup.Lineups.ContainsKey(Chosen);
        seating.ToolTip = seating.IsEnabled ? "Who sits on this council, and which model each one uses"
            : Chosen == "off" ? "Choose a council first" : CouncilSeats.Newer;
    }

    void Fill()
    {
        Body.Children.Clear();
        Body.Children.Add(Note("Several models work on a reply together before Oracle writes it.", 14, "Ink"));
        if (!setup.On) Body.Children.Add(Note(CouncilStyles.Off, 14, "Warn"));
        foreach (string style in CouncilStyles.All)
        {
            var (label, help) = CouncilStyles.Words(style);
            string seats = home.Length > 0 ? "" : setup.Seats.GetValueOrDefault(style, "");
            var text = new StackPanel();
            foreach (var line in new[] { Note(label, 15, "Ink"), Note(help, 13), seats.Length > 0 ? Note("Seats: " + seats, 13, "Mint") : null })
            {
                if (line == null) continue;
                line.Margin = new Thickness(0);
                text.Children.Add(line);
            }
            var option = new RadioButton
            {
                Style = (Style)FindResource("DestinationChoice"), GroupName = "Council", Tag = style, Content = text, IsChecked = style == Chosen,
                HorizontalContentAlignment = HorizontalAlignment.Stretch, Margin = new Thickness(0, 6, 0, 2)
            };
            AutomationProperties.SetName(option, label + ". " + help + (seats.Length > 0 ? ". Seats: " + seats : ""));
            option.Checked += (_, _) => { Chosen = style; Offer(); };
            Body.Children.Add(option);
        }
        Body.Children.Add(Note(CouncilStyles.Footnote, 13));
        if (home.Length > 0) Body.Children.Add(Note(CouncilSeats.Elsewhere(home), 13));
        Offer();
    }
}

public partial class MainWindow
{
    // What the person opened, by message (and by message and turn). Kept while the app runs, so a
    // reply that ends or a chat opened again shows its council as it was left.
    readonly HashSet<string> openCouncils = [];

    async void ChooseCouncil()
    {
        if (!CanChooseFolders || exiting || toolsState?.Council != true) return;
        var chat = current;
        CouncilSetup setup;
        var read = Begin("Reading the councils…");
        try { setup = await chats.CouncilSettings(read.Token); }
        catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex), true); return; }
        finally { Finish(); }
        if (exiting || chat != current) return;
        SetStatus("Choose who answers in this chat.");
        // A chat that isn't on the service yet starts with the service's choice for new chats.
        string now = chat.Council != "" ? chat.Council : setup.On ? setup.Default : "off";
        var models = (toolsState?.Models ?? []).Select(m => new CouncilModel(m.Id, m.Name, m.Usable)).ToArray();
        var sheet = new CouncilSheet(this, setup, now, (owner, known, style) =>
        {
            var seats = new CouncilSeatsSheet(owner, known, style, models, (lineup, pace, token) => chats.SaveCouncilSeats(known, lineup, pace, token));
            seats.ShowDialog();
            return seats.Result;
        }, toolsState?.Home ?? "");
        if (sheet.ShowDialog() != true || exiting || chat != current || sheet.Chosen == now) return;
        await SaveCouncil(chat, sheet.Chosen);
    }

    internal async Task SaveCouncil(Conversation chat, string style)
    {
        if (chat.ServiceId is not { Length: > 0 } id) chat.Council = style; // Sent when the chat starts.
        else
        {
            var run = Begin("Changing the council…");
            try { chat.Council = await chats.SetCouncil(id, style, run.Token); }
            catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex), true); return; }
            finally { Finish(); }
        }
        var (label, help) = CouncilStyles.Words(style);
        if (chat == current && !exiting) SetStatus($"Council: {label}. {help}.");
    }

    // The council of a reply: one row that says what it does or did, and opens to the work of each seat.
    internal sealed class CouncilView : StackPanel
    {
        sealed class Row(StackPanel panel, Button head, TextBlock title, TextBlock detail, TextBlock chevron, StackPanel text,
            System.Windows.Shapes.Ellipse dot)
        {
            internal readonly StackPanel Panel = panel, Text = text;
            internal readonly Button Head = head;
            internal readonly TextBlock Title = title, Detail = detail, Chevron = chevron;
            internal readonly System.Windows.Shapes.Ellipse Dot = dot;
            internal CouncilTurn? Turn;
            internal string? Drawn;
        }
        readonly MainWindow owner;
        readonly Button toggle;
        readonly TextBlock label, badge, chevron;
        readonly StackPanel body = new() { Margin = new Thickness(10, 6, 4, 4) }, lead = new(), list = new();
        readonly TextBlock foot;
        readonly Dictionary<string, Row> rows = [];
        internal CouncilWork Work { get; private set; }
        internal bool Open => owner.openCouncils.Contains(Work.Id);

        internal CouncilView(MainWindow owner, CouncilWork work)
        {
            this.owner = owner; Work = work;
            Margin = new Thickness(0, 6, 0, 4);
            toggle = new Button
            {
                Style = (Style)owner.FindResource("Quiet"), HorizontalAlignment = HorizontalAlignment.Left, Padding = new Thickness(10, 6, 10, 6),
                HorizontalContentAlignment = HorizontalAlignment.Stretch, MinHeight = 35, Background = owner.B("Side"), BorderBrush = owner.B("Subtle")
            };
            AutomationProperties.SetAutomationId(toggle, "CouncilToggle");
            var strip = new DockPanel();
            strip.Children.Add(chevron = Glyph("\uE70D", "Soft", new Thickness(8, 0, 0, 0)));
            DockPanel.SetDock(chevron, Dock.Right);
            strip.Children.Add(Glyph("\uE902", "Mint", new Thickness(0, 0, 9, 0)));
            strip.Children.Add(badge = Line("", 13, "Soft"));
            DockPanel.SetDock(badge, Dock.Right);
            badge.Margin = new Thickness(10, 0, 0, 0);
            strip.Children.Add(label = Line("", 13, "Ink"));
            label.FontWeight = FontWeights.SemiBold;
            toggle.Content = strip;
            toggle.Click += (_, _) => { Flip(Work.Id); Draw(); };
            Children.Add(toggle);
            body.Children.Add(lead); body.Children.Add(list); body.Children.Add(foot = Line("", 13, "Soft"));
            foot.Margin = new Thickness(0, 7, 0, 2);
            Children.Add(body);
            Draw();
        }

        internal void Show(CouncilWork work) { Work = work; Draw(); }
        void Flip(string key) { if (!owner.openCouncils.Remove(key)) owner.openCouncils.Add(key); }
        TextBlock Line(string text, int size, string tone) => new()
        {
            Text = text, FontSize = size, Foreground = owner.B(tone), TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center
        };
        TextBlock Glyph(string code, string tone, Thickness margin)
        {
            var glyph = Line(code, 13, tone);
            glyph.FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets");
            glyph.Margin = margin;
            return glyph;
        }

        void Draw()
        {
            string style = CouncilStyles.Words(Work.Style).Label;
            label.Text = Work.Label;
            badge.Text = Work.Live || Work.Label.StartsWith(style, StringComparison.Ordinal) ? "" : style;
            badge.Visibility = badge.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
            bool open = Open;
            chevron.Text = open ? "\uE70E" : "\uE70D";
            body.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
            AutomationProperties.SetName(toggle, Work.Label + (badge.Text.Length > 0 ? ", " + badge.Text : "") + ". " + (open ? "Hide" : "Show") + " the council’s work");
            toggle.ToolTip = (open ? "Hide" : "Show") + " the council’s work";
            if (!open) return;

            lead.Children.Clear();
            void Say(string text, string tone, bool strong = false)
            {
                if (text.Length == 0) return;
                var line = Line(text, 14, tone);
                line.Margin = new Thickness(0, 2, 0, 3);
                if (strong) line.FontWeight = FontWeights.SemiBold;
                lead.Children.Add(line);
            }
            Say(Work.Outcome, Work.Outcome.StartsWith("Approved", StringComparison.Ordinal) ? "Mint" : "Warn", true);
            if (Work.Issues.Length > 0) Say("Open issues", "Warn", true);
            foreach (string issue in Work.Issues) Say("•  " + issue, "Ink");
            if (Work.Questions.Length > 0) Say("Questions for you", "Warn", true);
            foreach (string question in Work.Questions) Say("•  " + question, "Ink");

            // Rows stay in place while the seats work, so that focus and an opened answer are kept.
            foreach (string gone in rows.Keys.Except(Work.Turns.Select(t => t.Id)).ToArray())
            {
                list.Children.Remove(rows[gone].Panel);
                rows.Remove(gone);
            }
            for (int i = 0; i < Work.Turns.Length; i++)
            {
                var turn = Work.Turns[i];
                if (!rows.TryGetValue(turn.Id, out var row)) rows[turn.Id] = row = NewRow();
                if (list.Children.IndexOf(row.Panel) != i)
                {
                    list.Children.Remove(row.Panel);
                    list.Children.Insert(Math.Min(i, list.Children.Count), row.Panel);
                }
                row.Turn = turn;
                DrawRow(row);
            }
            foot.Text = Work.Foot;
            foot.Visibility = Work.Foot.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        }

        Row NewRow()
        {
            var dot = new System.Windows.Shapes.Ellipse { Width = 7, Height = 7, Margin = new Thickness(1, 7, 11, 0), VerticalAlignment = VerticalAlignment.Top };
            var title = Line("", 14, "Ink");
            var detail = Line("", 12, "Soft");
            var words = new StackPanel { Children = { title, detail } };
            var mark = Glyph("\uE70D", "Soft", new Thickness(9, 0, 0, 0));
            var strip = new DockPanel();
            DockPanel.SetDock(mark, Dock.Right); DockPanel.SetDock(dot, Dock.Left);
            strip.Children.Add(mark); strip.Children.Add(dot); strip.Children.Add(words);
            var head = new Button
            {
                Style = (Style)owner.FindResource("Quiet"), Content = strip, HorizontalContentAlignment = HorizontalAlignment.Stretch,
                Padding = new Thickness(6, 5, 8, 5), MinHeight = 34
            };
            var text = new StackPanel { Margin = new Thickness(25, 2, 6, 9), Visibility = Visibility.Collapsed };
            var row = new Row(new StackPanel { Children = { head, text } }, head, title, detail, mark, text, dot);
            head.Click += (_, _) => { if (row.Turn is { } turn) { Flip(Work.Id + ":" + turn.Id); DrawRow(row); } };
            return row;
        }

        void DrawRow(Row row)
        {
            var turn = row.Turn!;
            bool readable = turn.Text.Length > 0, open = readable && owner.openCouncils.Contains(Work.Id + ":" + turn.Id);
            row.Title.Text = turn.Title;
            row.Detail.Text = turn.Detail;
            row.Detail.Visibility = turn.Detail.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
            row.Dot.Fill = owner.B(turn.Attention ? "Warn" : turn.Status == "waiting" ? "Edge" : "Mint");
            row.Dot.Opacity = turn.Active ? .55 : 1;
            row.Chevron.Text = open ? "\uE70E" : "\uE70D";
            row.Chevron.Visibility = readable ? Visibility.Visible : Visibility.Hidden;
            row.Head.IsEnabled = readable;
            AutomationProperties.SetName(row.Head, turn.Title + (turn.Detail.Length > 0 ? ". " + turn.Detail : "") + (readable ? open ? ". Hide what it wrote" : ". Show what it wrote" : ""));
            row.Text.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
            if (!open || row.Drawn == turn.Text) return;
            row.Drawn = turn.Text;
            row.Text.Children.Clear();
            owner.AddFormatted(row.Text, turn.Text, new FormatBudget { Links = 0 }); // (A seat’s link was never checked.)
            var copy = owner.Copy(turn.Text);
            copy.HorizontalAlignment = HorizontalAlignment.Left;
            row.Text.Children.Add(copy);
        }
    }
}
