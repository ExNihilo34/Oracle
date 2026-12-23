using System.Windows;

namespace OracleWindows;

public partial class MainWindow
{
    readonly LibraryCoordinator sync = new();
    bool projectsAvailable, chatsAvailable;
    long statusRevision;
    bool loadingIndex => sync.Running;
    void LibraryChanged() => sync.Invalidate();

    Task RefreshIndex(bool checkConnection = false, bool quiet = false)
    {
        if (exiting || Application.Current is App { LayoutOnly: true }) return Task.CompletedTask;
        return sync.Refresh(checkConnection, quiet, ReadLibrary);
    }

    async Task ReadLibrary(LibraryCoordinator.Request request)
    {
        if (exiting) return;
        UpdateProjectView(true);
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
                if (CanAnnounce()) SetStatus("Service offline. Press F5 to reconnect or start a local chat.", true);
                return;
            }
            if (!CanApply()) return;
            var token = lifetime.Token;
            // Each source can become usable while slower requests are outstanding.
            var list = LibraryCoordinator.Deliver(chats.Chats(token), rows =>
            {
                if (!CanApply()) return;
                summaries = rows; connected = chatsAvailable = true;
                IndexChats(); RestartHistorySearch(); Controls(); UpdateProjectView(true);
            }, _ =>
            {
                if (!CanApply()) return;
                connected = chatsAvailable = false;
                RestartHistorySearch();
            });
            var folders = LibraryCoordinator.Deliver(chats.Projects(token), rows =>
            {
                if (!CanApply()) return;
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
            if (UsingService) ServiceReady(false);
            if (!CanAnnounce()) return;
            if (!chatsAvailable || !projectsAvailable)
                SetStatus("Some records are unavailable. The last known list is kept. Press F5 to refresh.", true);
            else if (UsingService) ServiceReady();
        }
        catch (Exception ex) { if (CanApply() && CanAnnounce()) SetStatus(Friendly(ex), true); }
        finally { if (!exiting) { Controls(); UpdateProjectView(false); } }
    }

    void UpdateSummary(Conversation chat)
    {
        if (chat.ServiceId is not { Length: > 0 } id) return;
        int index = Array.FindIndex(summaries, c => c.Id == id);
        var next = new OracleChatSummary(id, chat.Title, chat.ProjectId, chat.Updated, chat.Pinned,
            index >= 0 ? summaries[index].Kind : "", chat.Generating);
        if (index >= 0) summaries[index] = next;
        else summaries = [next, .. summaries];
    }
}
