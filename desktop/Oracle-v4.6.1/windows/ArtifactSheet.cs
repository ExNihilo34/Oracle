using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Win32;

namespace OracleWindows;

// One document, page or program that a reply made, with its versions. Nothing in it is run or opened
// here: a page is shown as its code, and a copy can be saved.
internal sealed class ArtifactSheet : Sheet
{
    const int MostFormatted = 60_000;
    readonly Artifact item;
    readonly Func<string, FrameworkElement> format;
    readonly TextBlock about;
    readonly Button older, newer, look;
    readonly Border view = new();
    readonly double room;
    int at;
    bool plain, working, closed;
    internal bool Deleted { get; private set; }

    // delete: null when only the text in the reply is left.
    internal ArtifactSheet(Window owner, Artifact item, int version, Func<string, FrameworkElement> format, Func<Task>? delete, string note = "") : base(owner, "Document", "Save a copy…", 860)
    {
        this.item = item; this.format = format;
        Width = Math.Min(860, SystemParameters.WorkArea.Width - 30);
        Dismiss.Content = "Close";
        // The newest one, when this version isn't kept any more or none was asked for.
        at = Array.FindIndex(item.History, v => v.Number == version) is >= 0 and int found ? found : item.History.Length - 1;
        room = Math.Max(170, Height - 330 - (note.Length > 0 ? 28 : 0) - (item.Kind is "html" or "svg" ? 28 : 0));
        var title = Note(item.Title, 17, "Ink");
        Body.Children.Add(title);
        var bar = new WrapPanel { Margin = new Thickness(0, 0, 0, 6) };
        about = Note("", 13);
        about.VerticalAlignment = VerticalAlignment.Center;
        about.Margin = new Thickness(0, 0, 10, 0);
        Button Tool(string text, Action run)
        {
            var button = ActionButton(text, (_, _) => run());
            button.Style = (Style)FindResource("Quiet");
            button.Foreground = ColorOf("Mint");
            button.Margin = new Thickness(0);
            button.Padding = new Thickness(10, 5, 10, 5);
            button.MinWidth = 0;
            bar.Children.Add(button);
            return button;
        }
        bar.Children.Add(about);
        older = Tool("Older version", () => { at--; Display(); });
        newer = Tool("Newer version", () => { at++; Display(); });
        look = Tool("", () => { plain = !plain; Display(); });
        Tool("Copy", CopyText);
        if (delete != null) Tool("Delete…", () => Remove(delete));
        older.Visibility = newer.Visibility = item.History.Length > 1 ? Visibility.Visible : Visibility.Collapsed;
        Body.Children.Add(bar);
        if (note.Length > 0) Body.Children.Add(Note(note, 13, "Warn"));
        if (item.Kind is "html" or "svg") Body.Children.Add(Note(item.Kind == "html" ? "This is the code of the page. Save a copy to open it in your browser." : "This is the code of the drawing. Save a copy to open it.", 13));
        Body.Children.Add(view);
        Display();
        Closing += (_, _) => closed = true;
    }

    internal string Shown => item.History[at].Content;
    void Display()
    {
        var now = item.History[at];
        bool formatted = item.Kind == "markdown" && now.Content.Length <= MostFormatted;
        about.Text = string.Join("   ·   ", new[] { Artifacts.Words(item.Kind, item.Language), item.History.Length > 1 ? $"Version {at + 1} of {item.History.Length}" : "",
            now.At == default ? "" : now.At.LocalDateTime.ToString("d MMM yyyy, h:mm tt", System.Globalization.CultureInfo.InvariantCulture) }.Where(s => s.Length > 0));
        older.IsEnabled = at > 0; newer.IsEnabled = at < item.History.Length - 1;
        look.Visibility = formatted ? Visibility.Visible : Visibility.Collapsed;
        look.Content = plain ? "Show formatted" : "Show as text";
        if (formatted && !plain)
        {
            view.Child = new ScrollViewer
            {
                Content = format(now.Content), Height = room, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled, Padding = new Thickness(16, 10, 16, 10)
            };
        }
        else
        {
            view.Child = new TextBox
            {
                Text = now.Content, IsReadOnly = true, IsUndoEnabled = false, AcceptsReturn = true, IsReadOnlyCaretVisible = true, AllowDrop = false,
                TextWrapping = TextWrapping.Wrap, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, FontSize = 14, Height = room, BorderThickness = new Thickness(0),
                Background = Brushes.Transparent, Padding = new Thickness(16, 11, 16, 11), VerticalContentAlignment = VerticalAlignment.Top,
                FontFamily = (FontFamily)FindResource(item.Kind is "markdown" or "text" ? "Face" : "Mono")
            };
        }
        AutomationProperties.SetName(view.Child, "Text of " + item.Title);
        view.Background = ColorOf("Panel"); view.BorderBrush = ColorOf("Edge"); view.BorderThickness = new Thickness(1); view.CornerRadius = new CornerRadius(12);
        Say("");
    }
    void Say(string text) { Status.Foreground = ColorOf("Soft"); Status.Text = text; }

    void CopyText()
    {
        try { Clipboard.SetText(Shown); Say("Copied."); }
        catch { Warn("Clipboard is busy."); }
    }

    async void Remove(Func<Task> delete)
    {
        if (working || !Confirm(this, "Delete this document?", $"“{item.Title}” and all its versions will be deleted on every device. The text stays in the chat.", "Delete")) return;
        working = true;
        Apply.IsEnabled = Body.IsEnabled = false;
        Say("Deleting…");
        try { await delete(); Deleted = true; }
        catch (Notice reason) { if (!closed) Warn(reason.Message); }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
        working = false;
        if (closed) return;
        Apply.IsEnabled = Body.IsEnabled = true;
        if (Deleted) Close();
    }

    protected override void Commit()
    {
        if (working) return;
        string name = Artifacts.FileName(item.Title, item.Language, item.Kind);
        var picker = new SaveFileDialog
        {
            Title = "Save a copy – Oracle", FileName = name, Filter = "All files|*.*", AddToRecent = false, CheckPathExists = true, OverwritePrompt = true, ValidateNames = true
        };
        if (picker.ShowDialog(this) == true && Save(picker.FileName)) Say("A copy was saved.");
    }
    // Beside the old file first, so a full disk never leaves half a document in its place.
    internal bool Save(string target)
    {
        string part = target + "." + Guid.NewGuid().ToString("N")[..8] + ".partial";
        try
        {
            File.WriteAllText(part, Shown);
            File.Move(part, target, true);
            return true;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        { Warn("The file couldn’t be saved there. Choose another folder and try again."); return false; }
        finally { try { File.Delete(part); } catch (Exception error) when (error is IOException or UnauthorizedAccessException) { } }
    }
}

// Everything replies made: in this chat, in its project, or anywhere.
internal sealed class ArtifactListSheet : Sheet
{
    readonly CancellationTokenSource lifetime = new();
    readonly WrapPanel tabs = new() { Margin = new Thickness(0, 0, 0, 8) };
    readonly StackPanel list = new();
    readonly Func<string, CancellationToken, Task<ArtifactInfo[]>> load;
    int loads;
    internal ArtifactInfo? Chosen { get; private set; }

    internal ArtifactListSheet(Window owner, string[] places, Func<string, CancellationToken, Task<ArtifactInfo[]>> load) : base(owner, "Documents", "Open", 700)
    {
        this.load = load;
        Width = Math.Min(660, SystemParameters.WorkArea.Width - 30);
        Dismiss.Content = "Close";
        Apply.Visibility = Visibility.Collapsed;
        Body.Children.Add(Note("Documents, pages and programs that Oracle wrote as something to keep.", 13));
        foreach (string place in places)
        {
            var tab = new Button { Content = place, Tag = place, Style = (Style)FindResource("Quiet"), FontSize = 14, MinHeight = 34, Padding = new Thickness(13, 5, 13, 5), Margin = new Thickness(0, 0, 4, 4) };
            tab.Click += (_, _) => Pick(place);
            tabs.Children.Add(tab);
        }
        AutomationProperties.SetName(tabs, "Where they were made");
        AutomationProperties.SetName(list, "Documents");
        Body.Children.Add(tabs);
        Body.Children.Add(list);
        Loaded += (_, _) => { Dismiss.Focus(); Pick(places[0]); };
        Closing += (_, _) => lifetime.Cancel();
    }

    async void Pick(string place)
    {
        int mine = ++loads;
        foreach (var tab in tabs.Children.OfType<Button>())
        {
            bool on = tab.Tag as string == place;
            tab.Foreground = ColorOf(on ? "Mint" : "Soft");
            tab.Background = on ? ColorOf("Raised") : Brushes.Transparent;
            AutomationProperties.SetItemStatus(tab, on ? "Shown" : "");
        }
        Status.Text = "";
        list.Children.Clear();
        list.Children.Add(Note("Loading…"));
        try
        {
            var found = await load(place, lifetime.Token);
            if (mine == loads && !lifetime.IsCancellationRequested) Present(found, place);
        }
        catch (Notice reason) { if (mine == loads && !lifetime.IsCancellationRequested) { list.Children.Clear(); Warn(reason.Message); } }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
    }

    internal void Present(ArtifactInfo[] found, string place)
    {
        const int Most = 300;
        list.Children.Clear();
        if (found.Length == 0) list.Children.Add(Note(place == "Everything" ? "Nothing yet. Ask Oracle for a document, a page or a program." : "Nothing yet. What Oracle writes here as something to keep is listed here.", 14));
        foreach (var item in found.Take(Most))
        {
            var title = Note(item.Title, 14, "Ink");
            title.TextWrapping = TextWrapping.NoWrap; title.TextTrimming = TextTrimming.CharacterEllipsis;
            var line = Note(string.Join("   ·   ", new[] { Artifacts.Words(item.Kind, item.Language), item.Versions > 1 ? $"{item.Versions} versions" : "",
                item.Updated == default ? "" : item.Updated.LocalDateTime.ToString("d MMM yyyy", System.Globalization.CultureInfo.InvariantCulture), item.Chat.Length > 0 ? $"From “{item.Chat}”" : "" }.Where(s => s.Length > 0)), 12);
            line.TextWrapping = TextWrapping.NoWrap; line.TextTrimming = TextTrimming.CharacterEllipsis;
            title.Margin = line.Margin = new Thickness(0);
            var row = new Button
            {
                Content = new StackPanel { Children = { title, line } }, HorizontalContentAlignment = HorizontalAlignment.Stretch, HorizontalAlignment = HorizontalAlignment.Stretch,
                Background = ColorOf("Panel"), BorderBrush = ColorOf("Subtle"), BorderThickness = new Thickness(1), Padding = new Thickness(13, 8, 13, 8), Margin = new Thickness(0, 4, 0, 3)
            };
            AutomationProperties.SetName(row, $"Open {item.Title}. {line.Text}");
            row.Click += (_, _) => { Chosen = item; DialogResult = true; };
            list.Children.Add(row);
        }
        if (found.Length > Most) list.Children.Add(Note($"The newest {Most} of {found.Length:N0} are listed.", 13));
    }
}

public partial class MainWindow
{
    // A finished reply. What it wrote as something to keep is a card with its title in place of the code.
    internal void AddReply(Panel content, Turn turn)
    {
        var budget = new FormatBudget();
        string text = turn.Made.Length == 0 ? turn.Text : ProjectFiles.Lines(turn.Text);
        int from = 0;
        if (turn.Made.Length > 0)
        {
            var blocks = Artifacts.Parse(text);
            foreach (var link in turn.Made.OrderBy(m => m.At))
            {
                // The text here is the one the service looked at, except for masked passwords. Where the two
                // don't agree, the code stays as it is: a card never stands for something else.
                if (link.At >= blocks.Length || blocks[link.At] is not { } block || block.Start < from || !Artifacts.SameTitle(block.Title, link.Title)) continue;
                AddFormatted(content, text[from..block.Start], budget);
                content.Children.Add(ArtifactCard(link, block));
                from = block.End;
            }
        }
        AddFormatted(content, text[from..], budget);
    }

    Border ArtifactCard(ArtifactLink link, ArtifactBlock block)
    {
        var row = new DockPanel();
        var open = new Button { Content = "Open", Style = (Style)FindResource("Quiet"), Foreground = B("Mint"), MinHeight = 34, Padding = new Thickness(13, 5, 13, 5), VerticalAlignment = VerticalAlignment.Center, FontWeight = FontWeights.SemiBold };
        AutomationProperties.SetName(open, "Open " + link.Title);
        open.Click += (_, _) => OpenArtifact(link, block);
        DockPanel.SetDock(open, Dock.Right);
        row.Children.Add(open);
        var icon = new TextBlock
        {
            Text = link.Kind switch { "html" => "\uE774", "svg" => "\uEB9F", "code" => "\uE943", _ => "\uE8A5" }, FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"),
            FontSize = 19, Foreground = B("Mint"), VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(2, 0, 14, 0)
        };
        DockPanel.SetDock(icon, Dock.Left);
        row.Children.Add(icon);
        row.Children.Add(new StackPanel
        {
            VerticalAlignment = VerticalAlignment.Center,
            Children =
            {
                new TextBlock { Text = link.Title, Foreground = B("Ink"), FontSize = 15, FontWeight = FontWeights.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis, ToolTip = link.Title },
                new TextBlock { Text = Artifacts.Words(link.Kind, link.Language) + (link.Version > 1 ? $"   ·   Version {link.Version}" : ""), Foreground = B("Soft"), FontSize = 13, TextTrimming = TextTrimming.CharacterEllipsis }
            }
        });
        var card = new Border
        {
            Child = row, Background = B("Panel"), BorderBrush = B("Edge"), BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(13), Padding = new Thickness(14, 11, 9, 11), Margin = new Thickness(0, 12, 0, 12)
        };
        AutomationProperties.SetAutomationId(card, "ArtifactCard");
        return card;
    }

    internal FrameworkElement Formatted(string text)
    {
        var panel = new StackPanel();
        AddFormatted(panel, text, new FormatBudget { Lines = 3000, Marks = 4000, Cells = 2000, Links = 60 });
        return panel;
    }

    // block: the text in the reply, for when the service has deleted the document or can't be reached.
    async void OpenArtifact(ArtifactLink link, ArtifactBlock? block)
    {
        if (openingArtifact || exiting) return;
        openingArtifact = true;
        try
        {
            Artifact? kept = null;
            string note = "";
            using (var deadline = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token))
            {
                SetStatus($"Opening “{link.Title}”…");
                try { kept = await chats.Artifact(link.Id, deadline.Token); }
                catch (Notice reason)
                {
                    if (block == null) { SetStatus(reason.Message, true); return; }
                    note = reason.Message + " This is the text from the reply.";
                }
            }
            if (exiting) return;
            SetStatus("");
            var item = kept ?? new Artifact(link.Id, link.Title, link.Kind, link.Language, [new(link.Version, block!.Content, default, "")]);
            var sheet = new ArtifactSheet(this, item, link.Version, Formatted, kept == null ? null : () => chats.DeleteArtifact(item.Id, lifetime.Token), note);
            sheet.ShowDialog();
            if (sheet.Deleted && !exiting) SetStatus($"“{link.Title}” was deleted. Its text is still in the chat.");
        }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
        finally { openingArtifact = false; }
    }
    bool openingArtifact;

    bool CanShowArtifacts => connected && !Busy && !exiting && toolsState?.Artifacts == true;
    void ShowArtifacts()
    {
        if (!CanShowArtifacts) return;
        string chat = UsingService && current.ServiceId is { Length: > 0 } id ? id : "", project = UsingService ? current.ProjectId : "";
        string[] places = [.. new[] { chat.Length > 0 ? "This chat" : "", project.Length > 0 ? "This project" : "", "Everything" }.Where(p => p.Length > 0)];
        var sheet = new ArtifactListSheet(this, places, (place, token) => chats.ListArtifacts(place == "This chat" ? chat : "", place == "This project" ? project : "", token));
        if (sheet.ShowDialog() == true && sheet.Chosen is { } item) OpenArtifact(new(item.Id, int.MaxValue, item.Title, item.Kind, item.Language, 0), null);
    }
}
