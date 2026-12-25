using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using Microsoft.Win32;

namespace OracleWindows;

// Which folders this chat may work in. Oracle asks before it changes a file there, unless Auto is
// on; the rules are the service's. Nothing changes until Save.
internal sealed class ChatFoldersSheet : Sheet
{
    readonly OracleChats chats;
    readonly MachineLinks links;
    readonly CancellationTokenSource lifetime = new();
    readonly StackPanel list = new();
    readonly Dictionary<string, CheckBox> boxes = [];
    readonly HashSet<string> chosen;
    readonly string project;
    readonly bool linked;
    readonly Button add;
    bool busy, closed;
    internal string[] Folders => [.. chosen];

    internal ChatFoldersSheet(Window owner, OracleChats chats, MachineLinks links, string[] on, string project, bool linked)
        : base(owner, "Folders for this chat", "Save", 560)
    {
        this.chats = chats; this.links = links; this.project = project; this.linked = linked;
        chosen = [.. on];
        Apply.IsEnabled = false;
        Body.Children.Add(Note("Oracle can work with the files in the folders you switch on here. It asks before it changes, moves or deletes a file. With Auto on, small changes don’t ask.", 14, "Ink"));
        AutomationProperties.SetLiveSetting(list, AutomationLiveSetting.Polite);
        list.Margin = new Thickness(0, 8, 0, 6);
        list.Children.Add(Note("Loading your folders…"));
        Body.Children.Add(list);
        add = ActionButton("Add a folder on this PC…", (_, _) => _ = AddFolder());
        add.Style = (Style)FindResource("Quiet");
        add.HorizontalAlignment = HorizontalAlignment.Left;
        add.Margin = new Thickness(0, 4, 0, 0);
        Body.Children.Add(add);
        Loaded += (_, _) => { Dismiss.Focus(); _ = Load(""); };
        Closing += (_, _) => { closed = true; lifetime.Cancel(); };
    }

    internal void Present(IReadOnlyList<SharedFolder> folders)
    {
        list.Children.Clear();
        boxes.Clear();
        // A folder that was removed can't stay switched on.
        chosen.IntersectWith(folders.Select(folder => folder.Id));
        foreach (var folder in folders)
        {
            bool fromProject = project.Length > 0 && folder.Projects.Contains(project);
            var text = new StackPanel();
            var name = Note(folder.Name, 15, "Ink");
            var about = Note(string.Join("   ·   ", new[] { folder.Access, folder.Where,
                fromProject ? "On for the whole project" : folder.Exists ? "" : "Not found right now" }.Where(part => part.Length > 0)), 13);
            name.Margin = about.Margin = new Thickness(0);
            text.Children.Add(name); text.Children.Add(about);
            var box = new CheckBox
            {
                Content = text, IsChecked = fromProject || chosen.Contains(folder.Id), Margin = new Thickness(0, 7, 0, 7),
                // One that is on can always be switched off, also when its machine is away.
                IsEnabled = !fromProject && (folder.Exists || chosen.Contains(folder.Id)), Tag = folder.Id
            };
            AutomationProperties.SetName(box, folder.Name + ". " + about.Text);
            box.Checked += (_, _) => chosen.Add(folder.Id);
            box.Unchecked += (_, _) => chosen.Remove(folder.Id);
            boxes[folder.Id] = box;
            list.Children.Add(box);
        }
        if (folders.Count == 0)
            list.Children.Add(Note("No folders yet. Add one below. Oracle can use only the folders you add."));
        Apply.IsEnabled = !busy;
    }

    async Task Load(string added)
    {
        try
        {
            var folders = await chats.SharedFolders(lifetime.Token);
            // Added on this PC while another machine keeps the chats: that machine lists it a moment later.
            for (int i = 0; added.Length > 0 && !folders.Any(f => Same(f.Id, added)) && i < 12; i++)
            {
                await Task.Delay(1000, lifetime.Token);
                folders = await chats.SharedFolders(lifetime.Token);
            }
            if (closed) return;
            var fresh = added.Length == 0 ? null : folders.FirstOrDefault(f => Same(f.Id, added));
            if (fresh != null) chosen.Add(fresh.Id);
            Present(folders);
            if (fresh != null) { Status.Foreground = ColorOf("Soft"); Status.Text = $"“{fresh.Name}” was added. Save to use it in this chat."; }
            else if (added.Length > 0) Warn("The folder was added on this PC. The machine that keeps your chats doesn’t show it yet. Open Folders again in a minute.");
        }
        catch (Notice reason)
        {
            if (closed) return;
            list.Children.Clear();
            list.Children.Add(Note(reason.Message, 14, "Warn"));
            Apply.IsEnabled = false;
        }
        catch (OperationCanceledException) { }
    }
    static bool Same(string id, string added) => id == added || id.EndsWith("." + added, StringComparison.Ordinal);

    async Task AddFolder()
    {
        if (busy || closed) return;
        busy = true;
        add.IsEnabled = Apply.IsEnabled = false;
        try
        {
            var state = await links.FolderState(lifetime.Token);
            if (closed) return;
            if (linked && !state.Lending)
            {
                Warn("Your chats live on another machine, and it can’t use this PC yet. Open Machines, choose “Let another machine use this PC”, then add the folder.");
                return;
            }
            var pick = new OpenFolderDialog { Title = "Choose a folder Oracle may work in", Multiselect = false };
            if (pick.ShowDialog(this) != true) return;
            bool share = linked && !state.Shared;
            var access = new FolderAccessSheet(this, pick.FolderName, share);
            if (access.ShowDialog() != true || closed) return;
            Status.Foreground = ColorOf("Soft");
            Status.Text = "Adding the folder…";
            var added = await links.AddFolder(pick.FolderName, access.Edit, share, lifetime.Token);
            if (!closed) { Status.Text = ""; await Load(added.Added); }
        }
        catch (Notice reason) { if (!closed) Warn(reason.Message); }
        catch (OperationCanceledException) { }
        finally
        {
            busy = false;
            if (!closed) { add.IsEnabled = true; Apply.IsEnabled = boxes.Count > 0; }
        }
    }

    protected override void Commit() { if (!busy && !closed) DialogResult = true; }
}

// How much the model thinks before it answers, for one chat.
internal sealed class ThinkingSheet : Sheet
{
    internal string Level { get; private set; }

    internal ThinkingSheet(Window owner, string[] offered, string now) : base(owner, "Thinking", "Use this level", 560)
    {
        Level = now;
        foreach (string level in offered)
        {
            var (label, help) = ThinkingLevels.Words(level);
            var text = new StackPanel();
            var name = Note(label, 15, "Ink");
            var about = Note(help, 13);
            name.Margin = about.Margin = new Thickness(0);
            text.Children.Add(name); text.Children.Add(about);
            var option = new RadioButton
            {
                Style = (Style)FindResource("DestinationChoice"), GroupName = "Thinking", Tag = level, Content = text, IsChecked = level == now,
                HorizontalContentAlignment = HorizontalAlignment.Stretch, Margin = new Thickness(0, 6, 0, 2)
            };
            AutomationProperties.SetName(option, label + ". " + help);
            option.Checked += (_, _) => Level = level;
            Body.Children.Add(option);
        }
        Body.Children.Add(Note(ThinkingLevels.Footnote, 13));
    }
}

// How much Oracle may do in a new folder. Read only unless the person picks more.
internal sealed class FolderAccessSheet : Sheet
{
    readonly RadioButton edit;
    internal bool Edit => edit.IsChecked == true;

    internal FolderAccessSheet(Window owner, string path, bool share) : base(owner, "What may Oracle do here?", "Add folder", share ? 500 : 420)
    {
        Body.Children.Add(Note(path, 14, "Ink"));
        RadioButton Option(string title, string help, bool on)
        {
            var text = new StackPanel();
            var name = Note(title, 15, "Ink");
            var about = Note(help, 13);
            name.Margin = about.Margin = new Thickness(0);
            text.Children.Add(name); text.Children.Add(about);
            var option = new RadioButton
            {
                Style = (Style)FindResource("DestinationChoice"), GroupName = "FolderAccess", Content = text, IsChecked = on,
                HorizontalContentAlignment = HorizontalAlignment.Stretch, Margin = new Thickness(0, 8, 0, 0)
            };
            AutomationProperties.SetName(option, title + ". " + help);
            Body.Children.Add(option);
            return option;
        }
        Option("Read only", "Oracle can look at the files but never change them.", true);
        edit = Option("Read and edit", "Oracle can also make, change, move and delete files, and asks first. Earlier versions are kept for 7 days.", false);
        if (share)
            Body.Children.Add(Note("Your chats live on another machine. Adding this folder also lets your paired machines work in the folders you add on this PC.", 14, "Warn"));
    }
}

public partial class MainWindow
{
    internal bool CanChooseFolders => UsingService && connected && !Busy && !sharedPending && !OnPage && !current.Earlier && !current.Archived;
    internal string FolderCount => (current.ServiceId is { Length: > 0 } ? current.Folders : current.NewFolders.Length) is > 0 and var n ? n == 1 ? "1 on" : n + " on" : "";

    async void ChooseFolders()
    {
        if (!CanChooseFolders || exiting) return;
        var chat = current;
        string[] before = chat.NewFolders;
        if (chat.ServiceId is { Length: > 0 } id)
        {
            var read = Begin("Checking this chat’s folders…");
            try { before = await chats.ChatFolders(id, read.Token); }
            catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex), true); return; }
            finally { Finish(); }
            if (exiting || chat != current) return;
            SetStatus("Choose the folders for this chat.");
        }
        using var links = new MachineLinks(service);
        var sheet = new ChatFoldersSheet(this, chats, links, before, chat.ProjectId, toolsState?.Linked == true);
        if (sheet.ShowDialog() != true || exiting || chat != current) return;
        await SaveFolders(chat, before, sheet.Folders);
    }

    internal async Task SaveFolders(Conversation chat, string[] before, string[] folders)
    {
        if (folders.ToHashSet().SetEquals(before)) return;
        if (chat.ServiceId is not { Length: > 0 } id) chat.NewFolders = folders; // Sent when the chat starts.
        else
        {
            var run = Begin("Changing this chat’s folders…");
            try
            {
                var saved = await chats.SetFolders(id, before, folders, run.Token);
                if (exiting) return;
                chat.Folders = saved.Folders;
            }
            catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex), true); return; }
            finally { Finish(); }
        }
        if (chat == current && !exiting)
            SetStatus(folders.Length == 0 ? "This chat uses no shared folders." :
                (folders.Length == 1 ? "This chat can use 1 folder. " : $"This chat can use {folders.Length} folders. ") +
                (AutoOn ? "Auto allows small changes and asks about the rest." : "Oracle asks before it changes a file."));
    }

    async void ChooseThinking()
    {
        if (!CanChooseFolders || exiting || toolsState?.Levels is not { Length: > 0 } levels) return;
        var chat = current;
        string shown = ThinkingLevels.Shown(chat.Effort, levels);
        var sheet = new ThinkingSheet(this, levels, shown);
        if (sheet.ShowDialog() != true || exiting || chat != current || sheet.Level == shown) return;
        await SaveThinking(chat, sheet.Level);
    }

    internal async Task SaveThinking(Conversation chat, string level)
    {
        if (chat.ServiceId is not { Length: > 0 } id) chat.Effort = level; // Sent when the chat starts.
        else
        {
            var run = Begin("Changing the thinking level…");
            try { chat.Effort = await chats.SetEffort(id, level, run.Token); }
            catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex), true); return; }
            finally { Finish(); }
        }
        if (chat == current && !exiting) SetStatus($"Thinking: {ThinkingLevels.Words(level).Label}. {ThinkingLevels.Words(level).Help}.");
    }

    // Undo from the steps below a reply. The row says what happened, and the service keeps the record.
    async void UndoChange(Button button, string change, string id)
    {
        if (exiting || Busy || !UsingService || current.ServiceId != id) return;
        if (!connected) { SetStatus("Press F5 to connect to Oracle first.", true); return; }
        if (!Sheet.Confirm(this, "Undo this change?", "The file or folder goes back to how it was before this change.", "Undo")) return;
        if (exiting || Busy || current.ServiceId != id) return;
        var run = Begin("Undoing the change…");
        try
        {
            await chats.Undo(change, run.Token);
            if (exiting) return;
            button.IsEnabled = false; button.Content = "Undone";
            SetStatus("Undone.");
        }
        catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex), true); }
        finally { Finish(); }
    }

    async void ChangeVersion(MessageVersion version, int step)
    {
        if (Busy || exiting || sharedPending || OnPage || current.ServiceId is not { Length: > 0 } id) return;
        if (!connected) { SetStatus("Press F5 to connect to Oracle first.", true); return; }
        var chat = current;
        var run = Begin("Opening the other version…");
        try
        {
            var shown = await chats.ShowVersion(id, version, version.Index + step, run.Token);
            if (exiting || chat != current) return;
            ApplyChat(chat, shown);
            LibraryChanged();
            RenderMessages(follow ? null : Reader.VerticalOffset);
            SetStatus($"Version {version.Index + step + 1} of {version.Count}.");
        }
        catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex), true); }
        finally { Finish(); }
    }

    bool CanTryAgain => UsingService && connected && !sharedPending && current is { ServiceId.Length: > 0, Waiting.Length: 0 };

    async Task RetryShared()
    {
        if (!loaded || Busy || OnPage || exiting || !CanTryAgain || current.ServiceId is not { } id) return;
        if (toolsState?.Current is not { Usable: true } model)
        {
            SetStatus("Choose an available model in Models & tools.", true); Navigate("tools"); return;
        }
        var chat = current;
        var run = Begin("Asking Oracle to answer again…");
        bool started = false;
        try
        {
            await chats.Regenerate(id, model.Id, ct => modelTools.VerifyDestination(model, ct), run.Token);
            started = true;
        }
        catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex) + " Press F5 to check the reply.", true); }
        finally { Finish(); }
        if (started && !exiting && chat == current) { LibraryChanged(); FollowNext(chat, id); }
    }
}
