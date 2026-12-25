using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;
using Microsoft.Win32;

namespace OracleWindows;

public partial class MainWindow
{
    readonly DispatcherTimer filterDelay = new() { Interval = TimeSpan.FromMilliseconds(135) };
    bool compact, wideSidebar = true, loadingEarlier, earlierChecked;
    HistoryScope CurrentScope => (HistoryScope)Math.Max(0, Scope.SelectedIndex);

    void ConfigureHistory()
    {
        Scope.ItemsSource = new[] { "General chats", "All chats", "Pinned", "Archive", "Earlier chats", "In progress" };
        Scope.SelectedIndex = 0;
        filterDelay.Tick += (_, _) => RunHistorySearch();
        Surface.PreviewMouseWheel += (_, e) =>
        {
            if (compact && Scrim.Visibility == Visibility.Visible && !SideBar.IsMouseOver) e.Handled = true;
        };
    }
    void Responsive(object sender, SizeChangedEventArgs e)
    {
        bool narrow = e.NewSize.Width < 872;
        if (narrow != compact) { compact = narrow; SetPanel(!focusMode && !compact && wideSidebar); }
        bool small = e.NewSize.Height < 645;
        SmallTools.Visibility = small ? Visibility.Visible : Visibility.Collapsed;
        FullTools.Visibility = small ? Visibility.Collapsed : Visibility.Visible;
        Symbol.Height = small ? 94 : Math.Clamp(e.NewSize.Height * .269, 158, 270);
        ArrangeProjects(e.NewSize.Height);
        GroupWelcome();
        Welcome.FontSize = e.NewSize.Width < 600 ? 29 : small ? 33 : e.NewSize.Height >= 920 ? 47 : 41;
        Draft.MaxHeight = small ? 80 : 145;
        Draft.MinHeight = small ? 37 : 55;
        Starters.Margin = new Thickness(0, small ? 11 : 20, 0, 0);
        foreach (Button prompt in Starters.Children)
            prompt.Padding = new Thickness(e.NewSize.Width < 560 ? 9 : 14, 8, e.NewSize.Width < 560 ? 9 : 14, 8);
        ArrangeTopBar();
        if (loaded) UpdateActions();
    }
    void GroupWelcome()
    {
        WelcomeSpace.Height = current.Turns.Count == 0 ? Math.Clamp((Surface.ActualHeight - 800) * .45, 0, 420) : 0;
    }
    // The composer can shrink independently of the window when its sidebar opens.
    // On the narrowest cards the route gets its own line below the model name.
    void ComposerResized(object sender, SizeChangedEventArgs e)
    {
        if (!e.WidthChanged) return;
        double width = e.NewSize.Width;
        bool stacked = width < 550;
        Working.Width = stacked ? 24 : 38;
        Working.Margin = stacked ? new Thickness(0, 0, 4, 0) : new Thickness(2, 0, 7, 0);
        Web.Margin = stacked ? new Thickness(4, 0, 5, 0) : new Thickness(8, 0, 12, 0);
        PermissionButton.Margin = new Thickness(0, 0, stacked ? 4 : 8, 0);
        ModeBadge.Margin = new Thickness(0, 0, stacked ? 5 : 9, 0);
        Web.Content = WebCaption(width);
        PermissionLabel.Visibility = width >= 520 ? Visibility.Visible : Visibility.Collapsed;
        ModelPicker.Height = stacked ? 46 : 40;
        ModeBadge.Padding = stacked ? new Thickness(4, 1, 4, 1) : new Thickness(6, 3, 6, 3);
        Grid.SetRow(ModeBadge, stacked ? 1 : 0);
        Grid.SetRow(DestinationGroup, stacked ? 1 : 0);
        Grid.SetColumn(DestinationGroup, stacked ? 1 : 2);
        Grid.SetColumn(ModelTitle, stacked ? 0 : 1);
        Grid.SetColumnSpan(ModelTitle, stacked ? 3 : 1);
        RouteDivider.Visibility = stacked ? Visibility.Collapsed : Visibility.Visible;
        ReplyDestination.MaxWidth = width >= 740 ? 118 : 90;
        FitVoice(width);
    }

    string WebPurpose => UsingService ? "Web for this reply" : "Web in replies";
    string WebCaption(double width) => width >= 720 ? WebPurpose : "Web";

    void SetPanel(bool open)
    {
        if (focusMode && open) ToggleFocus(null, null);
        if (!compact && !focusMode) wideSidebar = open;
        Grid.SetColumnSpan(SideBar, compact ? 2 : 1);
        SideBar.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
        ClosePanel.Visibility = compact ? Visibility.Visible : Visibility.Collapsed;
        Scrim.Visibility = compact && open ? Visibility.Visible : Visibility.Collapsed;
        Pages.IsEnabled = Stage.IsEnabled = !compact || !open;
        if (compact && open) NewButton.Focus();
    }
    void FocusContent()
    {
        if (!OnPage) Draft.Focus();
        else Pages.MoveFocus(new TraversalRequest(FocusNavigationDirection.First));
    }
    void DismissSidebar(object sender, MouseButtonEventArgs e) { SetPanel(false); FocusContent(); }
    void Sidebar(object? sender, RoutedEventArgs? e)
    {
        SetPanel(SideBar.Visibility != Visibility.Visible);
        if (SideBar.Visibility == Visibility.Collapsed) FocusContent();
    }
    void ToggleActiveReplies(object sender, RoutedEventArgs e)
    {
        Filter.Clear();
        Scope.SelectedIndex = (int)(CurrentScope == HistoryScope.InProgress ? HistoryScope.Chats : HistoryScope.InProgress);
        Scope.Focus();
    }

    void ShowActiveReplies()
    {
        ShowAsking();
        // (The reply this window is waiting for is on the screen already.)
        int count = summaries.Count(row => row.Generating && !(Busy && row.Id == current.ServiceId));
        int asking = summaries.Count(row => row.Asking && !(Busy && row.Id == current.ServiceId));
        bool open = CurrentScope == HistoryScope.InProgress;
        ActiveReplies.Visibility = open || count > 0 && Filter.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        ActiveReplyLabel.Text = open ? "Back to General chats" : asking == 1 ? "1 reply needs your answer" : asking > 0 ? $"{asking:N0} replies need your answer" : count == 1 ? "1 reply in progress" : $"{count:N0} replies in progress";
        ActiveReplies.ToolTip = open ? "Return to General chats" : "Find active replies across projects and general chats. Those that wait for your answer say so.";
        ActiveReplyLabel.Foreground = B(!open && asking > 0 ? "Warn" : "Mint");
        System.Windows.Automation.AutomationProperties.SetName(ActiveReplies, ActiveReplyLabel.Text);
    }

    void FilterChanged(object sender, TextChangedEventArgs e)
    {
        if (!loaded) return;
        CancelHistorySearch();
        ArrangeProjects(Surface.ActualHeight);
        ClearHistoryFilter.Visibility = Filter.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        FindHint.Visibility = Filter.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        filterDelay.Stop();
        if (Filter.Text.Trim().Length == 0) RenderHistory();
        else
        {
            filterDelay.Start();
            ShowHistorySearchState();
        }
    }
    async void ScopeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!loaded) return;
        CancelHistorySearch();
        RunHistorySearch();
        if (CurrentScope == HistoryScope.InProgress && !Busy && !loadingIndex)
            await RefreshIndex(quiet: true);
        if (CurrentScope != HistoryScope.Earlier || earlierChecked || loadingEarlier || history.Any(c => c.Earlier)) return;
        loadingEarlier = true;
        EmptyHistory.Text = "Opening earlier chats…";
        try
        {
            int previous = db.Unreadable;
            var saved = await Task.Run(db.Previous);
            if (exiting) return;
            history.AddRange(saved); earlierChecked = true;
            RenderHistory();
            if (previous != db.Unreadable) SetStatus("Some earlier files could not be read. The originals are unchanged.", true);
        }
        catch { SetStatus("Earlier chats couldn’t open. Your Oracle 4 history is still available.", true); }
        finally { loadingEarlier = false; }
    }
    void HistoryClick(object sender, RoutedEventArgs e)
    {
        if (displayedFilter != Filter.Text.Trim()) { RunHistorySearch(); return; }
        if (sender is FrameworkElement { DataContext: HistoryRow row }) OpenRow(row.Chat);
    }
    internal void OpenFirstMatch()
    {
        // Enter can arrive before the filter's debounce interval has elapsed.
        if (filterDelay.IsEnabled) RunHistorySearch();
        if (History.Items.Count == 0)
        {
            if (finding != null) return; // The sidebar already announces pending searches.
            SetStatus(loadingEarlier ? "Opening earlier chats…" : "No matching chat. Try a different search.");
            return;
        }
        if (History.Items[0] is HistoryRow row) OpenRow(row.Chat);
    }
    void RenderHistory()
    {
        // Painting new project or library data must not consume a pending search.
        bool global = CurrentScope is HistoryScope.Chats or HistoryScope.All;
        SearchHint.Text = global ? "Search all chats" : CurrentScope switch
        {
            HistoryScope.InProgress => "Search active chats",
            HistoryScope.Archive => "Search archive",
            HistoryScope.Earlier => "Search earlier chats",
            _ => "Search pinned chats"
        };
        Scope.ToolTip = CurrentScope == HistoryScope.Chats ? "Project chats stay in Projects. Search includes all chats." : null;
        var rows = ConversationTools.Rows(history.Concat(shared.Values), CurrentScope, Filter.Text, current.Id, hits);
        bool preserve = displayedFilter == Filter.Text.Trim() && displayedScope == CurrentScope;
        displayedScope = CurrentScope;
        displayedFilter = Filter.Text.Trim();
        var scroller = preserve ? HistoryScroller(History) : null;
        double offset = scroller?.VerticalOffset ?? 0;
        var selected = preserve ? History.SelectedItem as HistoryRow : null;
        History.ItemsSource = rows;
        if (selected != null) History.SelectedItem = rows.Find(row => row.Chat.Id == selected.Chat.Id);
        if (scroller != null && offset > 0) scroller.ScrollToVerticalOffset(offset);
        ChatCount.Text = rows.Count.ToString("N0");
        EmptyHistory.Visibility = rows.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        EmptyHistory.Text = Filter.Text.Trim().Length != 0 ? "No matches in this collection." : CurrentScope switch
        {
            HistoryScope.Chats when projects.Length > 0 => "Project conversations live in Projects. Choose All chats to see everything together.",
            HistoryScope.InProgress => connected ? "No replies in progress. Press F5 to check again." : "Reconnect with F5 to check active replies.",
            HistoryScope.Pinned => "Pin a chat to keep it within reach.",
            HistoryScope.Archive => "Archived chats appear here. You can restore them at any time.",
            HistoryScope.Earlier => "No earlier chats on this PC.",
            _ => "Your saved chats will appear here."
        };
        ShowHistorySearchState();
        ShowActiveReplies();
    }
    HistoryScope displayedScope;
    static ScrollViewer? HistoryScroller(DependencyObject element)
    {
        if (element is ScrollViewer viewer) return viewer;
        for (int i = 0; i < System.Windows.Media.VisualTreeHelper.GetChildrenCount(element); i++)
            if (HistoryScroller(System.Windows.Media.VisualTreeHelper.GetChild(element, i)) is { } found) return found;
        return null;
    }
    void UpdateActions()
    {
        bool saved = current.Turns.Count != 0;
        bool writable = saved && !current.Earlier && !current.Archived;
        bool room = !focusMode && Stage.ActualWidth >= 725;
        TempAction.Visibility = !saved && room ? Visibility.Visible : Visibility.Collapsed;
        TempAction.IsEnabled = !Busy;
        TempAction.Content = current.Temporary ? "Saved chat" : "Temporary";
        TempAction.ToolTip = current.Temporary ? "Leave temporary chat" : "Start a chat without saving to local history";
        Rename.Visibility = writable && room && !current.Temporary ? Visibility.Visible : Visibility.Collapsed;
        Pin.Visibility = Rename.Visibility;
        Pin.IsEnabled = Rename.IsEnabled = !Busy;
        Pin.ToolTip = current.Pinned ? "Unpin chat" : "Pin chat";
        System.Windows.Automation.AutomationProperties.SetName(Pin, (string)Pin.ToolTip);
        Pin.Foreground = B(current.Pinned ? "Mint" : "Soft");
        Retry.Visibility = !UsingService && !focusMode && writable && current.Turns.Any(t => t.Role == "user") ? Visibility.Visible : Visibility.Collapsed;
        Retry.IsEnabled = Selected != null && !Busy;
        ContinueHere.Visibility = saved && !writable ? Visibility.Visible : Visibility.Collapsed;
        ContinueHere.Content = current.Archived ? "Restore chat" : "Continue in a new chat";
        ContinueHere.IsEnabled = !Busy;
        ComposeArea.Visibility = ContinueHere.Visibility == Visibility.Visible ? Visibility.Collapsed : Visibility.Visible;
        InstalledCount.Text = library.Files.Count > 0 ? library.Files.Count + (library.Truncated ? "+" : "") : "Ctrl M";
    }
    void ShowActions(object? sender, RoutedEventArgs? e)
    {
        if (!loaded) return;
        var menu = ChatCommands();
        menu.IsOpen = true;
    }
    internal ContextMenu ChatCommands()
    {
        var menu = new ContextMenu
        {
            Style = (Style)FindResource("Commands"),
            PlacementTarget = Actions,
            Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom,
            Background = B("Panel"),
            Foreground = B("Ink"),
            BorderBrush = B("Edge"),
            MinWidth = 218,
            Padding = new Thickness(5)
        };
        void Item(string title, Action run, string shortcut = "", bool enabled = true)
        {
            var entry = new MenuItem { Header = title, InputGestureText = shortcut, IsEnabled = enabled, Padding = new Thickness(7, 6, 15, 6) };
            string icon = title switch
            {
                "New chat" => "\uE710", "Find in chat" => "\uE721", "Pin chat" => "\uE718",
                "Unpin chat" => "\uE77A", "Rename" => "\uE8AC", "Branch conversation" => "\uE8A7",
                "Export text…" => "\uE74E", "Archive chat" => "\uE7B8", "Restore chat" => "\uE7A7",
                "Delete permanently…" => "\uE74D", "Temporary chat" => "\uE72E", "Local models" => "\uE950",
                "Move to project…" => "\uE8DE", "Open project" => "\uE8B7", "Project files and instructions…" => "\uE8A5",
                "Review tool request…" => "\uEA18", "Clear chat permissions" => "\uE72E",
                "Stop pending reply…" => "\uE71A", "Machines" => "\uE772",
                "Parallel search" => "\uE774", "New Oracle chat" => "\uE8BD", "New direct chat" => "\uE896",
                "Quick actions" => "\uE945", "Focus mode" or "Exit focus" => "\uE740",
                "Session monitor" => "\uE9D9", "Models & tools" => "\uE8A7", "Settings" => "\uE713", _ => "\uE897"
            };
            entry.Icon = new TextBlock
            {
                Text = icon, FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"),
                FontSize = 15, Foreground = B(title.StartsWith("Delete") ? "Warn" : "Soft"),
                Width = 27, VerticalAlignment = VerticalAlignment.Center
            };
            entry.Click += (_, _) => run(); menu.Items.Add(entry);
        }
        if (current.ProjectId != "" && current.ProjectName != "")
        {
            Item("Open project", () => OpenProject(current.ProjectId), "", MayOpen);
            Item("Project files and instructions…", () => ManageProject(current.ProjectId), "", !Busy && connected);
        }
        if (current.ServiceId is { Length: > 0 })
        {
            if (CanOfferMove(current))
                Item("Move to project…", ChooseProject, "", !Busy && !sharedPending && connected && projectsAvailable && chatsAvailable);
            if (PendingApproval != null)
                Item("Review tool request…", () => ReviewWaiting(null, null), "Ctrl+Shift+Y", ReviewRequest.IsEnabled);
            Item("Clear chat permissions", ClearChatTools, "", !Busy);
            if (sharedPending && !Busy) Item("Stop pending reply…", StopPending);
        }
        if (current.Turns.Count > 0) Item("Find in chat", FindInChat, "Ctrl+F", !Busy);
        if (current.Turns.Count > 0 && !current.Temporary)
        {
            if (!current.Earlier && !current.Archived)
            {
                Item(current.Pinned ? "Unpin chat" : "Pin chat", () => PinChat(null, null), "", !Busy);
                Item("Rename", () => RenameChat(null, null), "F2", !Busy);
            }
            Item("Branch conversation", () => Branch(current.Turns.Count - 1), "", !Busy);
            Item("Export text…", ExportChat, "Ctrl+Shift+S", !Busy);
            if (!UsingService && !current.Earlier)
            {
                Item(current.Archived ? "Restore chat" : "Archive chat", ToggleArchive, "", !Busy);
                if (current.Archived) Item("Delete permanently…", () => DeleteChat(Actions, new RoutedEventArgs()), "", !Busy);
            }
            menu.Items.Add(new Separator());
        }
        Item("New chat", () => NewChat(null, null), "Ctrl+N", MayOpen);
        Item("Quick actions", () => QuickActions(null, null), "Ctrl+Shift+P");
        Item(focusMode ? "Exit focus" : "Focus mode", () => ToggleFocus(null, null), "F11");
        if (!current.Temporary) Item("Temporary chat", () => BeginTemporary(null, null), "Ctrl+Shift+N", MayOpen);
        Item("Local models", () => Library(null, null), "Ctrl+M", !Busy);
        Item("Session monitor", () => MonitorSession(null, null), "Ctrl+J");
        Item("Machines", () => Navigate("machines"), "Ctrl+D", MayOpen);
        Item("Parallel search", ParallelSearch);
        Item("New Oracle chat", () => Navigate("service"), "", MayOpen);
        Item("New direct chat", () => Navigate("local"), "", MayOpen);
        Item("Models & tools", () => Full(null, null), "Ctrl+Shift+O");
        Item("Settings", () => Settings(null, null), "Ctrl+,", !Busy);
        Item("Help & shortcuts", Help, "F1");
        return menu;
    }
    void ClickHelp(object sender, RoutedEventArgs args) => Help();
    void Help()
    {
        var help = new HelpSheet(this);
        help.ShowDialog();
        if (help.UpdatesRequested && !exiting) OpenUpdates();
    }
    void ModelSuggestions(IEnumerable<Model> choices)
    {
        Suggestions.Children.Clear();
        foreach (var model in choices.Take(3))
        {
            var label = new TextBlock
            {
                Text = model.Label,
                TextTrimming = TextTrimming.CharacterEllipsis,
                VerticalAlignment = VerticalAlignment.Center,
                FontWeight = FontWeights.SemiBold,
                FontSize = 14
            };
            var hint = new TextBlock
            {
                Text = model.Remote ? "Paired" : model.Vision == true ? "Text + photos" : model.Vision == false ? "Text only" : "Select →",
                VerticalAlignment = VerticalAlignment.Center,
                Foreground = B("Mint"),
                FontSize = 12,
                Margin = new Thickness(15, 0, 0, 0)
            };
            DockPanel.SetDock(hint, Dock.Right);
            var row = new DockPanel();
            row.Children.Add(hint); row.Children.Add(label);
            var button = new Button
            {
                Content = row,
                MinHeight = 44,
                Margin = new Thickness(3),
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
                ToolTip = model.Label
            };
            System.Windows.Automation.AutomationProperties.SetName(button, "Choose " + model.Label);
            button.Click += (_, _) =>
            {
                if (!Busy && Models.Items.Contains(model)) { Models.SelectedItem = model; Draft.Focus(); }
            };
            Suggestions.Children.Add(button);
        }
    }
    void BeginTemporary(object? sender, RoutedEventArgs? e)
    {
        if (!loaded || !Free(() => BeginTemporary(sender, e))) return;
        if (current.Temporary) { NewChat(null, null); return; }
        OpenConversation(new Conversation { Temporary = true, Search = false });
        if (current.Temporary) SetStatus("Temporary chat   ·   No local history. The selected server may keep records.");
    }
    void AttachmentMenu(object sender, RoutedEventArgs args)
    {
        if (!loaded || Busy || current.Earlier || current.Archived) return;
        ComposerCommands().IsOpen = true;
    }
    internal ContextMenu ComposerCommands()
    {
        var menu = new ContextMenu
        {
            Style = (Style)FindResource("Commands"),
            PlacementTarget = Plus,
            Placement = System.Windows.Controls.Primitives.PlacementMode.Top,
            Background = B("Panel"),
            Foreground = B("Ink"),
            BorderBrush = B("Edge"),
            Padding = new Thickness(6)
        };
        var photo = new MenuItem { Header = "Attach a photo…", InputGestureText = "Ctrl+O", Padding = new Thickness(8) };
        var file = new MenuItem { Header = "Insert file text…", InputGestureText = "Ctrl+Shift+I", Padding = new Thickness(8) };
        photo.Click += (_, _) => Attach(null, null);
        file.Click += (_, _) => InsertFile();
        menu.Items.Add(photo); menu.Items.Add(file);
        var speed = new MenuItem
        {
            Header = "Speed…", InputGestureText = LocalSpeedAvailable ? SpeedLabel : "Local models",
            Padding = new Thickness(8), IsEnabled = !Busy,
            ToolTip = "Choose Eco, Standard, Fast, Turbo or Adaptive and compare this PC’s performance."
        };
        speed.Click += async (_, _) => await ChooseSpeed();
        menu.Items.Add(speed);
        if (UsingService)
        {
            var permissions = new MenuItem
            {
                Header = PermissionChoice.Title + "…", InputGestureText = PermissionsAvailable ? PermissionChoice.Name(PermissionMode) : "", Padding = new Thickness(8),
                IsEnabled = PermissionsAvailable && !changingMode, ToolTip = toolsState?.Approvals == "" ? PermissionChoice.Update : PermissionChoice.Help(PermissionMode)
            };
            ToolTipService.SetShowOnDisabled(permissions, true);
            permissions.Click += (_, _) => ChoosePermissions(null, null);
            menu.Items.Add(permissions);
            var folders = new MenuItem
            {
                Header = "Folders…", InputGestureText = FolderCount, Padding = new Thickness(8), IsEnabled = CanChooseFolders,
                ToolTip = "Choose the folders Oracle may work in for this chat."
            };
            folders.Click += (_, _) => ChooseFolders();
            menu.Items.Add(folders);
            if (toolsState?.Levels is { } levels)
            {
                var thinking = new MenuItem
                {
                    Header = "Thinking…", InputGestureText = levels.Length == 0 ? "" : ThinkingLevels.Words(ThinkingLevels.Shown(current.Effort, levels)).Label,
                    Padding = new Thickness(8), IsEnabled = CanChooseFolders && levels.Length > 0,
                    ToolTip = levels.Length == 0 ? ThinkingLevels.CannotThink : "How much the model thinks before it answers"
                };
                ToolTipService.SetShowOnDisabled(thinking, true);
                thinking.Click += (_, _) => ChooseThinking();
                menu.Items.Add(thinking);
            }
            if (toolsState?.Council == true)
            {
                var council = new MenuItem
                {
                    Header = "Council…", InputGestureText = current.Council == "" ? "" : CouncilStyles.Words(current.Council).Label,
                    Padding = new Thickness(8), IsEnabled = CanChooseFolders, ToolTip = "Let several models answer together"
                };
                council.Click += (_, _) => ChooseCouncil();
                menu.Items.Add(council);
            }
            if (toolsState?.Artifacts == true)
            {
                var made = new MenuItem { Header = "Documents…", Padding = new Thickness(8), IsEnabled = CanShowArtifacts, ToolTip = "Documents, pages and programs that Oracle wrote as something to keep" };
                made.Click += (_, _) => ShowArtifacts();
                menu.Items.Add(made);
            }
            if (KnowledgeParts is { Length: > 0 } parts)
            {
                var knows = new MenuItem
                {
                    Header = "What Oracle knows…", Padding = new Thickness(8), IsEnabled = CanShowKnowledge,
                    ToolTip = "Its memory, what it has learned, your reminders and its personality"
                };
                knows.Click += (_, _) => ShowKnowledge(parts[0]);
                menu.Items.Add(knows);
            }
        }
        if (UsingService && current.PendingImage == null)
        {
            bool ready = connected && toolsState is { ReadyForScreen: true };
            var screen = new MenuItem
            {
                Header = ready ? "Send with screen control…" : "Check screen control…",
                IsEnabled = !Busy && (!ready || !sharedPending && !string.IsNullOrWhiteSpace(Draft.Text)),
                Padding = new Thickness(8),
                ToolTip = ready ? "Review screen access before sending your message." :
                    toolsState?.Readiness ?? "Open Models & tools to check the service."
            };
            screen.Click += async (_, _) =>
            {
                if (ready) await SendShared(true);
                else Navigate("tools");
            };
            menu.Items.Add(screen);
        }
        return menu;
    }
    async void InsertFile()
    {
        if (!CanAttach) return;
        var picker = new OpenFileDialog
        {
            Title = "Review a local text file – Oracle",
            Filter = TextImport.Filter,
            DereferenceLinks = false,
            AddToRecent = false,
            Multiselect = false,
            CheckFileExists = true
        };
        if (picker.ShowDialog(this) != true) return;
        await ReviewFile(picker.FileName);
    }
    internal async Task ReviewFile(string path)
    {
        if (!CanAttach) return;
        var chat = current;
        var run = Begin("Reading file text on this PC…");
        try
        {
            await Task.Run(() => RequireLocalFile(path, DropKind.Text), run.Token);
            var text = await TextImport.Read(path, run.Token);
            run.Token.ThrowIfCancellationRequested();
            if (exiting || current != chat || chat.Earlier || chat.Archived) return;
            var separator = Draft.Text.Length == 0 ? "" : "\r\n\r\n";
            var sheet = new TextImportSheet(this, text, System.IO.Path.GetFileName(path), Draft.MaxLength - Draft.Text.Length - separator.Length);
            if (sheet.ShowDialog() != true) { SetStatus("File closed. Your draft is unchanged."); return; }
            run.Token.ThrowIfCancellationRequested();
            if (exiting || current != chat || chat.Earlier || chat.Archived) return;
            if (Draft.Text.Length + separator.Length + sheet.Result.Length > Draft.MaxLength)
            {
                SetStatus("Make room in the draft before adding this text.", true);
                return;
            }
            Draft.AppendText(separator + sheet.Result);
            Draft.CaretIndex = Draft.Text.Length;
            Web.IsChecked = false; current.Search = false;
            SetStatus("File text added. Web search is off. Review your draft before sending.");
        }
        catch (Exception ex) { SetStatus(run.IsCancellationRequested ? "Stopped." : Friendly(ex), true); }
        finally { Finish(); if (!exiting) Draft.Focus(); }
    }
    void PinChat(object? sender, RoutedEventArgs? e)
    {
        if (Busy || current.Temporary || current.Earlier || current.Archived || current.Turns.Count == 0) return;
        if (UsingService) { UpdateShared(null, !current.Pinned); return; }
        current.Pinned = !current.Pinned;
        try { db.Save(current); }
        catch (Exception error) { current.Pinned = !current.Pinned; SetStatus(Friendly(error), true); return; }
        RenderHistory(); UpdateActions(); SetStatus(current.Pinned ? "Chat pinned." : "Pin removed.");
    }
    void ToggleArchive()
    {
        if (Busy || UsingService || current.Temporary || current.Earlier || current.Turns.Count == 0) return;
        current.Archived = !current.Archived;
        try { db.Save(current); }
        catch (Exception error) { current.Archived = !current.Archived; SetStatus(Friendly(error), true); return; }
        Scope.SelectedIndex = current.Archived ? (int)HistoryScope.Archive : 0;
        Filter.Clear(); RenderHistory(); RenderChat(); Controls();
        SetStatus(current.Archived ? "Saved in Archive. Restore to continue or use the menu to delete permanently." : "Restored to General chats.");
        if (current.Archived) ContinueHere.Focus(); else Draft.Focus();
    }
    void BranchLast(object sender, RoutedEventArgs e)
    {
        if (current.Archived) ToggleArchive(); else Branch(current.Turns.Count - 1);
    }
    void Branch(int through)
    {
        if (Busy || current.Temporary || through < 0 || current.Turns.Count == 0) return;
        var copy = ConversationTools.Branch(current, through);
        try { db.Save(copy); }
        catch (Exception error) { SetStatus(Friendly(error), true); return; }
        history.Insert(0, copy); Scope.SelectedIndex = 0; Filter.Clear();
        OpenConversation(copy); SetStatus("New branch saved. The original conversation is unchanged.");
    }
    async void ExportChat()
    {
        if (Busy || current.Temporary || current.Turns.Count == 0) return;
        var picker = new SaveFileDialog
        {
            Title = "Export messages and references without photos – Oracle",
            Filter = "Text file|*.txt",
            DefaultExt = ".txt",
            FileName = "Oracle chat " + DateTime.Now.ToString("yyyy-MM-dd"),
            AddToRecent = false,
            CheckPathExists = true,
            OverwritePrompt = true,
            ValidateNames = true
        };
        if (picker.ShowDialog(this) != true) return;
        var target = picker.FileName;
        if (!System.IO.Path.GetExtension(target).Equals(".txt", StringComparison.OrdinalIgnoreCase))
        {
            SetStatus("Choose a filename ending in .txt.", true); return;
        }
        var run = Begin("Exporting text…");
        try
        {
            var text = await Task.Run(() => ConversationTools.Transcript(current), run.Token);
            await ConversationTools.Export(target, text, run.Token);
            SetStatus("Text file saved. Photos and drafts were omitted.");
        }
        catch (Exception ex) { SetStatus(run.IsCancellationRequested ? "Export cancelled." : Friendly(ex), true); }
        finally { Finish(); }
    }
}

internal sealed class HelpSheet : Sheet
{
    internal bool UpdatesRequested { get; private set; }
    internal HelpSheet(Window owner) : base(owner, $"Oracle {App.Build}", "Done", 670)
    {
        Dismiss.Visibility = Visibility.Collapsed;
        Actions.Children.Insert(0, ActionButton("Updates & shortcuts", (_, _) => { UpdatesRequested = true; Close(); }));
        void Tip(string name, string message)
        {
            var text = new StackPanel();
            text.Children.Add(Note(name, 15, "Mint"));
            text.Children.Add(Note(message, 14, "Ink"));
            Body.Children.Add(new Border
            {
                Child = text, Background = ColorOf("InputSurface"), BorderBrush = ColorOf("Edge"),
                BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(12),
                Padding = new Thickness(13, 5, 13, 8), Margin = new Thickness(0, 0, 0, 9)
            });
        }
        Tip("When a tool needs permission", "Choose Review above the message box or press Ctrl+Shift+Y. Reopen a waiting chat from In progress. Expand the steps below a reply to see what ran.");
        Tip("Find a chat", "Project conversations stay in Projects. Search across chats with Ctrl+K from General chats, or choose All chats for a combined list.");
        Tip("Choose a model and speed", "Choose a model below your message. For a model opened with Ctrl+M on this PC, choose + → Speed to compare modes. Ctrl+D opens your machines.");
        Body.Children.Add(Note("Keyboard shortcuts", 18, "Mint"));
        foreach (var (key, action) in new[]{("Ctrl+N","New chat"),("Ctrl+K","Find a conversation"),("Ctrl+B","Show or hide the sidebar"),
            ("Ctrl+1","Focus the message box"),("Ctrl+F","Find a message in this chat"),("Ctrl+Shift+N","Temporary chat"),
            ("Ctrl+O","Attach a photo"),("Ctrl+Shift+I","Insert text from a file"),("Ctrl+M","Local models"),("Ctrl+J","Session monitor"),
            ("Ctrl+Shift+Y","Review a waiting tool request"),("Ctrl+Shift+A","Permissions: Ask, Auto or Bypass"),
            ("Ctrl+Shift+P","Quick actions"),("F11","Toggle focus mode"),("Ctrl + / − / 0","Larger, smaller or default text"),
            ("Ctrl+,","Settings"),("Ctrl+.","Chat actions"),("Ctrl+Shift+S","Export text"),("Ctrl+Shift+O","Models & tools"),
            ("F2 / F5","Rename chat / refresh"),("Shift+Enter","Insert a line break"),("Esc","Stop an operation or reading")})
        {
            var row = new DockPanel(); var label = Note(key, 14, "Ink"); label.Width = 140;
            row.Children.Add(label); row.Children.Add(Note(action)); Body.Children.Add(row);
        }
        Status.Text = "Web searches require your review. Parallel search keeps web results away from screen control.";
    }
}
