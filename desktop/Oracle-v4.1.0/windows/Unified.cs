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
    bool connected, loadingIndex;
    bool UsingService => current.ServiceId != null;
    bool OnPage => Pages.Content != null;
    ParallelSearchWindow? parallel;
    CancellationTokenSource? finding;
    HashSet<string>? hits;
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

    async Task RefreshIndex(bool checkConnection = false)
    {
        if (loadingIndex || exiting || Application.Current is App { LayoutOnly: true }) return;
        loadingIndex = true;
        try
        {
            if (checkConnection && !await ConnectService())
            {
                connected = false;
                SetStatus("Oracle service offline. Local chats are available. Press F5 to reconnect.", true);
                return;
            }
            var token = lifetime.Token;
            var list = chats.Chats(token);
            var folders = chats.Projects(token);
            var models = modelTools.Load(token);
            try { await Task.WhenAll(list, folders, models); }
            catch when (!exiting) { /* Individual collections can still be used. */ }
            if (exiting) return;
            if (list.IsCompletedSuccessfully) summaries = list.Result;
            if (folders.IsCompletedSuccessfully) projects = folders.Result;
            toolsState = models.IsCompletedSuccessfully ? models.Result : null;
            connected = list.IsCompletedSuccessfully;
            IndexChats();
            RenderHistory();
            if (UsingService && !Busy) ServiceReady();
            if (!connected || !folders.IsCompletedSuccessfully)
                SetStatus("Some Oracle records are unavailable. Press F5 to refresh.", true);
        }
        catch (Exception ex) { if (!exiting) SetStatus(Friendly(ex), true); }
        finally { loadingIndex = false; if (!exiting) Controls(); }
    }

    string ProjectName(string id) => projects.FirstOrDefault(p => p.Id == id)?.Name ?? "";
    void ProjectClick(object sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: string id } && loaded && !Busy) ShowProjects(id);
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
            if (old != current && !keep.Contains(id) && old.Draft == "" && old.PendingImage == null) shared.Remove(id);
        }
        foreach (var row in summaries)
        {
            if (!shared.TryGetValue(row.Id, out var c))
                shared[row.Id] = c = new() { ServiceId = row.Id, Search = false };
            c.Title = row.Title; c.ProjectId = row.ProjectId; c.ProjectName = ProjectName(row.ProjectId);
            c.Pinned = row.Starred; c.Updated = row.Updated;
        }
        ProjectLinks();
        if (UsingService && current.ServiceId != "") ThreadTitle.Text = current.Title;
    }

    async void SearchService()
    {
        if (!connected || CurrentScope is HistoryScope.Archive or HistoryScope.Earlier) return;
        string query = Filter.Text.Trim();
        if (query.Length == 0 || Privacy.Secret(query)) return;
        finding?.Cancel();
        using var request = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
        finding = request;
        try
        {
            var results = await chats.Search(query, request.Token);
            if (request.IsCancellationRequested || exiting || Filter.Text.Trim() != query) return;
            hits = results; RenderHistory();
        }
        catch (Exception) { if (!exiting && !request.IsCancellationRequested) SetStatus("Showing title and local matches. Full search is unavailable."); }
        finally { if (finding == request) finding = null; }
    }

    Conversation Fresh(string project = "") => (connected && session == null) || project != ""
        ? new() { ServiceId = "", ProjectId = project, ProjectName = ProjectName(project), Search = false }
        : new();
    void OpenRow(Conversation chat)
    {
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
            if (!exiting) { Back(); SetStatus(request.IsCancellationRequested ? "Stopped." : Friendly(ex), true); }
            return;
        }
        finally { Finish(); }
        if (exiting || from != Pages.Content || project != (from as ProjectPage)?.SelectedId) return;
        ApplyChat(chat, data); OpenConversation(chat);
        if (current == chat)
        {
            sharedPending = data.Pending;
            if (data.Pending) SetStatus("A reply is in progress. Press F5 to refresh or open the menu to stop it.");
            else if (data.Screen || data.Web) SetStatus("This chat has tool permissions. Use the menu to clear them, or review before sending.", true);
        }
    }
    void ApplyChat(Conversation chat, OracleChat data)
    {
        chat.ServiceId = data.Id;
        chat.Title = data.Title; chat.ProjectId = data.ProjectId; chat.ProjectName = ProjectName(data.ProjectId);
        chat.Turns.Clear(); chat.Turns.AddRange(data.Turns);
        shared[data.Id] = chat;
    }
    async void UpdateShared(string? title, bool? pin)
    {
        if (Busy || current.ServiceId is not { Length: > 0 } id) return;
        var run = Begin("Updating conversation…");
        try
        {
            await chats.UpdateChat(id, title, pin, run.Token);
            if (exiting) return;
            if (title != null) { current.Title = title; ThreadTitle.Text = title; ThreadTitle.ToolTip = title; }
            if (pin != null) current.Pinned = pin.Value;
            RenderHistory(); SetStatus("Chat updated.");
        }
        catch (Exception ex) { SetStatus(Friendly(ex), true); }
        finally { Finish(); }
    }
    void ServiceReady()
    {
        Lamp.Fill = B(connected ? "Mint" : "Warn");
        var model = toolsState?.Current;
        string destination = model?.Destination ?? "Oracle";
        Connection.Text = connected ? destination : "Disconnected";
        Endpoint.Text = $"127.0.0.1:{workspacePort}";
        Intro.Text = current.ProjectName != "" ? "Project   /   " + current.ProjectName :
            model == null ? "Choose your model to begin" : $"{model.Name}   ·   {destination}";
        SetStatus(!connected ? "Service offline. Press F5 to reconnect." :
            model == null ? "Open Models & tools to choose a model." :
            model.Remote ? "Paired model   ·   Messages and attachments may go to another machine." :
            "Oracle can share work with paired machines. Choose Local models for PC-only processing.", !connected);
    }
    void UnifiedControls()
    {
        Models.Visibility = UsingService ? Visibility.Collapsed : Visibility.Visible;
        ServiceChoice.Visibility = UsingService ? Visibility.Visible : Visibility.Collapsed;
        Web.ToolTip = UsingService ? "Review public search access for this chat before sending" :
            "Review the exact public search terms or send without searching";
        if (!UsingService) return;
        var model = toolsState?.Current;
        ServiceLabel.Text = (model?.Name ?? "Choose a model") + "   ⌄";
        ServiceChoice.ToolTip = model?.Details ?? "Open models and tools";
        ServiceChoice.IsEnabled = !Busy;
        Connect.Visibility = SelectHint.Visibility = Suggestions.Visibility = Setup.Visibility = Visibility.Collapsed;
        Starters.Visibility = connected ? Visibility.Visible : Visibility.Collapsed;
        Welcome.Text = current.ProjectName != "" ? current.ProjectName : "How can I help?";
        Send.IsEnabled = Busy || (connected && (current.PendingImage != null || !string.IsNullOrWhiteSpace(Draft.Text)));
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
    }
    void ShowContent(UserControl page)
    {
        Back();
        if (focusMode) ToggleFocus(null, null);
        Stage.Visibility = Visibility.Collapsed;
        Pages.Content = page; Pages.Visibility = Visibility.Visible;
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
        if (Busy) { SetStatus("Wait for the reply or stop it before switching pages."); return; }
        if (page == "delphi")
        {
            var panel = new DelphiPage(service, Back, () => Navigate("tools"), () => NewChat(null, null), () =>
            {
                if (workspacePort == OracleService.DefaultPort) new DelphiAdmin(this).ShowDialog();
                else MessageBox.Show(this, "Server mode is available in the main Oracle profile.", "Delphi – Oracle");
            });
            ShowContent(panel); panel.Resume();
        }
        else if (page == "projects") ShowProjects("");
        else if (page == "local") { Back(); OpenConversation(new()); }
        else
        {
            var tools = new ServiceTools(service, Back, () => Navigate("delphi"), ParallelSearch, () => _ = RefreshIndex());
            ShowContent(tools); tools.Resume();
        }
    }
    void ShowProjects(string id) => ShowContent(new ProjectPage(projects, summaries, id, Back, CreateProject,
        OpenShared, project => { if (!Busy) OpenConversation(Fresh(project)); }, async () =>
        {
            if (Pages.Content is not ProjectPage active || loadingIndex || Busy) return;
            await RefreshIndex(true);
            if (Pages.Content == active && !exiting) ShowProjects(active.SelectedId);
        }));
    async void CreateProject()
    {
        if (Busy) return;
        var sheet = new NameSheet(this, "", true);
        if (sheet.ShowDialog() != true || Busy) return;
        var from = Pages.Content;
        var run = Begin("Creating project…");
        try
        {
            var next = await chats.CreateProject(sheet.Result, run.Token);
            projects = projects.Append(next).DistinctBy(p => p.Id).ToArray();
            ProjectLinks();
            if (!exiting && Pages.Content == from) ShowProjects(next.Id);
        }
        catch (Exception ex) { if (!exiting) MessageBox.Show(this, Friendly(ex), "Projects – Oracle"); }
        finally { Finish(); }
    }
}
