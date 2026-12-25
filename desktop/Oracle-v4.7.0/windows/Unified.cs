using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace OracleWindows;

public partial class MainWindow
{
    readonly OracleService service;
    readonly OracleChats chats;
    readonly ServiceToolsApi modelTools;
    readonly CancellationTokenSource lifetime = new();
    OracleChatSummary[] summaries = [];
    OracleProject[] projects = [];
    readonly Dictionary<string, Conversation> shared = [];
    ServiceToolsState? toolsState;
    bool connected;
    bool UsingService => current.ServiceId != null;
    bool OnPage => Pages.Content != null;
    ParallelSearchWindow? parallel;
    string? deferredPage;

    async Task<bool> ConnectService()
    {
        if (Application.Current is App { LayoutOnly: true }) return false;
        var token = lifetime.Token;
        if (await service.Probe(token) != null) return true;
        if (exiting || !service.CanStart()) return false;
        try
        {
            service.StartInstalled();
            SetStatus("Starting Oracle’s local service…");
            for (int i = 0; i < 32; i++)
            {
                await Task.Delay(350, token);
                if (await service.Probe(token) != null) return true;
            }
        }
        catch (Exception) { return false; }
        return false;
    }

    string ProjectName(string id) => projects.FirstOrDefault(p => p.Id == id)?.Name ?? "";
    void ProjectClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: string id } && loaded) OpenProject(id);
    }
    void ArrangeProjects(double height)
    {
        if (ProjectShelf == null) return;
        bool shelf = projects.Length > 0 && height >= 750 && string.IsNullOrEmpty(Filter.Text);
        ProjectShelf.Visibility = shelf ? Visibility.Visible : Visibility.Collapsed;
        ProjectNav.Visibility = shelf ? Visibility.Collapsed : Visibility.Visible;
    }
    void ProjectLinks()
    {
        ProjectCount.Text = projects.Length.ToString("N0");
        RecentProjects.ItemsSource = projects.OrderByDescending(p => p.Starred).ThenByDescending(p => p.Updated).Take(3).ToArray();
        ArrangeProjects(Surface.ActualHeight);
    }
    void IndexChats()
    {
        var keep = summaries.Select(c => c.Id).ToHashSet();
        foreach (var id in shared.Keys.ToList())
        {
            var old = shared[id];
            if (!keep.Contains(id)) old.Generating = old.Asking = false;
            if (old != current && !keep.Contains(id) && old.Draft == "" && old.PendingImage == null) shared.Remove(id);
        }
        foreach (var row in summaries)
        {
            if (!shared.TryGetValue(row.Id, out var c))
                shared[row.Id] = c = new() { ServiceId = row.Id, Search = false };
            c.Title = row.Title; c.ProjectId = row.ProjectId; c.ProjectName = ProjectName(row.ProjectId);
            c.Pinned = row.Starred; c.Updated = row.Updated; c.Generating = row.Generating; c.Asking = row.Asking;
        }
        ResumeSharedDrafts();
        ProjectLinks();
        if (UsingService && current.ServiceId != "") UpdateThreadTitle();
    }

    Conversation Fresh(string project = "") => (connected && session == null) || project != ""
        ? new() { ServiceId = "", ProjectId = project, ProjectName = ProjectName(project), Search = false }
        : new();
    void OpenRow(Conversation chat)
    {
        if (Busy && chat == current || !Free(() => OpenRow(chat))) return;
        if (chat.ServiceId is { Length: > 0 } id) OpenShared(id);
        else OpenConversation(chat);
    }
    async void OpenShared(string id)
    {
        if (Busy || !loaded || !shared.TryGetValue(id, out var chat)) return;
        var from = Pages.Content;
        var project = (from as ProjectPage)?.SelectedId;
        var request = Begin("Opening conversation…");
        OracleChat data;
        try { data = await chats.Chat(id, request.Token); request.Token.ThrowIfCancellationRequested(); }
        catch (Exception ex)
        {
            if (exiting || from != Pages.Content || project != (from as ProjectPage)?.SelectedId) return;
            string message = request.IsCancellationRequested ? "Stopped." : Friendly(ex);
            if (from is ProjectPage page) page.ShowOpenFailure(message);
            else { Back(); SetStatus(message, true); }
            return;
        }
        finally { Finish(); }
        if (exiting || from != Pages.Content || project != (from as ProjectPage)?.SelectedId) return;
        ApplyChat(chat, data); OpenConversation(chat);
        if (current == chat)
        {
            sharedPending = data.Pending;
            nextExpected = data.Pending && data.Waiting.Length > 0;
            if (data.Pending)
            {
                ShowToolState(data);
                WatchPendingChat(chat, id, data);
            }
            else if (data.Screen || data.Web) SetStatus("This chat has tool permissions. Use the menu to clear them, or review before sending.", true);
        }
    }
    void ApplyChat(Conversation chat, OracleChat data)
    {
        chat.ServiceId = data.Id;
        chat.Generating = data.Pending;
        chat.Asking &= data.Pending;
        chat.Title = data.Title; chat.ProjectId = data.ProjectId; chat.ProjectName = ProjectName(data.ProjectId);
        chat.Turns.Clear(); chat.Turns.AddRange(data.Turns);
        chat.Waiting = data.Waiting; chat.Folders = data.Folders; chat.Effort = data.Effort; chat.Council = data.Council;
        shared[data.Id] = chat;
        UpdateSummary(chat);
        if (chat == current)
        {
            if (data.Pending) nextExpected = data.Waiting.Length > 0;
            ShowWaiting();
        }
    }
    async void UpdateShared(string? title, bool? pin)
    {
        if (Busy || current.ServiceId is not { Length: > 0 } id) return;
        var run = Begin("Updating conversation…");
        try
        {
            await chats.UpdateChat(id, title, pin, run.Token);
            if (exiting) return;
            if (title != null) { current.Title = title; UpdateThreadTitle(); }
            if (pin != null) current.Pinned = pin.Value;
            LibraryChanged(); UpdateSummary(current);
            RenderHistory(); SetStatus("Chat updated.");
        }
        catch (Exception ex) { SetStatus(Friendly(ex), true); }
        finally { Finish(); }
    }
    void ServiceReady(bool announce = true)
    {
        Lamp.Fill = B(connected ? "Mint" : "Warn");
        var model = toolsState?.Current;
        string destination = model?.Destination ?? "Oracle";
        Connection.Text = connected ? destination : "Disconnected";
        Endpoint.Text = $"127.0.0.1:{workspacePort}";
        Intro.Text = current.ProjectName != "" ? "Project   /   " + current.ProjectName :
            model == null ? "Choose your model to begin" : $"{model.Name}   ·   {destination}";
        if (!announce) return;
        SetStatus(!connected ? "Service offline. Press F5 to reconnect." :
            model == null ? "Open Models & tools to choose a model." :
            current.Folders > 0 ? $"This chat works in {(current.Folders == 1 ? "a shared folder" : current.Folders + " shared folders")}. " +
                PermissionChoice.InFolders(PermissionMode) :
            model.Remote ? "Paired model   ·   Messages and attachments may go to another machine." :
            "Oracle can share work with paired machines. Choose Local models for PC-only processing.", !connected);
    }
    void UnifiedControls()
    {
        Models.Visibility = UsingService ? Visibility.Collapsed : Visibility.Visible;
        ServiceChoice.Visibility = UsingService ? Visibility.Visible : Visibility.Collapsed;
        ConnectionCaption.Text = UsingService ? "Oracle service   ·   Settings" : "Direct chat   ·   Settings";
        Web.Content = WebCaption(ComposerTools.ActualWidth);
        System.Windows.Automation.AutomationProperties.SetName(Web, WebPurpose);
        Web.ToolTip = !UsingService ? "Review public search terms before sending. This chat remembers your Web setting."
            : toolsState?.Web == true ? "Review web access before sending. Access ends after this reply."
            : "Enable web search in Models & tools to request a search for this reply.";
        ShowPermissions();
        ShowWaiting();
        if (!UsingService) return;
        var model = connected ? toolsState?.Current : null;
        ServiceLabel.Text = model?.Name ?? (connected ? "Choose a model" : "Models & tools");
        ServiceChoice.ToolTip = model == null ? "Open models and tools" : $"{model.Name}   ·   {model.Destination}\n{model.Details}";
        ServiceChoice.IsEnabled = !Busy || responding;
        Connect.Visibility = SelectHint.Visibility = Suggestions.Visibility = Setup.Visibility = Visibility.Collapsed;
        Starters.Visibility = connected ? Visibility.Visible : Visibility.Collapsed;
        Welcome.Text = current.ProjectName != "" ? current.ProjectName : "How can I help?";
        // During a reply a message waits its turn. A request has to be answered first.
        bool canWait = !sharedPending || PendingApproval == null && pendingReply != "" && !sharedToolActive && !queueing;
        Send.IsEnabled = Busy || (canWait && connected && (current.PendingImage != null || !string.IsNullOrWhiteSpace(Draft.Text)));
        Web.IsEnabled &= toolsState?.Web == true;
    }

    void Back()
    {
        bool modelsChanged = Pages.Content is ServiceTools;
        if (Pages.Content is IDisposable page) page.Dispose();
        Pages.Content = null; Pages.Visibility = Visibility.Collapsed; Stage.Visibility = Visibility.Visible;
        if (compact) SetPanel(false);
        if (loaded) Draft.Focus();
        if (modelsChanged && !exiting) _ = RefreshIndex();
        else _ = CatchUp(); // (What came while the page was in front of the chat.)
        ShowAsking();
    }
    void ShowContent(UserControl page)
    {
        // Nobody should be heard while the message box is out of sight.
        if (dictation != null) _ = FinishDictation(false);
        talk?.End();
        Back();
        if (focusMode) ToggleFocus(null, null);
        Stage.Visibility = Visibility.Collapsed;
        Pages.Content = page; Pages.Visibility = Visibility.Visible;
        ShowAsking();
        page.MoveFocus(new TraversalRequest(FocusNavigationDirection.First));
    }
    void ParallelSearch()
    {
        if (parallel == null)
        {
            parallel = new ParallelSearchWindow(this, service);
            parallel.Closed += (_, _) => parallel = null;
            parallel.Show();
        }
        else { parallel.WindowState = WindowState.Normal; parallel.Activate(); }
    }
    internal void Navigate(string page)
    {
        if (!loaded) { deferredPage = page; return; }
        if (page == "search") { ParallelSearch(); return; }
        if (!Free(() => Navigate(page))) return;
        if (page == "machines")
        {
            var panel = new MachinePage(service, Back, () => Navigate("tools"), () => NewChat(null, null), () =>
            {
                if (workspacePort == OracleService.DefaultPort) new DelphiAdmin(this).ShowDialog();
                else MessageBox.Show(this, "Server mode is available in the main Oracle profile.", "Delphi – Oracle");
            });
            ShowContent(panel); panel.Resume();
        }
        else if (page == "projects") ShowProjects("");
        else if (page is "local" or "service")
        {
            var next = page == "service" ? new Conversation { ServiceId = "", Search = false } : new Conversation();
            OpenConversation(next);
            if (current == next && page == "service" && !connected) _ = RefreshIndex(true);
            if (current == next && page == "local" && !connected) _ = ReadModels();
        }
        else
        {
            var tools = new ServiceTools(service, Back, () => Navigate("machines"), ParallelSearch, () => _ = RefreshIndex(), OpenModelStore);
            ShowContent(tools); tools.Resume();
        }
    }
    void OpenProject(string id) { if (Free(() => ShowProjects(id))) ShowProjects(id); }
    void ShowProjects(string id)
    {
        var page = new ProjectPage(projects, summaries, id, Back, CreateProject, OpenShared,
            project =>
            {
                if (!Busy && projectsAvailable && chatsAvailable && projects.Any(p => p.Id == project))
                    OpenConversation(Fresh(project));
            }, RefreshProjects, ManageProject);
        ShowContent(page);
        UpdateProjectView(loadingIndex);
    }
    void RefreshProjects()
    {
        if (Pages.Content is ProjectPage && !Busy && !loadingIndex) _ = RefreshIndex(true);
    }
    void UpdateProjectView(bool refreshing)
    {
        if (!exiting && Pages.Content is ProjectPage view)
            view.RefreshData(projects, summaries, projectsAvailable, chatsAvailable, refreshing);
    }
    async void CreateProject()
    {
        if (Busy || !projectsAvailable || !chatsAvailable) return;
        var sheet = new NameSheet(this, "", true);
        if (sheet.ShowDialog() != true || Busy) return;
        var from = Pages.Content;
        var run = Begin("Creating project…");
        try
        {
            var next = await chats.CreateProject(sheet.Result, run.Token);
            LibraryChanged();
            projects = projects.Append(next).DistinctBy(p => p.Id).ToArray();
            ProjectLinks();
            if (!exiting && Pages.Content == from) ShowProjects(next.Id);
        }
        catch (Exception ex) { if (!exiting) MessageBox.Show(this, Friendly(ex), "Projects – Oracle"); }
        finally { Finish(); }
    }
}
