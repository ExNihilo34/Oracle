using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;

namespace OracleWindows;

// The shell owns fetching, navigation and changes. Filtering never sends text to the service.
internal sealed class ProjectPage : UserControl
{
    const int Batch = 36;
    OracleProject[] projects = [];
    // Missing project metadata must never send a conversation to general history.
    ILookup<string, OracleChatSummary> byProject = Enumerable.Empty<OracleChatSummary>().ToLookup(c => c.ProjectId);
    IGrouping<string, OracleChatSummary>[] unlisted = [];
    OracleChatSummary[] projectChats = [];
    readonly Action back;
    readonly Action<string> openChat, newProjectChat;
    readonly Button returnButton, start, retry, clear, manage;
    readonly TextBlock heading, details, description, filterLabel, count, empty, notice;
    readonly TextBox filter = new() { MaxLength = 160, MinHeight = 41, VerticalContentAlignment = VerticalAlignment.Center };
    readonly ScrollViewer scroll = new()
    {
        VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
    };
    readonly UniformGrid results = new() { Columns = 1 };
    readonly Button more;
    OracleProject? selected;
    internal string SelectedId { get; private set; } = "";
    bool InProject => SelectedId.Length > 0;
    bool projectsAvailable, chatsAvailable, refreshing;
    bool CanCreate => !refreshing && projectsAvailable && chatsAvailable && (!InProject || selected != null);
    internal bool EditingFilter => filter.IsKeyboardFocused && filter.Text.Length > 0;
    string libraryFilter = "";
    int limit = Batch, libraryLimit = Batch;
    double libraryOffset;
    bool navigating;

    internal ProjectPage(OracleProject[] projects, OracleChatSummary[] chats, string projectId, Action back,
        Action createProject, Action<string> openChat, Action<string> newProjectChat, Action refresh, Action<string> manageProject)
    {
        this.back = back; this.openChat = openChat; this.newProjectChat = newProjectChat;
        Background = Ink("Base"); Foreground = Ink("Ink"); FontFamily = (FontFamily)FindResource("Face");
        var page = new DockPanel { MaxWidth = 1240, Margin = new Thickness(16, 9, 10, 8) };
        Content = page;
        var bar = new WrapPanel { Margin = new Thickness(0, 1, 0, 9) };
        DockPanel.SetDock(bar, Dock.Top);
        page.Children.Add(bar);
        bar.Children.Add(returnButton = Command("‹  Back", GoBack, "Quiet"));
        bar.Children.Add(retry = Command("Refresh", () => { if (!refreshing) refresh(); }));
        retry.ToolTip = "Check for updated projects and chats (F5)";
        AutomationProperties.SetAcceleratorKey(retry, "F5");
        bar.Children.Add(start = Command("New project", () =>
        {
            if (InProject) StartChat();
            else if (CanCreate) createProject();
        }, "Primary"));
        ToolTipService.SetShowOnDisabled(start, true);
        bar.Children.Add(manage = Command("Files and instructions…", () => { if (InProject && CanCreate) manageProject(SelectedId); }));
        manage.ToolTip = "Add or remove the project’s files and change what the model is told here";
        notice = Line("", 14, "Warn");
        notice.Margin = new Thickness(4, 0, 12, 10);
        AutomationProperties.SetLiveSetting(notice, AutomationLiveSetting.Polite);
        DockPanel.SetDock(notice, Dock.Top);
        page.Children.Add(notice);
        page.Children.Add(scroll);
        var body = new StackPanel();
        scroll.Content = body;

        var header = new StackPanel();
        var eyebrow = Line("ORACLE    /    PROJECTS", 13, "Mint");
        eyebrow.FontFamily = (FontFamily)FindResource("Mono");
        header.Children.Add(eyebrow);
        header.Children.Add(heading = Line("", 28, "Ink"));
        AutomationProperties.SetHeadingLevel(heading, AutomationHeadingLevel.Level1);
        header.Children.Add(details = Line("", 14, "Mint"));
        header.Children.Add(description = Line("", 15));
        var hero = new Border
        {
            Background = Ink("InputSurface"), BorderBrush = Ink("InputEdge"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(19), Padding = new Thickness(22, 18, 22, 18),
            Margin = new Thickness(0, 0, 12, 18), Child = header
        };
        body.Children.Add(hero);

        var labels = new DockPanel { Margin = new Thickness(2, 0, 12, 3) };
        count = Line("", 13, "Mint");
        AutomationProperties.SetLiveSetting(count, AutomationLiveSetting.Polite);
        DockPanel.SetDock(count, Dock.Right);
        labels.Children.Add(count);
        labels.Children.Add(filterLabel = Line("", 14));
        body.Children.Add(labels);
        var search = new DockPanel { Margin = new Thickness(0, 0, 12, 16) };
        clear = Command("Clear", () => { filter.Clear(); filter.Focus(); }, "Quiet");
        clear.Margin = new Thickness(6, 0, 0, 0);
        DockPanel.SetDock(clear, Dock.Right);
        AutomationProperties.SetName(clear, "Clear filter");
        search.Children.Add(clear);
        search.Children.Add(filter);
        AutomationProperties.SetLabeledBy(filter, filterLabel);
        AutomationProperties.SetHelpText(filter, "Press Enter to focus the first result or Escape to clear the filter.");
        filter.TextChanged += (_, _) => { if (!navigating) { limit = Batch; Render(); } };
        PreviewKeyDown += (_, e) =>
        {
            if (e.Key != Key.F || Keyboard.Modifiers != ModifierKeys.Control) return;
            filter.Focus();
            filter.SelectAll();
            e.Handled = true;
        };
        AutomationProperties.SetAcceleratorKey(filter, "Ctrl+F");
        filter.PreviewKeyDown += (_, e) =>
        {
            if (e.Key == Key.Escape && filter.Text.Length > 0) { filter.Clear(); e.Handled = true; }
            if (e.Key == Key.Enter && results.Children.Count > 0)
            {
                e.Handled = true;
                results.Children[0].Focus();
            }
        };
        body.Children.Add(search);
        body.Children.Add(empty = Line("", 15));
        body.Children.Add(results);
        more = Command("Show more", () =>
        {
            int first = limit;
            limit += Batch;
            Render();
            if (results.Children.Count > first) results.Children[first].Focus();
        });
        more.HorizontalAlignment = HorizontalAlignment.Center;
        body.Children.Add(more);
        body.SizeChanged += (_, e) =>
        {
            bool compact = e.NewSize.Width < 560;
            heading.FontSize = compact ? 23 : 28;
            heading.LineHeight = compact ? 30 : 38;
            hero.Padding = compact ? new Thickness(15, 10, 15, 10) : new Thickness(22, 18, 22, 18);
            Columns(e.NewSize.Width);
        };
        SelectedId = projectId;
        RefreshData(projects, chats, true, true, false);
    }

    Brush Ink(string name) => (Brush)FindResource(name);
    TextBlock Line(string text, int size, string color = "Soft") => new()
    {
        Text = text, TextWrapping = TextWrapping.Wrap, FontSize = size, Foreground = Ink(color),
        FontFamily = (FontFamily)FindResource(size >= 17 ? "DisplayFace" : "Face"),
        LineHeight = Math.Ceiling(size * 1.38), Margin = new Thickness(0, 3, 0, 3)
    };
    Button Command(string title, Action click, string style = "")
    {
        var button = new Button
        {
            Content = title, FontSize = 14, MinHeight = 37, Margin = new Thickness(0, 3, 8, 3)
        };
        if (style.Length > 0) button.Style = (Style)FindResource(style);
        button.Click += (_, _) => { if (button.IsEnabled) click(); };
        return button;
    }

    static string Items(long n, string unit) => $"{n:N0} {unit}" + (n == 1 ? "" : "s");
    static string Stats(OracleProject p) => Items(p.Chats, "chat") + "   ·   " + Items(p.Files, "file");
    static string Date(DateTimeOffset value) => value == default ? "" : value.ToLocalTime().ToString("g");

    internal void StartChat()
    {
        if (InProject && CanCreate && start.IsEnabled) newProjectChat(SelectedId);
    }

    internal void ShowOpenFailure(string message)
    {
        // Keep the current rows, keyboard focus and scroll position intact.
        string status = Status();
        notice.Text = message + " Try opening the chat again or press F5 to refresh." +
            (status.Length > 0 ? Environment.NewLine + status : "");
        notice.Foreground = Ink("Warn");
        notice.Visibility = Visibility.Visible;
    }

    void GoBack()
    {
        if (!InProject) back();
        else Navigate("");
    }

    void Navigate(string id)
    {
        if (!InProject)
        {
            libraryFilter = filter.Text;
            libraryLimit = limit;
            libraryOffset = scroll.VerticalOffset;
        }
        SelectedId = id;
        navigating = true;
        filter.Text = InProject ? "" : libraryFilter;
        limit = InProject ? Batch : libraryLimit;
        navigating = false;
        UpdateView();
        scroll.ScrollToVerticalOffset(InProject ? 0 : libraryOffset);
    }

    // The shell supplies the last successful snapshot for each failed request.
    // Keep the selected ID even if its metadata is missing from a later response.
    internal void RefreshData(OracleProject[] projects, OracleChatSummary[] chats,
        bool projectsAvailable, bool chatsAvailable, bool refreshing)
    {
        double offset = scroll.VerticalOffset;
        var focused = results.Children.OfType<Button>().FirstOrDefault(b => b.IsKeyboardFocused)?.Tag;
        this.projectsAvailable = projectsAvailable;
        this.chatsAvailable = chatsAvailable;
        this.refreshing = refreshing;
        this.projects = projects.OrderByDescending(p => p.Starred).ThenByDescending(p => p.Updated).ToArray();
        byProject = chats.Where(c => c.ProjectId.Length > 0).ToLookup(c => c.ProjectId);
        var known = projects.Select(p => p.Id).ToHashSet();
        unlisted = byProject.Where(group => !known.Contains(group.Key)).ToArray();
        UpdateView();
        if (focused != null)
        {
            var replacement = results.Children.OfType<Button>().FirstOrDefault(b => Equals(b.Tag, focused));
            if (replacement == null || !replacement.Focus()) filter.Focus();
        }
        scroll.ScrollToVerticalOffset(offset);
    }

    string Status()
    {
        if (refreshing) return "Checking for updated projects and chats…";
        if (!projectsAvailable && !chatsAvailable)
            return projects.Length > 0 || byProject.Count > 0
                ? "Showing the last available lists. Retry to check for changes and open chats."
                : "Couldn’t load projects or chats. Check the Oracle service and retry.";
        if (!projectsAvailable)
            return projects.Length == 0 ? "Project details are unavailable. Retry to load names and files."
                : "Project details may be out of date. Retry to check for changes.";
        if (!chatsAvailable)
            return byProject.Count == 0 ? "Couldn’t load conversations. Retry to open chats."
                : "Showing earlier chat titles. Retry to check for changes and open chats.";
        if (InProject && selected == null) return "This project is missing from the latest list. Retry to check again.";
        if (selected != null && selected.Chats != projectChats.Length)
            return "The number of available chats differs from the project total. Refresh to check again.";
        return "";
    }

    string LibraryStats()
    {
        if (unlisted.Length > 0)
            return Items(projects.Length, "listed project") + "   ·   " +
                Items(unlisted.Sum(group => (long)group.Count()), "chat") + " without project details";
        if (projects.Length == 0 && (!projectsAvailable || refreshing)) return "";
        return Items(projects.Length, "project") + "   ·   " + Items(projects.Sum(p => (long)p.Chats), "chat") +
            "   ·   " + Items(projects.Sum(p => (long)p.Files), "file");
    }

    void UpdateView()
    {
        selected = InProject ? projects.FirstOrDefault(p => p.Id == SelectedId) : null;
        projectChats = byProject[SelectedId].OrderByDescending(c => c.Starred).ThenByDescending(c => c.Updated).ToArray();
        notice.Text = Status();
        notice.Foreground = Ink(refreshing ? "Mint" : "Warn");
        notice.Visibility = notice.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        retry.IsEnabled = !refreshing;
        retry.Content = !projectsAvailable || !chatsAvailable || (InProject && selected == null) ? "Retry" : "Refresh";
        returnButton.Content = InProject ? "‹  All projects" : "‹  Back";
        AutomationProperties.SetName(returnButton, InProject ? "All projects" : "Back");
        start.Content = InProject ? "New chat here" : "New project";
        start.IsEnabled = CanCreate;
        manage.Visibility = InProject ? Visibility.Visible : Visibility.Collapsed;
        manage.IsEnabled = CanCreate;
        AutomationProperties.SetAcceleratorKey(start, InProject ? "Ctrl+N" : "");
        start.ToolTip = !CanCreate ? notice.Text : InProject ? "Start a chat in " + selected!.Name + " (Ctrl+N)" : "Create a project";
        AutomationProperties.SetHelpText(start, (string)start.ToolTip);
        heading.Text = InProject ? selected?.Name ?? "Project details unavailable" : "Project library";
        details.Text = !InProject ? LibraryStats() : selected == null ? "" :
            Stats(selected) + (selected.Starred ? "   ·   Starred" : "");
        details.Visibility = details.Text.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
        description.Text = InProject ? selected?.Description ?? "" :
            unlisted.Length > 0 ? "Some chats have no matching project details. They’re grouped separately below."
            : CanCreate ? "Open a project to continue a conversation or start one with its files and instructions." : "";
        description.Visibility = string.IsNullOrWhiteSpace(description.Text) ? Visibility.Collapsed : Visibility.Visible;
        filterLabel.Text = InProject ? "Find a chat in this project" : unlisted.Length > 0
            ? "Find a project or unlisted chat" : "Find a project by name or description";
        Render();
    }

    void Columns(double? width = null)
    {
        results.Columns = InProject ? 1 : (width ?? scroll.ViewportWidth) switch { >= 1010 => 3, >= 640 => 2, _ => 1 };
    }

    void AddRow(string id, string title, string summary, string detail, bool starred, Action open)
    {
        var button = Command("", open);
        button.Tag = id;
        button.IsEnabled = !InProject || (chatsAvailable && !refreshing);
        button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        button.Margin = new Thickness(0, 0, 12, 12);
        button.Padding = new Thickness(17, 14, 17, 14);
        button.Background = Ink(starred ? "InputSurface" : "Panel");
        if (starred) button.BorderBrush = Ink("InputEdge");
        AutomationProperties.SetName(button, (button.IsEnabled ? "Open " : "") + title + (starred ? ", starred" : ""));
        AutomationProperties.SetHelpText(button, (summary + " " + detail).Trim());
        button.ToolTip = button.IsEnabled ? title : notice.Text;
        ToolTipService.SetShowOnDisabled(button, true);
        var content = new StackPanel();
        var top = new DockPanel();
        var arrow = Line(button.IsEnabled ? "›" : "", 18, "Mint");
        arrow.Margin = new Thickness(10, 1, 1, 0);
        DockPanel.SetDock(arrow, Dock.Right);
        top.Children.Add(arrow);
        var name = Line((starred ? "★  " : "") + title, 17, "Ink");
        name.TextTrimming = TextTrimming.CharacterEllipsis;
        name.MaxHeight = name.LineHeight * 2;
        top.Children.Add(name);
        content.Children.Add(top);
        if (summary.Length > 0) content.Children.Add(Line(summary, 13, "Mint"));
        if (detail.Length > 0) content.Children.Add(Line(detail, 13));
        button.Content = content;
        results.Children.Add(button);
    }

    void Render()
    {
        results.Children.Clear();
        Columns();
        string term = filter.Text.Trim();
        clear.Visibility = filter.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        bool Match(string text) => text.Contains(term, StringComparison.CurrentCultureIgnoreCase);
        int total;
        if (!InProject)
        {
            var matches = projects.Where(p => Match(p.Name) || Match(p.Description)).ToArray();
            var other = unlisted.Where(group => term.Length == 0 || group.Any(c => Match(c.Title))).ToArray();
            total = matches.Length + other.Length;
            foreach (var p in matches.Take(limit))
                AddRow(p.Id, p.Name, Stats(p), string.IsNullOrWhiteSpace(p.Description) ? Date(p.Updated) : Privacy.Short(p.Description, 116),
                    p.Starred, () => Navigate(p.Id));
            foreach (var group in other.Take(limit - results.Children.Count))
                AddRow(group.Key, "Project details unavailable", Items(group.Count(), "chat"),
                    Privacy.Short(group.First(c => Match(c.Title)).Title, 116), false, () => Navigate(group.Key));
        }
        else
        {
            total = 0;
            foreach (var chat in projectChats)
            {
                if (!Match(chat.Title)) continue;
                total++;
                if (total > limit) continue;
                AddRow(chat.Id, chat.Title, chat.Generating ? "Reply in progress" : "", Date(chat.Updated), chat.Starred, () => openChat(chat.Id));
            }
        }
        bool unavailable = InProject ? !chatsAvailable || selected == null || selected.Chats != projectChats.Length
            : !projectsAvailable;
        count.Text = total == 0 && (unavailable || refreshing) ? "" : total > limit ? $"{limit:N0} of {total:N0}" :
            Items(total, InProject ? "chat" : unlisted.Length > 0 ? "group" : "project");
        empty.Visibility = total == 0 ? Visibility.Visible : Visibility.Collapsed;
        empty.Text = refreshing ? "Checking the latest list…"
            : term.Length != 0 ? "No results in the loaded list. Clear the filter to see all available items."
            : unavailable ? InProject ? "No chat titles are available for this project." : "No project details are available."
            : !CanCreate ? "Retry to check the latest list."
            : !InProject ? "Choose New project to create your first project."
            : "This project has no conversations yet. Choose New chat here to begin.";
        more.Visibility = total > limit ? Visibility.Visible : Visibility.Collapsed;
        if (total > limit) more.Content = $"Show {Math.Min(total - limit, Batch):N0} more";
    }
}
