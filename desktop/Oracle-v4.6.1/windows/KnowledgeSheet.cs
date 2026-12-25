using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace OracleWindows;

// What Oracle remembers, has learned, will remind of, and how it behaves. Notes, lessons and
// reminders change at once, as on the other devices. The personality changes with Save.
internal sealed class KnowledgeSheet : Sheet
{
    internal const string Memory = "Memory", Learning = "Learning", Reminders = "Reminders", Personality = "Personality";
    readonly OracleChats? chats;
    readonly string home;
    readonly CancellationTokenSource lifetime = new();
    readonly WrapPanel tabs = new() { Margin = new Thickness(0, 0, 0, 6) };
    readonly StackPanel page = new();
    readonly TextBox words = new()
    {
        MaxLength = Knowledge.MaxPersonality, AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 260, MaxHeight = 330,
        VerticalScrollBarVisibility = ScrollBarVisibility.Auto, VerticalContentAlignment = VerticalAlignment.Top, Padding = new Thickness(12, 10, 12, 10)
    };
    readonly CheckBox use = new() { Content = "Use this personality", Margin = new Thickness(0, 12, 0, 10) };
    OraclePersonality? personality;
    string open;
    bool busy, closed;

    // parts: what this Oracle has. home: the machine whose chats are shown here, or "".
    internal KnowledgeSheet(Window owner, OracleChats? chats, string[] parts, string home, string open) : base(owner, "What Oracle knows", "Save", 760)
    {
        this.chats = chats; this.home = home; this.open = open;
        Width = Math.Min(680, SystemParameters.WorkArea.Width - 30);
        Dismiss.Content = "Close";
        foreach (string part in parts)
        {
            var tab = new Button { Content = part, Style = (Style)FindResource("Quiet"), Tag = part, FontSize = 14, MinHeight = 34, Padding = new Thickness(13, 5, 13, 5), Margin = new Thickness(0, 0, 4, 4) };
            tab.Click += (_, _) => { if (this.open != part) Open(part); };
            tabs.Children.Add(tab);
        }
        AutomationProperties.SetName(tabs, "What to show");
        AutomationProperties.SetName(page, "What Oracle knows");
        AutomationProperties.SetName(words, "Oracle’s personality");
        Body.Children.Add(tabs);
        Body.Children.Add(page);
        words.TextChanged += (_, _) => Enable();
        use.Click += (_, _) => Enable();
        Mark();
        Loaded += (_, _) => { Dismiss.Focus(); Open(this.open); };
        Closing += (_, e) =>
        {
            if (Unsaved && !busy && !Confirm(this, "Discard your changes?", "What you changed in Oracle’s personality will be lost.", "Discard")) { e.Cancel = true; return; }
            closed = true;
            lifetime.Cancel();
        };
    }

    internal bool Unsaved => personality is { } was && home.Length == 0 && DialogResult != true &&
        (Knowledge.Words(words.Text) != Knowledge.Words(was.Text) || (use.IsChecked == true) != was.On);

    void Mark()
    {
        foreach (var tab in tabs.Children.OfType<Button>())
        {
            bool on = tab.Tag as string == open;
            tab.Foreground = ColorOf(on ? "Mint" : "Soft");
            tab.FontWeight = on ? FontWeights.SemiBold : FontWeights.Normal;
            tab.Background = on ? ColorOf("Raised") : Brushes.Transparent;
            AutomationProperties.SetItemStatus(tab, on ? "Shown" : "");
        }
        Apply.Visibility = open == Personality && home.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        Enable();
    }
    void Enable()
    {
        Apply.IsEnabled = Unsaved && !busy;
        page.IsEnabled = !busy;
    }
    void Say(string text) { Status.Foreground = ColorOf("Soft"); Status.Text = text; }

    // One thing at a time. What went wrong is said in this window.
    async Task Run(Func<CancellationToken, Task> work)
    {
        if (busy || closed || chats == null) return;
        busy = true;
        Enable();
        try { await work(lifetime.Token); }
        catch (Notice reason) { if (!closed) Warn(reason.Message); }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
        finally { busy = false; if (!closed) Enable(); }
    }

    async void Open(string part)
    {
        if (busy || closed) return;
        open = part;
        Mark();
        Say("");
        // What was typed there stays until it is saved or given up.
        if (part == Personality && Unsaved) { ShowPersonality(); return; }
        page.Children.Clear();
        page.Children.Add(Note("Loading…"));
        bool shown = false;
        await Run(async token => { await Load(token); shown = true; });
        if (!shown && !closed) page.Children.Clear();
    }

    async Task Load(CancellationToken token)
    {
        switch (open)
        {
            case Memory: Present(await chats!.Memory(token)); break;
            case Learning: Present(await chats!.Lessons(token)); break;
            case Reminders: Present(await chats!.Reminders(token)); break;
            default: Present(await chats!.Personality(token)); break;
        }
    }

    // Does it, says so, and shows how things are now.
    async void Change(string done, Func<CancellationToken, Task> work)
    {
        bool worked = false;
        // The rows are drawn anew. The keyboard stays on the button with the same name, if it is still there.
        string focused = Keyboard() is Button { IsVisible: true } button && page.IsAncestorOf(button) ? NameOf(button) : "";
        await Run(async token =>
        {
            Say("Saving…");
            await work(token);
            worked = true;
        });
        if (closed) return;
        string problem = worked ? "" : Status.Text;
        await Run(async token => { await Load(token); if (closed) return; if (worked) Say(done); else if (problem.Length > 0) Warn(problem); });
        if (closed || Keyboard() is { IsVisible: true }) return;
        if (focused.Length == 0 || Buttons(page).FirstOrDefault(b => NameOf(b) == focused)?.Focus() != true) Dismiss.Focus();
    }
    static string NameOf(Button button) => AutomationProperties.GetName(button) is { Length: > 0 } name ? name : button.Content as string ?? "";
    internal static IEnumerable<Button> Buttons(DependencyObject root) => LogicalTreeHelper.GetChildren(root).OfType<DependencyObject>()
        .SelectMany(child => child is Button button ? [button] : Buttons(child));
    static UIElement? Keyboard() => System.Windows.Input.Keyboard.FocusedElement as UIElement;

    TextBlock Heading(string text)
    {
        var line = Note(text, 15, "Ink");
        line.FontWeight = FontWeights.SemiBold;
        line.Margin = new Thickness(0, 16, 0, 3);
        return line;
    }
    Button Link(string text, Action run)
    {
        var button = ActionButton(text, (_, _) => run());
        button.Style = (Style)FindResource("Quiet");
        button.Foreground = ColorOf("Mint");
        button.Margin = new Thickness(0);
        button.HorizontalAlignment = HorizontalAlignment.Left;
        return button;
    }
    CheckBox Switch(string text, bool on, Action<bool> run)
    {
        var box = new CheckBox { Content = text, IsChecked = on, Margin = new Thickness(0, 10, 0, 0) };
        box.Click += (_, _) => run(box.IsChecked == true);
        return box;
    }
    Border Row(string title, string line, string color, params (string Text, string Name, Action Run)[] tools)
    {
        var row = new DockPanel();
        var buttons = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        foreach (var (text, name, run) in tools)
        {
            bool icon = text.Length == 1;
            var button = new Button
            {
                Style = (Style)FindResource("Quiet"), Content = text, FontSize = icon ? 14 : 13, MinWidth = 34, MinHeight = 32,
                Padding = new Thickness(icon ? 7 : 9, 4, icon ? 7 : 9, 4), Foreground = ColorOf(icon ? "Soft" : "Mint")
            };
            if (icon) { button.FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"); button.ToolTip = name; }
            AutomationProperties.SetName(button, name + ": " + title);
            button.Click += (_, _) => run();
            buttons.Children.Add(button);
        }
        DockPanel.SetDock(buttons, Dock.Right);
        row.Children.Add(buttons);
        var texts = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 8, 0) };
        foreach (var part in new[] { Note(title, 14, "Ink"), line.Length > 0 ? Note(line, 12, color) : null })
        {
            if (part == null) continue;
            part.Margin = new Thickness(0);
            texts.Children.Add(part);
        }
        row.Children.Add(texts);
        return new Border
        {
            Child = row, Background = ColorOf("Panel"), BorderBrush = ColorOf("Subtle"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(10), Padding = new Thickness(13, 8, 7, 8), Margin = new Thickness(0, 4, 0, 3)
        };
    }

    internal void Present(OracleMemory now)
    {
        page.Children.Clear();
        page.Children.Add(Note(Knowledge.MemoryHelp, 13));
        if (home.Length > 0) page.Children.Add(Note(Knowledge.Elsewhere(home, "memory settings"), 13));
        else
        {
            page.Children.Add(Switch("Use memory in every chat", now.On, on => Change(on ? "Memory is on." : "Memory is off. The notes are kept.", token => chats!.SetKnowledge("memory", on, token))));
            if (now.On) page.Children.Add(Switch("Learn from chats by itself", now.Auto, on => Change(on ? "Oracle adds to its memory by itself." : "Oracle remembers only what you ask it to.", token => chats!.SetKnowledge("memoryAuto", on, token))));
        }
        if (!now.On && now.Notes.Length > 0) page.Children.Add(Note(Knowledge.MemoryOff, 13, "Warn"));
        page.Children.Add(Heading(now.Notes.Length == 0 ? "Notes" : $"Notes   ·   {now.Notes.Length}"));
        if (now.Notes.Length == 0) page.Children.Add(Note(Knowledge.MemoryEmpty, 13));
        foreach (var note in now.Notes)
            page.Children.Add(Row(note.Name, Knowledge.Facts(note.Facts), "Soft", ("\uE70F", "Open and edit", () => EditNote(note)), ("\uE74D", "Delete", () => DeleteNote(note))));
        page.Children.Add(Link("Add a note…", () => EditNote(null)));
        if (now.Recent.Length == 0) return;
        page.Children.Add(Heading("Learned lately"));
        foreach (var change in now.Recent)
            page.Children.Add(Note(change.Verb + (change.Subject.Length > 0 ? $" in “{change.Subject}”" : "") + (change.Fact.Length > 0 ? ": " + change.Fact : "") +
                (change.From.Length > 0 ? $"   ·   From “{change.From}”" : ""), 13));
    }

    internal void Present(OracleLessons now)
    {
        page.Children.Clear();
        page.Children.Add(Note(Knowledge.LearningHelp, 13));
        if (home.Length > 0) page.Children.Add(Note(Knowledge.Elsewhere(home, "learning settings"), 13));
        else
        {
            var mode = new ComboBox { ItemsSource = Knowledge.Modes, SelectedItem = Knowledge.Modes.First(m => m.Value == now.Mode), MinHeight = 39, Margin = new Thickness(0, 8, 0, 0) };
            AutomationProperties.SetName(mode, "Learn from your feedback");
            mode.SelectionChanged += (_, _) => { string chosen = ((CouncilChoice)mode.SelectedItem).Value; Change("Saved.", token => chats!.SetKnowledge("selfImprove", chosen, token)); };
            page.Children.Add(mode);
        }
        int on = now.Lessons.Count(l => l.Status == "on");
        page.Children.Add(Heading(on == 0 ? "Lessons" : $"Lessons   ·   follows {on} of at most {now.Most}"));
        if (now.Reviewing) page.Children.Add(Note("Reviewing replies…", 13, "Mint"));
        if (now.Lessons.Length == 0) page.Children.Add(Note(Knowledge.LearningEmpty, 13));
        foreach (var lesson in now.Lessons)
        {
            (string, string, Action) follow = lesson.Status switch
            {
                "proposed" => ("Keep", "Keep", () => Change("Oracle follows this from now on.", token => chats!.FollowLesson(lesson.Id, true, token))),
                "off" => ("Resume", "Resume", () => Change("Oracle follows this again.", token => chats!.FollowLesson(lesson.Id, true, token))),
                _ => ("Pause", "Pause", () => Change("Paused.", token => chats!.FollowLesson(lesson.Id, false, token)))
            };
            page.Children.Add(Row(lesson.Text, Knowledge.Tag(lesson), lesson.Status == "proposed" ? "Mint" : "Soft", follow,
                ("\uE70F", "Edit", () => EditLesson(lesson)), ("\uE74D", lesson.Status == "proposed" ? "Turn down" : "Delete", () => DropLesson(lesson))));
        }
        page.Children.Add(Link("Add a lesson…", () => EditLesson(null)));
        if (now.History.Length == 0 && now.Review.Length == 0) return;
        page.Children.Add(Heading("What changed"));
        if (now.Review.Length > 0) page.Children.Add(Note("Last review: " + now.Review, 13));
        foreach (var change in now.History)
        {
            string line = change.Verb + (change.Why.Length > 0 ? "   ·   " + change.Why : "");
            page.Children.Add(change.Undoable ? Row(change.Text, line, "Soft", ("Undo", "Undo", () => Change("Undone.", token => chats!.UndoLesson(change.Id, token)))) : Row(change.Text, line, "Soft"));
        }
    }

    internal void Present(OracleReminder[] now)
    {
        page.Children.Clear();
        page.Children.Add(Note(Knowledge.RemindersHelp, 13));
        void Group(string title, bool shown, string empty)
        {
            var some = now.Where(r => r.Shown == shown).ToArray();
            if (some.Length == 0 && empty.Length == 0) return;
            page.Children.Add(Heading(title));
            if (some.Length == 0) page.Children.Add(Note(empty, 13));
            foreach (var reminder in some)
                page.Children.Add(Row(reminder.Message, Knowledge.When(reminder.At, DateTimeOffset.Now) + (reminder.Chat.Length > 0 ? $"   ·   From “{reminder.Chat}”" : "") +
                    (reminder.Late ? "   ·   Shown late: Oracle wasn’t running" : ""), "Soft", ("\uE74D", "Delete", () => DropReminder(reminder))));
        }
        Group("Waiting", false, Knowledge.RemindersEmpty);
        Group("Shown in the last week", true, "");
    }

    internal void Present(OraclePersonality now)
    {
        personality = now;
        words.Text = now.Text; words.IsReadOnly = home.Length > 0;
        use.IsChecked = now.On;
        ShowPersonality();
    }
    void ShowPersonality()
    {
        page.Children.Clear();
        page.Children.Add(Note(Knowledge.PersonalityHelp, 13));
        if (home.Length > 0) { page.Children.Add(Note(Knowledge.Elsewhere(home, "personality"), 14, "Warn")); return; }
        page.Children.Add(use);
        page.Children.Add(words);
        page.Children.Add(Link("Use Oracle’s own words", () => { words.Text = personality!.Usual; Say("Choose Save to keep this."); }));
        Enable();
    }

    async void EditNote(MemoryNote? note)
    {
        MemoryNote? now = null;
        if (note != null)
        {
            await Run(async token => now = await chats!.MemoryNote(note.Id, token));
            if (closed || now == null) return;
        }
        var sheet = new KnowledgeTextSheet(this, now == null ? "Add a note" : "Edit note", "Name", now?.Name ?? "", Knowledge.MaxName, "What to remember, one fact per line",
            Knowledge.Shown(now?.Text ?? ""), Knowledge.MaxNote, (name, text, token) => chats!.SaveMemoryNote(now, name, text, token));
        if (sheet.ShowDialog() == true && !closed) Change("Saved. The next reply reads it.", _ => Task.CompletedTask);
    }
    void DeleteNote(MemoryNote note)
    {
        if (Confirm(this, "Delete this note?", $"“{note.Name}” will be forgotten in every chat. This cannot be undone.", "Delete"))
            Change($"“{note.Name}” was deleted.", token => chats!.DeleteMemoryNote(note.Id, token));
    }
    void EditLesson(Lesson? lesson)
    {
        var sheet = new KnowledgeTextSheet(this, lesson == null ? "Add a lesson" : "Edit lesson", "", "", 0, "A rule for how Oracle should answer you", lesson?.Text ?? "", Knowledge.MaxLesson,
            (_, text, token) => lesson == null ? chats!.AddLesson(text, token) : chats!.RewordLesson(lesson.Id, text, token));
        if (sheet.ShowDialog() == true && !closed) Change("Saved. The next reply follows it.", _ => Task.CompletedTask);
    }
    void DropLesson(Lesson lesson)
    {
        bool asked = lesson.Status == "proposed";
        if (Confirm(this, asked ? "Turn this down?" : "Delete this lesson?", $"“{lesson.Text}” " + (asked ? "won’t be followed." : "won’t be followed any more.") + " You can undo this under “What changed”.", asked ? "Turn down" : "Delete"))
            Change(asked ? "Turned down." : "Deleted.", token => chats!.DeleteLesson(lesson.Id, token));
    }
    void DropReminder(OracleReminder reminder)
    {
        if (Confirm(this, "Delete this reminder?", $"“{reminder.Message}”" + (reminder.Shown ? " will be taken off this list." : " won’t be shown."), "Delete"))
            Change("Reminder deleted.", token => chats!.DeleteReminder(reminder.Id, token));
    }

    protected override async void Commit()
    {
        if (open != Personality || !Unsaved || personality == null) return;
        var (before, text, on) = (personality, words.Text, use.IsChecked == true);
        await Run(async token =>
        {
            Say("Saving…");
            var now = await chats!.SavePersonality(before, text, on, token);
            if (closed) return;
            Present(now);
            Say("Saved. The next reply uses it.");
        });
    }
}

// A name and a text, or a text alone. What went wrong with saving is said here, and nothing typed is lost.
internal sealed class KnowledgeTextSheet : Sheet
{
    readonly TextBox? name;
    readonly TextBox text;
    readonly (string Name, string Text) was;
    readonly Func<string, string, CancellationToken, Task> save;
    readonly CancellationTokenSource lifetime = new();
    bool saving, closed;

    internal KnowledgeTextSheet(Window owner, string title, string first, string nameNow, int mostName, string second, string textNow, int most, Func<string, string, CancellationToken, Task> save)
        : base(owner, title, "Save", first.Length > 0 ? 560 : 400)
    {
        this.save = save;
        if (first.Length > 0) Field(first, name = new TextBox { Text = nameNow, MaxLength = mostName });
        Field(second, text = new TextBox
        {
            Text = textNow, MaxLength = most, AcceptsReturn = first.Length > 0, TextWrapping = TextWrapping.Wrap, MaxHeight = 280, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            VerticalContentAlignment = VerticalAlignment.Top, Padding = new Thickness(11, 9, 11, 9)
        });
        text.MinHeight = first.Length > 0 ? 190 : 84;
        was = (nameNow.Trim(), Knowledge.Words(textNow));
        Loaded += (_, _) => { var box = name is { Text.Length: 0 } ? name : text; box.Focus(); box.CaretIndex = box.Text.Length; };
        Closing += (_, e) =>
        {
            if (Unsaved && !saving && !Confirm(this, "Discard your changes?", "What you typed will be lost.", "Discard")) { e.Cancel = true; return; }
            closed = true;
            lifetime.Cancel();
        };
    }
    internal bool Unsaved => DialogResult != true && ((name?.Text.Trim() ?? "") != was.Name || Knowledge.Words(text.Text) != was.Text);

    protected override async void Commit()
    {
        if (saving) return;
        saving = true;
        Apply.IsEnabled = Body.IsEnabled = false;
        Status.Foreground = ColorOf("Soft"); Status.Text = "Saving…";
        bool saved = false;
        try { await save(name?.Text ?? "", text.Text, lifetime.Token); saved = true; }
        catch (Notice reason) { if (!closed) Warn(reason.Message); }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
        if (saved && !closed) DialogResult = true;
        saving = false;
        Apply.IsEnabled = Body.IsEnabled = true;
        if (!saved && !closed) text.Focus();
    }
}

public partial class MainWindow
{
    internal string[] KnowledgeParts => toolsState?.Knows ?? [];
    bool CanShowKnowledge => connected && !Busy && !exiting && KnowledgeParts.Length > 0;
    void ShowKnowledge(string part)
    {
        if (CanShowKnowledge && KnowledgeParts.Contains(part)) new KnowledgeSheet(this, chats, KnowledgeParts, toolsState?.Home ?? "", part).ShowDialog();
    }
}
