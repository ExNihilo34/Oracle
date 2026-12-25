using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Win32;

namespace OracleWindows;

// What a project tells the model: its name, description, instructions and files. The texts change
// with Save. Files are added and removed at once, as on the other devices.
internal sealed class ProjectSheet : Sheet
{
    readonly OracleChats chats;
    readonly string project;
    readonly CancellationTokenSource lifetime = new();
    readonly TextBox name = new() { MaxLength = ProjectFiles.MaxName }, about = new() { MaxLength = ProjectFiles.MaxDescription },
        instructions = new()
        {
            MaxLength = ProjectFiles.MaxInstructions, AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MinHeight = 108, MaxHeight = 230,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto, VerticalContentAlignment = VerticalAlignment.Top, Padding = new Thickness(11, 9, 11, 9)
        };
    readonly StackPanel list = new();
    readonly TextBlock knowledge, count;
    readonly Button add;
    ProjectDetails? details;
    bool busy, saving, closed, following;
    // The library shows other numbers now.
    internal bool Changed { get; private set; }

    internal ProjectSheet(Window owner, OracleChats chats, string project) : base(owner, "Project", "Save", 740)
    {
        this.chats = chats; this.project = project;
        Width = Math.Min(660, SystemParameters.WorkArea.Width - 30);
        Dismiss.Content = "Close";
        Field("Name", name);
        Field("Description", about);
        Field("Instructions", instructions);
        AutomationProperties.SetHelpText(instructions, ProjectFiles.InstructionsHelp);
        Body.Children.Add(Note(ProjectFiles.InstructionsHelp, 13));

        var head = new DockPanel { Margin = new Thickness(0, 14, 0, 2) };
        add = ActionButton("Add files…", (_, _) => Choose());
        add.Style = (Style)FindResource("Quiet");
        add.Foreground = ColorOf("Mint");
        add.Margin = new Thickness(0);
        DockPanel.SetDock(add, Dock.Right);
        head.Children.Add(add);
        var title = Note("Files", 14, "Ink");
        title.FontWeight = FontWeights.SemiBold;
        title.VerticalAlignment = VerticalAlignment.Center;
        DockPanel.SetDock(title, Dock.Left);
        head.Children.Add(title);
        count = Note("", 13);
        count.Margin = new Thickness(10, 1, 0, 0);
        count.VerticalAlignment = VerticalAlignment.Center;
        head.Children.Add(count);
        Body.Children.Add(head);
        Body.Children.Add(knowledge = Note("", 13));
        list.Children.Add(Note("Loading the project…"));
        AutomationProperties.SetName(list, "Files of this project");
        Body.Children.Add(list);

        AllowDrop = true;
        // Before the text boxes, which would take a dropped file for text.
        PreviewDragEnter += Hover; PreviewDragOver += Hover;
        PreviewDrop += (_, e) =>
        {
            if (Dropped(e) is not { } files) return;
            e.Handled = true;
            _ = Add(files);
        };
        Enable();
        Loaded += (_, _) => { Dismiss.Focus(); _ = Load(); };
        Closing += (_, e) =>
        {
            if (Unsaved && !saving && !Confirm(this, "Discard your changes?", "What you typed for this project will be lost.", "Discard")) { e.Cancel = true; return; }
            closed = true;
            lifetime.Cancel();
        };
    }

    internal bool Unsaved => details is { } was && DialogResult != true && (name.Text.Trim() != was.Name.Trim() ||
        about.Text.Trim() != was.Description.Trim() || ProjectFiles.Lines(instructions.Text) != ProjectFiles.Lines(was.Instructions));
    bool CanAdd => details != null && !busy && !closed && details.Files.Length < ProjectFiles.MaxFiles;

    void Enable()
    {
        name.IsEnabled = about.IsEnabled = instructions.IsEnabled = details != null && !saving;
        add.IsEnabled = CanAdd;
        add.ToolTip = details?.Files.Length >= ProjectFiles.MaxFiles ? $"A project can hold {ProjectFiles.MaxFiles} files." : "You can also drop files here";
        ToolTipService.SetShowOnDisabled(add, true);
        Apply.IsEnabled = details != null && !busy && !saving;
    }
    void Say(string text) { Status.Foreground = ColorOf("Soft"); Status.Text = text; }

    // The texts are filled in once. What the person typed since is never replaced.
    internal void Present(ProjectDetails now)
    {
        if (details == null)
        {
            name.Text = now.Name; about.Text = now.Description; instructions.Text = now.Instructions;
            details = now;
        }
        else details = details with { Files = now.Files, Knowledge = now.Knowledge, Crowded = now.Crowded };
        count.Text = now.Files.Length == 0 ? "" : $"{now.Files.Length} of {ProjectFiles.MaxFiles}";
        knowledge.Text = now.Files.Length == 0 ? ProjectFiles.Nothing : now.Knowledge;
        knowledge.Foreground = ColorOf(now.Crowded ? "Warn" : "Soft");
        knowledge.Visibility = knowledge.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        string focused = (System.Windows.Input.Keyboard.FocusedElement as Button)?.Tag as string ?? "";
        list.Children.Clear();
        foreach (var file in now.Files) list.Children.Add(Row(file));
        foreach (var row in list.Children.OfType<Border>())
            foreach (var button in ((row.Child as DockPanel)?.Children.OfType<StackPanel>().First())!.Children.OfType<Button>())
                if (focused.Length > 0 && button.Tag as string == focused) button.Focus();
        Enable();
    }

    Border Row(ProjectFile file)
    {
        var row = new DockPanel();
        var tools = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        void Tool(string icon, string title, Action run, bool on = true)
        {
            var button = new Button
            {
                Style = (Style)FindResource("Quiet"), FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"), Content = icon, FontSize = 14,
                MinWidth = 34, MinHeight = 32, Padding = new Thickness(7, 4, 7, 4), ToolTip = title.Replace(" of", ""), IsEnabled = on, Tag = file.Id + title
            };
            AutomationProperties.SetName(button, title + " " + file.Name);
            button.Click += (_, _) => run();
            tools.Children.Add(button);
        }
        Tool("\uE8A5", "Read the text of", () => ReadText(file), file.Ready);
        Tool("\uE74E", "Save a copy of", () => SaveCopy(file));
        Tool("\uE74D", "Remove", () => Remove(file));
        DockPanel.SetDock(tools, Dock.Right);
        row.Children.Add(tools);
        var label = Note(file.Name, 14, "Ink");
        label.TextWrapping = TextWrapping.NoWrap;
        label.TextTrimming = TextTrimming.CharacterEllipsis;
        label.ToolTip = file.Name;
        var line = Note(file.Line, 12, file.Attention ? "Warn" : file.Reading ? "Mint" : "Soft");
        label.Margin = line.Margin = new Thickness(0);
        row.Children.Add(new StackPanel { Children = { label, line }, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(0, 0, 8, 0) });
        return new Border
        {
            Child = row, Background = ColorOf("Panel"), BorderBrush = ColorOf("Subtle"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(10), Padding = new Thickness(13, 7, 7, 7), Margin = new Thickness(0, 4, 0, 3)
        };
    }

    // Runs one thing at a time and says in the sheet what went wrong.
    async Task Run(Func<CancellationToken, Task> work)
    {
        if (busy || closed) return;
        busy = true;
        Enable();
        try { await work(lifetime.Token); }
        catch (Notice reason) { if (!closed) Warn(reason.Message); }
        catch (OperationCanceledException) { }
        finally { busy = false; if (!closed) Enable(); }
    }

    async Task Load()
    {
        await Run(async token => { var now = await chats.ProjectDetails(project, token); if (!closed) Present(now); });
        if (closed) return;
        if (details == null) { list.Children.Clear(); return; }
        _ = Follow();
    }

    // A file that was just added is read by the service first, which takes a few seconds.
    async Task Follow()
    {
        if (following) return;
        following = true;
        int failed = 0;
        try
        {
            while (!closed && details?.Reading == true && failed < 5)
            {
                await Task.Delay(1000 * (failed + 1), lifetime.Token);
                try
                {
                    var now = await chats.ProjectDetails(project, lifetime.Token);
                    failed = 0;
                    if (!closed) Present(now);
                }
                catch (Notice) { failed++; }
            }
        }
        catch (OperationCanceledException) { }
        finally { following = false; }
    }

    static string[]? Dropped(DragEventArgs e) =>
        e.Data.GetDataPresent(DataFormats.FileDrop) && e.Data.GetData(DataFormats.FileDrop) is string[] { Length: > 0 } files ? files : null;
    void Hover(object sender, DragEventArgs e)
    {
        if (!e.Data.GetDataPresent(DataFormats.FileDrop)) return;
        e.Effects = CanAdd ? DragDropEffects.Copy : DragDropEffects.None;
        e.Handled = true;
    }

    void Choose()
    {
        if (!CanAdd) return;
        var picker = new OpenFileDialog
        {
            Title = "Add files to this project – Oracle", Multiselect = true, CheckFileExists = true, AddToRecent = false,
            Filter = "Documents|*.pdf;*.docx;*.docm;*.dotx;*.pptx;*.pptm;*.ppsx;*.xlsx;*.xlsm;*.epub;*.html;*.htm;*.txt;*.md;*.csv;*.json;*.log;*.rtf|All files|*.*"
        };
        if (picker.ShowDialog(this) == true) _ = Add(picker.FileNames);
    }

    // One after the other, as the service takes them. A file that is refused doesn't stop the rest.
    internal async Task Add(string[] paths)
    {
        if (!CanAdd) return;
        var refused = new List<string>();
        int added = 0;
        await Run(async token =>
        {
            for (int i = 0; i < paths.Length; i++)
            {
                string file = Path.GetFileName(paths[i]);
                if (Directory.Exists(paths[i])) { refused.Add($"“{file}” is a folder. Add the files in it."); continue; }
                Say(paths.Length == 1 ? $"Adding “{file}”…" : $"Adding {i + 1} of {paths.Length}: “{file}”…");
                try
                {
                    var next = await chats.AddProjectFile(project, paths[i], token);
                    added++;
                    Changed = true;
                    if (!closed) Present(details! with { Files = [next, .. details!.Files.Where(f => f.Id != next.Id)] });
                }
                catch (Notice reason) { refused.Add(reason.Message.Contains('“') ? reason.Message : $"“{file}”: {reason.Message}"); }
            }
        });
        if (closed) return;
        if (added > 0) _ = Follow();
        string done = added == 0 ? "" : added == 1 ? "1 file added." : $"{added} files added.";
        if (refused.Count == 0) Say(done);
        else Warn(string.Join(Environment.NewLine, refused.Take(4).Prepend(done).Where(line => line.Length > 0)) + (refused.Count > 4 ? $"{Environment.NewLine}{refused.Count - 4} more were not added." : ""));
    }

    async void Remove(ProjectFile file)
    {
        if (busy || closed || !Confirm(this, "Remove this file?", $"“{file.Name}” will be deleted from the project. The model can’t use it any more. Your own copy stays where it is.", "Remove")) return;
        await Run(async token =>
        {
            Say($"Removing “{file.Name}”…");
            await chats.RemoveProjectFile(project, file.Id, token);
            Changed = true;
            if (closed) return;
            Say($"“{file.Name}” was removed.");
            Present(await chats.ProjectDetails(project, token));
        });
    }

    async void SaveCopy(ProjectFile file)
    {
        if (busy || closed) return;
        var picker = new SaveFileDialog
        {
            Title = "Save a copy – Oracle", FileName = file.Name, Filter = "All files|*.*", AddToRecent = false, CheckPathExists = true, OverwritePrompt = true, ValidateNames = true
        };
        if (picker.ShowDialog(this) != true) return;
        await Run(async token =>
        {
            Say($"Saving “{file.Name}”…");
            await chats.SaveProjectFile(project, file.Id, picker.FileName, token);
            if (!closed) Say($"A copy of “{file.Name}” was saved.");
        });
    }

    async void ReadText(ProjectFile file)
    {
        if (busy || closed) return;
        (string Text, long Next, long Total)? first = null;
        await Run(async token => { Say($"Opening “{file.Name}”…"); first = await chats.ProjectFileText(project, file.Id, 0, token); Say(""); });
        if (closed || first is not { } part) return;
        new FileTextSheet(this, chats, project, file, part).ShowDialog();
    }

    protected override async void Commit()
    {
        if (details == null || busy || saving || closed) return;
        if (!Unsaved) { DialogResult = true; return; }
        saving = true;
        bool saved = false;
        await Run(async token =>
        {
            Say("Saving…");
            await chats.SaveProject(details, name.Text, about.Text, instructions.Text, token);
            saved = Changed = true;
        });
        if (closed) return;
        if (saved) DialogResult = true;
        saving = false;
        Enable();
    }
}

// What the model reads of one file.
internal sealed class FileTextSheet : Sheet
{
    readonly CancellationTokenSource lifetime = new();

    internal FileTextSheet(Window owner, OracleChats chats, string project, ProjectFile file, (string Text, long Next, long Total) first) : base(owner, "Text of this file", "Show more", 700)
    {
        Width = Math.Min(780, SystemParameters.WorkArea.Width - 30);
        Dismiss.Content = "Close";
        var title = Note(file.Name, 15, "Ink");
        title.FontWeight = FontWeights.SemiBold;
        Body.Children.Add(title);
        Body.Children.Add(Note("This is what the model reads. The file itself isn’t changed.", 13));
        var view = new TextBox
        {
            Text = first.Text, IsReadOnly = true, IsUndoEnabled = false, AcceptsReturn = true, IsReadOnlyCaretVisible = true, AllowDrop = false,
            TextWrapping = TextWrapping.Wrap, VerticalScrollBarVisibility = ScrollBarVisibility.Auto, FontSize = 14,
            Height = Math.Max(150, Height - 300), Padding = new Thickness(14, 11, 14, 11), Margin = new Thickness(0, 6, 0, 0)
        };
        AutomationProperties.SetName(view, "Text of " + file.Name);
        Body.Children.Add(view);
        long shown = first.Next, total = first.Total;
        void Count()
        {
            Apply.Visibility = shown < total ? Visibility.Visible : Visibility.Collapsed;
            Status.Foreground = ColorOf("Soft");
            Status.Text = shown < total ? $"{shown:N0} of {total:N0} characters" : $"{total:N0} characters";
        }
        Count();
        more = async () =>
        {
            Apply.IsEnabled = false;
            try
            {
                var next = await chats.ProjectFileText(project, file.Id, shown, lifetime.Token);
                if (next.Text.Length == 0) total = shown;
                view.AppendText(next.Text);
                shown = next.Next;
                Count();
            }
            catch (Notice reason) { Warn(reason.Message); }
            catch (OperationCanceledException) { }
            finally { Apply.IsEnabled = true; }
        };
        Loaded += (_, _) => view.Focus();
        Closing += (_, _) => lifetime.Cancel();
    }
    readonly Func<Task> more;
    protected override void Commit() => _ = more();
}

public partial class MainWindow
{
    void ManageProject(string id)
    {
        if (Busy || exiting) return;
        var sheet = new ProjectSheet(this, chats, id);
        sheet.ShowDialog();
        if (sheet.Changed && !exiting) { LibraryChanged(); _ = RefreshIndex(true); }
    }
}
