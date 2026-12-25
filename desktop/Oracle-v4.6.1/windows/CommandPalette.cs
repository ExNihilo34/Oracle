using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Effects;

namespace OracleWindows;

public partial class MainWindow
{
    private void QuickActions(object? sender, RoutedEventArgs? e)
    {
        if (!loaded || exiting) return;
        var palette = new CommandPalette(this, PaletteActions(), Busy);
        // Close the picker before running a command. Native file pickers and
        // other sheets must belong to the chat, never to a transient window.
        if (palette.ShowDialog() == true && !exiting) palette.Choice?.Run();
    }

    internal List<PaletteAction> PaletteActions()
    {
        var items = new List<PaletteAction>();
        void Add(string title, string icon, string keywords, Action run, Key key = Key.None, bool shift = false) =>
            items.Add(new(title, icon, keywords, run, key, shift));
        void Browse(HistoryScope? scope = null)
        {
            SetPanel(true);
            if (scope.HasValue) { Scope.SelectedIndex = (int)scope.Value; Filter.Clear(); }
            Filter.Focus(); Filter.SelectAll();
        }
        void Page(string title, string icon, string section, string keywords, Key key = Key.None) =>
            Add(title, icon, "workspace " + keywords, () => Navigate(section), key);

        // Use a small explicit list of commands. A search cannot issue a prompt,
        // retry an answer, remove history, or start a model in the background.
        bool writable = !current.Earlier && !current.Archived;
        // Bind the command to this request. A replacement while the palette is
        // open requires a fresh review. This action never submits a decision.
        if (PendingApproval is { } question && ReviewRequest.IsEnabled && ApprovalBar.Visibility == Visibility.Visible)
            Add("Review tool request…", "\uEA18", "permission waiting approval program folder", () =>
            {
                if (question == PendingApproval) ReviewWaiting(null, null);
                else SetStatus("This request changed. Check the latest reply.", true);
            }, Key.Y, true);
        if (PermissionsAvailable && !changingMode)
            Add($"Permissions: {PermissionChoice.Name(PermissionMode)}…", "\uEA18", "permission approve automatically ask auto bypass mode always", () => ChoosePermissions(null, null), Key.A, true);
        if (MicButton.IsEnabled && MicButton.Visibility == Visibility.Visible)
            Add("Speak instead of typing", "\uE720", "voice dictate microphone dictation prompt", () => Dictate(null, null), Key.D, true);
        if (TalkButton.IsEnabled && TalkButton.Visibility == Visibility.Visible)
            Add("Talk with Oracle", "\uE8BD", "voice conversation speak listen aloud", () => StartTalk(null, null), Key.T, true);
        if (CanChooseFolders && toolsState?.Levels is { Length: > 0 })
            Add("Thinking level…", "\uE945", "effort reasoning think harder faster off low medium high", ChooseThinking);
        if (CanChooseFolders && toolsState?.Council == true)
            Add("Council for this chat…", "\uE902", "several models together merge review debate route triumvirate magi seats vote", ChooseCouncil);
        if (CanShowArtifacts)
            Add("Documents Oracle wrote…", "\uE8A5", "artifacts library pages programs files versions save download made", ShowArtifacts);
        if (CanShowKnowledge)
            foreach (var (part, title, icon, keywords) in new[]
            {
                (KnowledgeSheet.Memory, "What Oracle remembers…", "\uE8F1", "memory notes facts know about me forget"),
                (KnowledgeSheet.Learning, "What Oracle has learned…", "\uEA80", "learning lessons feedback thumbs rules"),
                (KnowledgeSheet.Reminders, "Reminders…", "\uE787", "remind me due alarm calendar"),
                (KnowledgeSheet.Personality, "Oracle’s personality…", "\uE77B", "system prompt behave tone instructions character")
            })
                if (KnowledgeParts.Contains(part)) Add(title, icon, keywords, () => ShowKnowledge(part));
        if (CanManageDevices)
        {
            Add("Phones and other devices…", "\uE8EA", "iphone ipad android pair code qr connect remote access tailscale wifi paired", ShowDevices);
            if (toolsState?.Commands == true) Add("Running programs…", "\uE756", "server started stop process background commands", ShowPrograms);
        }
        if (CanGetModels) Add("Get models…", "\uE896", "download delete remove gguf hugging face recommended catalog new model disk space", ShowModelStore);
        if (current.ProjectId != "" && !Busy && connected)
            Add("Project files and instructions…", "\uE8A5", "add upload document pdf knowledge edit prompt rename", () => ManageProject(current.ProjectId));
        if (CanChooseFolders)
            Add("Folders for this chat…", "\uE8B7", "share files directory access read edit work", ChooseFolders);
        if (MayOpen) Add("New chat", "\uE710", "new conversation saved start", () => NewChat(null, null), Key.N);
        if (!Busy)
        {
            Add("Local model speed…", "\uE945", "benchmark eco standard fast turbo adaptive performance",
                async () => await ChooseSpeed());
            Add("Local models", "\uE950", "library gguf offline load engine on this pc vision", () => Library(null, null), Key.M);
        }
        if (MayOpen)
        {
            Page("New Oracle chat", "\uE8BD", "service", "saved shared service paired project library");
            Page("New direct chat", "\uE896", "local", "local server connection model on this pc");
            if (!current.Temporary)
                Add("Temporary chat", "\uE72E", "private incognito unsaved no history", () => BeginTemporary(null, null), Key.N, true);
            Add("Models and tools", "\uE8A7", "workspace oracle service web screen", () => Navigate("tools"), Key.O, true);
        }
        Add("Find a conversation", "\uE721", "search chat history sidebar", () => Browse(), Key.K);
        Add("Session monitor", "\uE9D9", "cpu ram performance memory usage activity status", () => MonitorSession(null, null), Key.J);
        Add(focusMode ? "Leave focus mode" : "Enter focus mode", focusMode ? "\uE73F" : "\uE740",
            "full screen reading distraction free", () => ToggleFocus(null, null), Key.F11);
        if (!Busy)
        {
            if (current.Turns.Count != 0)
                Add("Find in this chat", "\uE773", "search message text conversation", FindInChat, Key.F);
            if (writable)
            {
                Add("Attach a photo…", "\uEB9F", "picture image png jpg vision file", () => Attach(null, null), Key.O);
                Add("Insert text from file…", "\uE8A5", "open import document notes markdown", InsertFile, Key.I, true);
            }
            Add("Settings", "\uE713", "direct connection preferences port privacy web reading font size", () => Settings(null, null), Key.OemComma);
        }
        if (!Busy && !current.Temporary && current.Turns.Count != 0)
        {
            if (writable)
            {
                Add("Rename chat…", "\uE8AC", "edit conversation title", () => RenameChat(null, null), Key.F2);
                Add(current.Pinned ? "Unpin this chat" : "Pin this chat", "\uE718", "favorite top", () => PinChat(null, null));
            }
            Add("Branch conversation", "\uE8A7", "continue copy fork duplicate chat", () => Branch(current.Turns.Count - 1));
            Add("Export chat as text…", "\uE74E", "save transcript txt file", ExportChat, Key.S, true);
            if (current.Archived && !current.Earlier)
                Add("Restore this chat", "\uE7A7", "unarchive conversation", ToggleArchive);
        }
        Add("Show general chats", "\uE8BD", "history recent conversations outside projects", () => Browse(HistoryScope.Chats));
        Add("Show all chats", "\uE8BD", "history including project conversations", () => Browse(HistoryScope.All));
        Add("Show replies in progress", "\uE823", "active pending approval tools waiting", () => Browse(HistoryScope.InProgress));
        Add("Show pinned chats", "\uE718", "history favorites", () => Browse(HistoryScope.Pinned));
        Add("Show archived chats", "\uE7B8", "history archive", () => Browse(HistoryScope.Archive));
        Add("Show earlier chats", "\uE81C", "history old previous v1", () => Browse(HistoryScope.Earlier));
        Add(SideBar.Visibility == Visibility.Visible ? "Hide sidebar" : "Show sidebar", "\uE700", "toggle history panel", () => Sidebar(null, null), Key.B);
        if (!Busy)
        {
            Add("Increase text size", "\uE8A3", "zoom in larger font reading", () => AdjustReading(1), Key.OemPlus);
            Add("Decrease text size", "\uE71F", "zoom out smaller font reading", () => AdjustReading(-1), Key.OemMinus);
            Add("Reset text size", "\uE8D2", "zoom default font reading", () => AdjustReading(0), Key.D0);
            if (writable) Add("Focus message box", "\uE70F", "draft input composer type", () =>
            {
                if (compact) SetPanel(false);
                Draft.Focus();
            }, Key.D1);
            Add("Refresh models", "\uE72C", "reload reconnect server list", () => Reload(null, null), Key.F5);
            if (api.Java && !UsingService)
                Add("Java machines", "\uE772", "paired helpers devices network", () => Machines(null, null), Key.D8);
        }
        if (MayOpen)
        {
            Page("Projects", "\uE8B7", "projects", "folders");
            Page("Machines", "\uE772", "machines", "delphi mac mini macbook pc paired devices add pair server ctrl+8", Key.D);
        }
        Page("Parallel search", "\uE774", "search", "web internet");
        Add("Help and shortcuts", "\uE897", "keyboard guide tips support", Help, Key.F1);
        return items;
    }
}

internal sealed record PaletteAction(string Title, string Icon, string Keywords, Action Run, Key Key, bool Shift)
{
    internal ModifierKeys Modifiers => Key is Key.F1 or Key.F2 or Key.F5 or Key.F11 or Key.None ? ModifierKeys.None :
        Shift ? ModifierKeys.Control | ModifierKeys.Shift : ModifierKeys.Control;
    internal string Shortcut => Key switch
    {
        Key.None => "",
        Key.OemComma => "Ctrl+,",
        Key.OemPlus => "Ctrl++",
        Key.OemMinus => "Ctrl+-",
        Key.D0 => "Ctrl+0",
        Key.D1 => "Ctrl+1",
        Key.D8 => "Ctrl+8",
        _ => (Modifiers == ModifierKeys.None ? "" : Shift ? "Ctrl+Shift+" : "Ctrl+") + Key
    };
}

internal sealed class CommandPalette : Window
{
    readonly record struct Row(PaletteAction Action, Button Button);
    readonly List<Row> all = [];
    readonly StackPanel rows = new();
    readonly ScrollViewer scroll = new() { Focusable = false, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
        HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled };
    readonly TextBlock prompt, count, empty;
    readonly Button dismiss;
    readonly Brush selected, edge;
    static readonly FontFamily Icons = new("Segoe Fluent Icons, Segoe MDL2 Assets");
    internal readonly TextBox Query = new()
    {
        Background = Brushes.Transparent, BorderThickness = new Thickness(0),
        VerticalContentAlignment = VerticalAlignment.Center, FontSize = 18,
        Padding = new Thickness(0), MaxLength = 120, IsUndoEnabled = false
    };
    internal PaletteAction? Choice { get; private set; }
    internal PaletteAction? Highlighted => index < 0 ? null : ((Button)rows.Children[index]).Tag as PaletteAction;
    internal int Count => rows.Children.Count;
    int index = -1;
    Brush Paint(string name) => (Brush)FindResource(name);
    TextBlock Label(string text, double size, string color = "Soft") => new()
    {
        Text = text, FontSize = size, Foreground = Paint(color), TextTrimming = TextTrimming.CharacterEllipsis,
        VerticalAlignment = VerticalAlignment.Center
    };
    TextBlock Glyph(string icon, double size)
    {
        var glyph = Label(icon, size, "Mint");
        glyph.FontFamily = Icons; glyph.HorizontalAlignment = HorizontalAlignment.Center;
        return glyph;
    }

    internal CommandPalette(Window owner, IReadOnlyList<PaletteAction> commands, bool busy = false)
    {
        Title = "Quick actions – Oracle";
        Style = (Style)FindResource("Glass");
        if (owner.IsLoaded) Owner = owner;
        WindowStyle = WindowStyle.None; ResizeMode = ResizeMode.NoResize;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        ShowInTaskbar = false; AllowsTransparency = true; Background = Brushes.Transparent;
        Width = Math.Min(650, SystemParameters.WorkArea.Width - 12);
        Height = Math.Min(568, SystemParameters.WorkArea.Height - 12);
        selected = Paint("Raised"); edge = Paint("InputEdge");
        var layout = new DockPanel();
        var card = new Border
        {
            Background = Paint("Pane"), BorderBrush = edge, BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(22), Margin = new Thickness(22), Child = layout
        };
        var surface = new Grid();
        if (!SystemParameters.HighContrast)
            surface.Children.Add(new Border
            {
                Background = Paint("Base"), Margin = card.Margin, CornerRadius = card.CornerRadius,
                Effect = new DropShadowEffect { Direction = 270, ShadowDepth = 5, BlurRadius = 20, Opacity = .55 }
            });
        surface.Children.Add(card);
        Content = surface;
        var header = new DockPanel { Margin = new Thickness(20, 12, 15, 12), MinHeight = 38 };
        var search = Glyph("\uE721", 19);
        search.Margin = new Thickness(1, 0, 15, 0);
        header.Children.Add(search);
        dismiss = new Button
        {
            Content = "Esc", FontSize = 12, Padding = new Thickness(10, 3, 10, 3), MinHeight = 28,
            VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(12, 0, 0, 0),
            Foreground = Paint("Soft"), IsCancel = true, ToolTip = "Close quick actions"
        };
        AutomationProperties.SetName(dismiss, "Close quick actions");
        DockPanel.SetDock(dismiss, Dock.Right); header.Children.Add(dismiss);
        var field = new Grid();
        prompt = Label("Search actions or shortcuts", 18); prompt.IsHitTestVisible = false;
        field.Children.Add(prompt); field.Children.Add(Query); header.Children.Add(field);
        AutomationProperties.SetName(Query, "Search quick actions");
        AutomationProperties.SetHelpText(Query, "Use the arrow keys to select an action. Enter opens it. Escape closes the palette.");
        var top = new Border { Child = header, BorderBrush = Paint("Subtle"), BorderThickness = new Thickness(0, 0, 0, 1) };
        DockPanel.SetDock(top, Dock.Top); layout.Children.Add(top);

        var footer = new DockPanel { Margin = new Thickness(19, 12, 19, 12) };
        count = Label("", 12);
        DockPanel.SetDock(count, Dock.Right); footer.Children.Add(count);
        footer.Children.Add(Label("↑ ↓   Navigate        Enter   Open", 12));
        var bottom = new Border { Child = footer, BorderBrush = Paint("Subtle"), BorderThickness = new Thickness(0, 1, 0, 0) };
        DockPanel.SetDock(bottom, Dock.Bottom); layout.Children.Add(bottom);
        var section = Label(busy ? "Available while working" : "Quick actions", 13, "Mint");
        section.FontWeight = FontWeights.SemiBold; section.Margin = new Thickness(21, 12, 20, 8);
        DockPanel.SetDock(section, Dock.Top); layout.Children.Add(section);
        empty = Label("No matches. Try “models” or “history”.", 15);
        empty.HorizontalAlignment = HorizontalAlignment.Center;
        scroll.Content = rows;
        var results = new Grid { Margin = new Thickness(10, 0, 10, 9) };
        results.Children.Add(scroll); results.Children.Add(empty); layout.Children.Add(results);
        KeyboardNavigation.SetTabIndex(Query, 0);
        foreach (var item in commands) all.Add(CreateRow(item));
        Query.TextChanged += (_, _) => Filter();
        PreviewKeyDown += OnKey;
        Loaded += (_, _) => Query.Focus();
        Filter();
    }

    Row CreateRow(PaletteAction action)
    {
        var line = new DockPanel();
        var icon = new Border
        {
            Child = Glyph(action.Icon, 16), Background = Paint("Panel"), Width = 31, Height = 31,
            CornerRadius = new CornerRadius(9), Margin = new Thickness(0, 0, 13, 0)
        };
        line.Children.Add(icon);
        if (action.Shortcut.Length > 0)
        {
            var keys = Label(action.Shortcut, 12);
            keys.Margin = new Thickness(14, 0, 3, 0);
            DockPanel.SetDock(keys, Dock.Right); line.Children.Add(keys);
        }
        line.Children.Add(Label(action.Title, 15, "Ink"));
        var button = new Button
        {
            Style = (Style)FindResource("Quiet"), Content = line, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            Padding = new Thickness(10, 5, 10, 5), Height = 44, Margin = new Thickness(0, 1, 3, 1),
            Focusable = false, IsTabStop = false
        };
        AutomationProperties.SetName(button, action.Title);
        AutomationProperties.SetAcceleratorKey(button, action.Shortcut);
        button.Click += (_, _) => Choose(action);
        button.Tag = action;
        return new Row(action, button);
    }

    // Rank exact shortcuts and action names before keyword matches. Only
    // these fixed strings are searched; the draft and history are never read.
    void Filter()
    {
        prompt.Visibility = Query.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        string input = Query.Text.Trim();
        string[] terms = input.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
        const StringComparison ignore = StringComparison.OrdinalIgnoreCase;
        int Rank(PaletteAction item)
        {
            if (terms.Length == 0 || item.Shortcut.Equals(input, ignore) || item.Title.Equals(input, ignore)) return 0;
            if (item.Title.StartsWith(input, ignore)) return 1;
            if (terms.All(term => item.Title.Contains(term, ignore))) return 2;
            string searchable = $"{item.Title} {item.Keywords} {item.Shortcut}";
            return terms.All(term => searchable.Contains(term, ignore)) ? 3 : 4;
        }
        Highlight(-1);
        rows.Children.Clear();
        foreach (var match in all.Select(row => (row, score: Rank(row.Action))).Where(m => m.score < 4).OrderBy(m => m.score))
            rows.Children.Add(match.row.Button);
        empty.Visibility = Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        count.Text = Count == 1 ? "1 action" : $"{Count} actions";
        scroll.ScrollToTop();
        if (Count > 0) Highlight(0);
    }

    void Highlight(int next)
    {
        if (index >= 0)
        {
            var old = (Button)rows.Children[index];
            old.ClearValue(BackgroundProperty); old.ClearValue(BorderBrushProperty);
        }
        index = next;
        if (index < 0) return;
        var active = (Button)rows.Children[index];
        active.Background = selected; active.BorderBrush = edge;
        if (IsLoaded)
        {
            active.BringIntoView();
            var peer = UIElementAutomationPeer.FromElement(Query);
            peer?.RaiseNotificationEvent(AutomationNotificationKind.Other, AutomationNotificationProcessing.MostRecent,
                $"{Highlighted!.Title}, {index + 1} of {Count}", "OracleQuickActions");
        }
    }

    internal void Move(int delta)
    {
        if (Count == 0) return;
        int next = index + delta;
        Highlight(Math.Abs(delta) == 1 ? (next + Count) % Count : Math.Clamp(next, 0, Count - 1));
    }
    void Choose(PaletteAction action)
    {
        if (!IsVisible || Choice != null) return;
        Choice = action;
        DialogResult = true;
    }
    void OnKey(object sender, KeyEventArgs e)
    {
        var modifiers = Keyboard.Modifiers;
        if (e.Key == Key.Escape || e.Key == Key.P && modifiers == (ModifierKeys.Control | ModifierKeys.Shift))
        {
            e.Handled = true; Close(); return;
        }
        if (modifiers == ModifierKeys.None)
        {
            if (e.Key == Key.Enter && !dismiss.IsKeyboardFocused)
            {
                e.Handled = true;
                if (!e.IsRepeat && Highlighted is { } item) Choose(item);
                return;
            }
            int page = Math.Max(1, (int)(scroll.ViewportHeight / 46));
            int delta = e.Key switch { Key.Down => 1, Key.Up => -1, Key.PageDown => page, Key.PageUp => -page, _ => 0 };
            if (delta != 0) { e.Handled = true; Query.Focus(); Move(delta); return; }
        }
        if (e.Key == Key.None || e.IsRepeat) return;
        Key key = e.Key switch { Key.Add => Key.OemPlus, Key.Subtract => Key.OemMinus, Key.NumPad0 => Key.D0, _ => e.Key };
        if (key == Key.OemPlus && modifiers == (ModifierKeys.Control | ModifierKeys.Shift)) modifiers = ModifierKeys.Control;
        foreach (var row in all)
            if (row.Action.Key == key && row.Action.Modifiers == modifiers)
            {
                e.Handled = true; Choose(row.Action); return;
            }
    }
}
