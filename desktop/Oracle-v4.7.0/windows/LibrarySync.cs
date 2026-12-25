using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow
{
    readonly LibraryCoordinator sync = new();
    bool projectsAvailable, chatsAvailable;
    long statusRevision;
    bool loadingIndex => sync.Running;
    void LibraryChanged() => sync.Invalidate();

    readonly DispatcherTimer libraryPulse = new() { Interval = TimeSpan.FromSeconds(30) };
    void StartLibraryWatch()
    {
        libraryPulse.Tick += RefreshVisibleLibrary;
        Activated += RefreshVisibleLibrary;
        IsVisibleChanged += (_, _) => WatchVisibility();
        StateChanged += (_, _) => WatchVisibility();
        WatchVisibility();
        ListenForNews();
    }
    void WatchVisibility() => libraryPulse.IsEnabled =
        !exiting && loaded && IsVisible && WindowState != WindowState.Minimized;

    async void RefreshVisibleLibrary(object? sender, EventArgs e)
    {
        if (!libraryPulse.IsEnabled || exiting || loadingIndex || Busy || !IsEnabled || finding != null) return;
        try
        {
            // Activation must never launch or switch a service without a user action.
            if (!connected && await service.Probe(lifetime.Token) == null) return;
            if (!exiting && libraryPulse.IsEnabled && !loadingIndex && !Busy) await RefreshIndex(quiet: true);
        }
        catch (Exception error) when (error is OperationCanceledException or Notice or ObjectDisposedException) { }
    }

    Task RefreshIndex(bool checkConnection = false, bool quiet = false)
    {
        if (exiting || Application.Current is App { LayoutOnly: true }) return Task.CompletedTask;
        return sync.Refresh(checkConnection, quiet, ReadLibrary);
    }

    async Task ReadLibrary(LibraryCoordinator.Request request)
    {
        if (exiting) return;
        if (!request.Quiet) UpdateProjectView(true);
        var statusAtStart = statusRevision;
        bool CanAnnounce() => !request.Quiet && statusRevision == statusAtStart && !Busy;
        bool CanApply() => !exiting && sync.Current(request);
        try
        {
            if (request.Reconnect && !await ConnectService())
            {
                if (!CanApply()) return;
                connected = chatsAvailable = projectsAvailable = false;
                RestartHistorySearch();
                toolsState = null;
                if (CanAnnounce()) SetStatus(service.CompatibilityHint ?? "Service offline. Press F5 to reconnect or start a local chat.", true);
                return;
            }
            if (!CanApply()) return;
            var token = lifetime.Token;
            // Each source can become usable while slower requests are outstanding.
            var list = LibraryCoordinator.Deliver(chats.Chats(token), rows =>
            {
                if (!CanApply()) return;
                ApplyChatIndex(rows, request.Quiet);
                _ = CatchUp();
            }, _ =>
            {
                if (!CanApply()) return;
                connected = chatsAvailable = false;
                RestartHistorySearch();
            });
            var folders = LibraryCoordinator.Deliver(chats.Projects(token), rows =>
            {
                if (!CanApply()) return;
                if (request.Quiet && projectsAvailable && projects.SequenceEqual(rows)) return;
                projects = rows; projectsAvailable = true;
                IndexChats(); RenderHistory(); UpdateProjectView(true);
            }, _ => { if (CanApply()) projectsAvailable = false; });
            var models = LibraryCoordinator.Deliver(modelTools.Load(token), state =>
            {
                if (CanApply()) { toolsState = state; Controls(); }
            }, _ => { if (CanApply()) toolsState = null; });
            await Task.WhenAll(list, folders);
            if (CanApply()) UpdateProjectView(false);
            await models;
            if (!CanApply()) return;
            if (UsingService && !Busy) ServiceReady(false);
            if (!CanAnnounce()) return;
            if (!chatsAvailable || !projectsAvailable)
                SetStatus("Some records are unavailable. The last known list is kept. Press F5 to refresh.", true);
            else if (UsingService) ServiceReady();
        }
        catch (Exception ex) { if (CanApply() && CanAnnounce()) SetStatus(Friendly(ex), true); }
        finally { if (!exiting) { Controls(); UpdateProjectView(false); } }
    }

    void ApplyChatIndex(OracleChatSummary[] rows, bool quiet)
    {
        if (quiet && connected && chatsAvailable && summaries.SequenceEqual(rows)) return;
        summaries = rows;
        connected = chatsAvailable = true;
        // Update metadata in place. Reopening the active chat would reset the
        // reader and composer, even when only a different chat has changed.
        IndexChats();
        RestartHistorySearch();
        Controls();
        UpdateProjectView(true);
    }

    void UpdateSummary(Conversation chat)
    {
        if (chat.ServiceId is not { Length: > 0 } id) return;
        int index = Array.FindIndex(summaries, c => c.Id == id);
        var next = new OracleChatSummary(id, chat.Title, chat.ProjectId, chat.Updated, chat.Pinned,
            index >= 0 ? summaries[index].Kind : "", chat.Generating, chat.Asking);
        if (index >= 0) summaries[index] = next;
        else summaries = [next, .. summaries];
    }
}
