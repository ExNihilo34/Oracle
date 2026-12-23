namespace OracleWindows;

public partial class MainWindow
{
    // Changing a project thread's membership would discard thread metadata on the service.
    bool CanOfferMove(Conversation chat) =>
        chat.ServiceId is { Length: > 0 } id && (projects.Length > 0 || chat.ProjectId.Length != 0) &&
        summaries.Any(row => row.Id == id && row.Kind is "" or "chat");

    async void ChooseProject()
    {
        if (!CanOfferMove(current) || Busy || sharedPending || !connected || !projectsAvailable || !chatsAvailable) return;
        var chat = current;
        var origin = chat.ProjectId;
        var options = projects;
        var sheet = new ProjectMoveSheet(this, options, origin);
        if (sheet.ShowDialog() != true || sheet.Destination is not string target) return;
        if (target.Length > 0 && options.FirstOrDefault(p => p.Id == target)?.Name != ProjectName(target))
        {
            SetStatus("The project list changed. Check the project and try again.", true);
            return;
        }
        await MoveConversation(chat, origin, target);
    }

    internal async Task MoveConversation(Conversation chat, string origin, string target)
    {
        if (Busy || exiting || chat != current || sharedPending || chat.ServiceId is not { Length: > 0 } id) return;
        if (!connected || !projectsAvailable || !chatsAvailable || !CanOfferMove(chat) || chat.ProjectId != origin ||
            (target.Length != 0 && projects.Count(p => p.Id == target) != 1))
        {
            SetStatus("The chat or project list changed. Press F5 to check it before moving.", true);
            return;
        }
        var run = Begin("Moving chat…");
        try
        {
            var moved = await chats.MoveChat(id, origin, target, run.Token);
            if (exiting) return;
            LibraryChanged();
            // Only membership changed. Keep the loaded transcript, unsent attachment, draft,
            // scroll position and undo history on this very same conversation.
            chat.ProjectId = moved.ProjectId;
            chat.ProjectName = ProjectName(moved.ProjectId);
            UpdateSummary(chat);
            projects = projects.Select(p => p.Id == target ? p with { Chats = p.Chats + 1 } :
                p.Id == origin ? p with { Chats = Math.Max(0, p.Chats - 1) } : p).ToArray();
            ProjectLinks();
            UpdateThreadTitle();
            RenderHistory();
            SetStatus(target.Length == 0 ? "Moved to General chats." : "Moved to " + chat.ProjectName + ".");
        }
        catch (Exception ex)
        {
            if (!exiting) SetStatus((run.IsCancellationRequested ? "Stopped." : Friendly(ex)) +
                " Check the chat’s project before trying again.", true);
        }
        finally
        {
            Finish();
            if (!exiting) _ = RefreshIndex(quiet: true);
        }
    }
}
