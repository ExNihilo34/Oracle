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
    readonly OracleProject[] projects;
    readonly OracleChatSummary[] chats;
    readonly Action back;
    readonly Action<string> openChat, newProjectChat;
    readonly Button returnButton, start;
    readonly TextBlock heading, details, description, filterLabel, count, empty;
    readonly TextBox filter = new() { MaxLength = 160, MinHeight = 41, VerticalContentAlignment = VerticalAlignment.Center };
    readonly ScrollViewer scroll = new()
    {
        VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled
    };
    readonly UniformGrid results = new() { Columns = 1 };
    readonly Button more;
    OracleProject? selected;
    internal string SelectedId => selected?.Id ?? "";
    internal bool EditingFilter => filter.IsKeyboardFocused && filter.Text.Length > 0;
    string libraryFilter = "";
    int limit = 36, libraryLimit = 36;
    double libraryOffset;
    bool navigating;

    internal ProjectPage(OracleProject[] projects, OracleChatSummary[] chats, string projectId, Action back,
        Action createProject, Action<string> openChat, Action<string> newProjectChat, Action refresh)
    {
        this.projects = projects.OrderByDescending(p => p.Starred).ThenByDescending(p => p.Updated).ToArray();
        this.chats = chats;
        this.back = back; this.openChat = openChat; this.newProjectChat = newProjectChat;
        Background = Ink("Base"); Foreground = Ink("Ink"); FontFamily = (FontFamily)FindResource("Face");
        var page = new DockPanel { MaxWidth = 1240, Margin = new Thickness(16, 9, 10, 8) };
        Content = page;
        var bar = new WrapPanel { Margin = new Thickness(0, 1, 0, 12) };
        DockPanel.SetDock(bar, Dock.Top);
        page.Children.Add(bar);
        bar.Children.Add(returnButton = Command("‹  Back", GoBack, "Quiet"));
        bar.Children.Add(Command("Refresh", refresh));
        bar.Children.Add(start = Command("New project", () =>
        {
            if (selected == null) createProject();
            else this.newProjectChat(selected.Id);
        }, "Primary"));
        page.Children.Add(scroll);
        var body = new StackPanel();
        scroll.Content = body;

        var header = new StackPanel();
        var eyebrow = Line("ORACLE    /    PROJECTS", 13, "Mint");
        eyebrow.FontFamily = (FontFamily)FindResource("Mono");
        header.Children.Add(eyebrow);
        header.Children.Add(heading = Line("", 28, "Ink"));
        header.Children.Add(details = Line("", 14, "Mint"));
        header.Children.Add(description = Line("", 15));
        body.Children.Add(new Border
        {
            Background = Ink("InputSurface"), BorderBrush = Ink("InputEdge"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(19), Padding = new Thickness(22, 18, 22, 18),
            Margin = new Thickness(0, 0, 12, 18), Child = header
        });

        var labels = new DockPanel { Margin = new Thickness(2, 0, 12, 3) };
        count = Line("", 13, "Mint");
        DockPanel.SetDock(count, Dock.Right);
        labels.Children.Add(count);
        labels.Children.Add(filterLabel = Line("", 14));
        body.Children.Add(labels);
        filter.Margin = new Thickness(0, 0, 12, 16);
        AutomationProperties.SetLabeledBy(filter, filterLabel);
        filter.TextChanged += (_, _) => { if (!navigating) { limit = 36; Render(); } };
        filter.PreviewKeyDown += (_, e) =>
        {
            if (e.Key == Key.Escape && filter.Text.Length > 0) { filter.Clear(); e.Handled = true; }
            if (e.Key == Key.Enter && results.Children.Count > 0)
            {
                e.Handled = true;
                results.Children[0].Focus();
            }
        };
        body.Children.Add(filter);
        body.Children.Add(empty = Line("", 15));
        body.Children.Add(results);
        more = Command("Show more", () => { limit += 36; Render(); });
        more.HorizontalAlignment = HorizontalAlignment.Center;
        body.Children.Add(more);
        body.SizeChanged += (_, e) => Columns(e.NewSize.Width);
        var project = this.projects.FirstOrDefault(p => p.Id == projectId);
        Navigate(project);
        if (projectId.Length != 0 && project == null)
        {
            description.Text = "That project is unavailable. Refresh to check the latest list.";
            description.Foreground = Ink("Warn");
        }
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
        button.Click += (_, _) => click();
        return button;
    }

    static string Items(long n, string unit) => $"{n:N0} {unit}" + (n == 1 ? "" : "s");
    static string Stats(OracleProject p) => Items(p.Chats, "chat") + "   ·   " + Items(p.Files, "file");
    static string Date(DateTimeOffset value) => value == default ? "" : value.ToLocalTime().ToString("g");

    void GoBack()
    {
        if (selected == null) back();
        else Navigate(null);
    }

    void Navigate(OracleProject? project)
    {
        if (selected == null && project != null)
        {
            libraryFilter = filter.Text;
            libraryLimit = limit;
            libraryOffset = scroll.VerticalOffset;
        }
        selected = project;
        navigating = true;
        filter.Text = project == null ? libraryFilter : "";
        limit = project == null ? libraryLimit : 36;
        navigating = false;
        returnButton.Content = project == null ? "‹  Back" : "‹  All projects";
        start.Content = project == null ? "New project" : "New chat here";
        heading.Text = project?.Name ?? "Project library";
        details.Text = project == null
            ? Items(projects.Length, "project") + "   ·   " + Items(projects.Sum(p => (long)p.Chats), "chat") +
                "   ·   " + Items(projects.Sum(p => (long)p.Files), "file")
            : Stats(project) + (project.Starred ? "   ·   Starred" : "");
        description.Foreground = Ink("Soft");
        description.Text = project == null ? "Open a project to continue a conversation or start one with its files and instructions."
            : project.Description;
        description.Visibility = string.IsNullOrWhiteSpace(description.Text) ? Visibility.Collapsed : Visibility.Visible;
        filterLabel.Text = project == null ? "Find a project by name or description" : "Find a chat in this project";
        Render();
        scroll.ScrollToVerticalOffset(project == null ? libraryOffset : 0);
    }

    void Columns(double? width = null)
    {
        results.Columns = selected != null ? 1 : (width ?? scroll.ActualWidth) switch { >= 1010 => 3, >= 640 => 2, _ => 1 };
    }

    void AddRow(string title, string summary, string detail, bool starred, Action open)
    {
        var button = Command("", open);
        button.HorizontalContentAlignment = HorizontalAlignment.Stretch;
        button.Margin = new Thickness(0, 0, 12, 12);
        button.Padding = new Thickness(17, 14, 17, 14);
        button.Background = Ink(starred ? "InputSurface" : "Panel");
        AutomationProperties.SetName(button, $"Open {title}. {summary}");
        var content = new StackPanel();
        var top = new DockPanel();
        var arrow = Line("›", 18, "Mint");
        arrow.Margin = new Thickness(10, 1, 1, 0);
        DockPanel.SetDock(arrow, Dock.Right);
        top.Children.Add(arrow);
        top.Children.Add(Line((starred ? "★  " : "") + Privacy.Short(title, 95), 17, "Ink"));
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
        bool Match(string text) => text.Contains(term, StringComparison.CurrentCultureIgnoreCase);
        int total;
        if (selected == null)
        {
            var matches = projects.Where(p => Match(p.Name) || Match(p.Description)).ToArray();
            total = matches.Length;
            foreach (var p in matches.Take(limit))
                AddRow(p.Name, Stats(p), string.IsNullOrWhiteSpace(p.Description) ? Date(p.Updated) : Privacy.Short(p.Description, 116),
                    p.Starred, () => Navigate(p));
        }
        else
        {
            var matches = chats.Where(c => c.ProjectId == selected.Id && Match(c.Title))
                .OrderByDescending(c => c.Starred).ThenByDescending(c => c.Updated).ToArray();
            total = matches.Length;
            foreach (var chat in matches.Take(limit))
                AddRow(chat.Title, "", Date(chat.Updated), chat.Starred, () => openChat(chat.Id));
        }
        count.Text = Items(total, selected == null ? "project" : "chat");
        empty.Visibility = total == 0 ? Visibility.Visible : Visibility.Collapsed;
        empty.Text = term.Length != 0 ? "Nothing matched. Clear the filter to see everything."
            : selected == null ? "Choose New project to create your first project."
            : "This project has no conversations yet. Choose New chat here to begin.";
        more.Visibility = total > limit ? Visibility.Visible : Visibility.Collapsed;
    }
}
