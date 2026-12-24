using System.Windows;
using System.Windows.Controls;

namespace OracleWindows;

public partial class MainWindow
{
    bool sendingShared, stopping, sharedPending;
    bool sharedToolActive;
    TaskCompletionSource<bool>? sharedCompletion;
    bool CanDetachShared => sharedPending && pendingReply != "" && !stopping && !sharedToolActive && sendingDecision == null;
    async void ClearChatTools()
    {
        if (Busy || current.ServiceId is not { Length: > 0 } id) return;
        var request = Begin("Clearing chat permissions…");
        try
        {
            await chats.ClearTools(id, request.Token);
            Web.IsChecked = false; current.Search = false;
            SetStatus("Screen control and web permissions cleared for this chat.");
        }
        catch { SetStatus("Permissions were not confirmed off. Stop any running reply, then try again.", true); }
        finally { Finish(); }
    }
    void StopWaiting_Click(object sender, RoutedEventArgs e) => StopPending();

    async void StopPending() => await StopPendingAsync();
    async Task<bool> StopPendingAsync(bool confirmed = false)
    {
        if (Busy || stopping || !sharedPending || current.ServiceId is not { Length: > 0 } id) return false;
        string target = pendingReply;
        if (target == "") { SetStatus("Press F5 to check which reply is still running before stopping it.", true); return false; }
        if (!confirmed && !Sheet.Confirm(this, "Stop this chat’s current reply?", "This stops the current reply even if it started on another device.", "Stop reply")) return false;
        if (Busy || exiting || !sharedPending || target != pendingReply || current.ServiceId != id) return false;
        stopping = true;
        EndApprovalWatch();
        var request = Begin("Stopping the current reply…");
        try
        {
            await chats.Stop(id, request.Token, target);
            SetStatus("Stop requested. Checking this reply…");
            return true;
        }
        catch { SetStatus("Stop could not be confirmed. Check the service before continuing.", true); return false; }
        finally
        {
            stopping = false;
            Finish();
            if (!exiting && sharedPending && current.ServiceId == id) WatchPendingChat(current, id);
        }
    }
    async void StopOperation() => await StopOperationAsync();
    async Task<bool> StopOperationAsync()
    {
        if (stopping) return false;
        if (!sendingShared || current.ServiceId is not { Length: > 0 } id) { operation?.Cancel(); return true; }
        var active = operation;
        var cleanup = sharedCompletion;
        string? expected = pendingReply.Length == 0 ? null : pendingReply;
        stopping = true;
        EndApprovalWatch();
        SetStatus("Stopping Oracle…");
        try
        {
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(8));
            await chats.Stop(id, deadline.Token, expected);
            if (active == operation) active?.Cancel();
            // A confirmed Stop is not enough to close until Send has released
            // this reply's temporary web or screen permission.
            return cleanup == null || await cleanup.Task.WaitAsync(TimeSpan.FromSeconds(8));
        }
        catch
        {
            if (active == operation) SetStatus("Stop wasn’t confirmed. Check the service or try Stop again.", true);
            return false;
        }
        finally { stopping = false; }
    }

    void PreviewShared(Conversation chat, TextBox? live, string text)
    {
        if (exiting || stopping || !sharedPending || current != chat || live == null || PendingApproval != null ||
            chat.Turns.LastOrDefault() is not { InProgress: true } pending || Messages.Children.Count == 0 ||
            Messages.Children[^1] is not StackPanel row || !live.IsDescendantOf(row)) return;
        row.Tag = chat.Turns[^1] = pending with { Text = text };
        UpdateReplyText(live, text);
        if (follow) Reader.ScrollToEnd();
    }
    async Task SendShared(bool screen)
    {
        if (!loaded || Busy || !UsingService || OnPage || !connected || exiting) return;
        if (sharedPending)
        {
            SetStatus("A reply is still pending. Review any request, or press F5 to check its status.", true);
            return;
        }
        string text = Draft.Text.Trim();
        string? photo = current.PendingImage;
        if (photo != null && text.Length == 0) text = "Describe this picture.";
        if (text.Length == 0) return;
        if (Privacy.Secret(text)) { SetStatus("Remove private credentials before sending.", true); return; }
        if (toolsState?.Current is not { Usable: true } model)
        {
            SetStatus("Choose an available model in Models & tools.", true); Navigate("tools"); return;
        }
        if (photo != null && model.Vision == false) { SetStatus("Choose a vision model to send this picture.", true); return; }
        bool web = !screen && photo == null && Web.IsEnabled && Web.IsChecked == true;
        if (screen)
        {
            if (photo != null || toolsState is not { ReadyForScreen: true })
            { SetStatus("Open Models & tools to check screen control and test the model first.", true); return; }
            if (!Sheet.Confirm(this, "Enable screen control in this chat?",
                "Oracle can view and operate this PC using " + model.Name + ". Close private windows first. " +
                (model.Remote ? "Screen images go to a paired machine. " : "") +
                "Use Esc to stop. This setting applies to the chat until cleared after the reply. Don’t send another message here from a second device.", "Enable and send")) return;
        }
        if (web && !Sheet.Confirm(this, "Enable web search in this chat?",
            "Oracle may send search terms based on this conversation to public search providers. This applies to the chat until cleared after the reply. Use Parallel search for exact terms.", "Allow search")) return;

        var chat = current;
        var run = Begin("Connecting to Oracle…");
        // The service transport owns its timeout and distinguishes it from a confirmed Stop.
        run.CancelAfter(Timeout.InfiniteTimeSpan);
        bool accepted = false;
        bool completedSafely = false;
        var completion = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        TextBox? live = null;
        try
        {
            if (chat.ServiceId == "")
            {
                var created = await chats.CreateChat(chat.ProjectId, run.Token);
                ApplyChat(chat, created);
                run.Token.ThrowIfCancellationRequested();
            }
            pendingReply = "";
            sharedToolActive = web || screen;
            sharedCompletion = completion;
            sendingShared = true;
            void Progress(OracleChat snapshot)
            {
                if (exiting || current != chat || (snapshot.Pending && run.IsCancellationRequested)) return;
                sharedPending = snapshot.Pending;
                bool first = !accepted;
                if (first)
                {
                    LibraryChanged();
                    accepted = true; responding = true;
                    Draft.IsUndoEnabled = false; Draft.Clear(); Draft.IsUndoEnabled = true;
                    chat.PendingImage = null; DisplayImage();
                    Web.IsChecked = false; chat.Search = false;
                    chat.Updated = DateTimeOffset.UtcNow;
                }
                ShowSharedSnapshot(snapshot, first, ref live);
                if (first) { RenderHistory(); Controls(); }
                ShowToolState(snapshot);
            }
            void PreviewText(string text)
            {
                if (!run.IsCancellationRequested) PreviewShared(chat, live, text);
            }
            await chats.Send(chat.ServiceId!, text, web, screen, Progress, run.Token, photo, model.Id,
                ct => modelTools.VerifyDestination(model, ct, screen), attempt =>
                {
                    if (!exiting && !stopping && current == chat && !run.IsCancellationRequested) Reconnecting(attempt);
                }, previewServiceText ? PreviewText : null);
            completedSafely = true;
        }
        catch (Exception failure)
        {
            completedSafely = failure is OperationCanceledException && run.IsCancellationRequested;
            if (!exiting)
            {
                string explanation = failure is Notice ? Friendly(failure) : run.IsCancellationRequested ?
                    "Stop requested. Press F5 to check this chat." : Friendly(failure);
                if (web || screen) explanation += " Check chat permissions in the menu before continuing.";
                else if (accepted) explanation += " Press F5 to check the reply.";
                SetStatus(explanation, true);
            }
        }
        finally
        {
            EndApprovalWatch();
            sendingShared = responding = false;
            sharedCompletion = null;
            Finish();
            completion.TrySetResult(completedSafely);
            if (!exiting)
            {
                if (current == chat)
                {
                    EndSharedProgress(live);
                    if (follow) Draft.Focus();
                }
                await RefreshIndex(quiet: true);
            }
        }
    }
}
