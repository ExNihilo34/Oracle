using System.Net.Http;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;

namespace OracleWindows;

internal sealed partial class OracleChats
{
    // Stop without a receipt is valid only while a live Send is still preparing
    // its request. Never turn a lost submission into an unqualified chat Stop.
    internal async Task<string?> StopOwned(string id, string? expected, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (!sending.TryGetValue(id, out var flight)) throw new Notice(Changed);
        bool cancel;
        lock (flight)
        {
            cancel = !flight.Submitted;
            if (cancel && expected != null) throw new Notice(Changed);
            if (cancel) flight.Stopping = true;
        }
        if (cancel)
        {
            try { flight.Operation.Cancel(); } catch (ObjectDisposedException) { }
            return null;
        }
        var receipt = await flight.Accepted.Task.WaitAsync(token);
        if (receipt == null || expected != null && receipt.Reply != expected ||
            !sending.TryGetValue(id, out var live) || live != flight) throw new Notice(Changed);
        await Stop(id, token, receipt.Reply);
        return receipt.Reply;
    }

    // The stop endpoint returns OK even when it found nothing to stop. Read
    // back the exact saved reply before closing. A different generation or
    // queue must never inherit a cleanup write intended for this one.
    internal async Task<OracleChat> StoppedReply(string id, string reply, OracleChat? permissions, CancellationToken token)
    {
        string path = "api/chats/" + Id(id);
        OracleChat Final(JsonElement root)
        {
            var rows = root.GetProperty("messages");
            int count = rows.GetArrayLength();
            if (count == 0 || Field(rows[count - 1], "id") != reply || Field(rows[count - 1], "role") != "assistant" ||
                Rows(rows, 20000).Count(row => Field(row, "id") == reply) != 1 ||
                root.TryGetProperty("queue", out var queue) && queue.GetArrayLength() != 0) throw new Notice(Changed);
            var snapshot = ReadChat(root, id);
            if (snapshot.Pending) throw new Notice(Changed);
            return snapshot;
        }
        await ConfirmService(token);
        var stopped = await Request(HttpMethod.Get, path, null, Final, token, MaxChatBytes);
        if (!stopped.Web && !stopped.Screen) return stopped;
        // Only a reopened reply needs an explicit cleanup here. A local Send
        // owns its permission and must never have a failed PATCH replayed.
        if (permissions == null || permissions.Id != id || permissions.PendingMessageId != reply ||
            permissions.Web != stopped.Web || permissions.Screen != stopped.Screen || sending.ContainsKey(id))
            throw new Notice(ReleaseFailed);
        var tools = new Dictionary<string, bool>();
        if (stopped.Web) tools["web"] = false;
        if (stopped.Screen) tools["screen"] = false;
        var body = new { tools };
        var cleared = await Request(HttpMethod.Patch, path, body, Final, token, MaxChatBytes);
        if (cleared.Web || cleared.Screen) throw new Notice(ReleaseFailed);
        return cleared;
    }
}

public partial class MainWindow
{
    bool sendingShared, stopping, sharedPending;
    bool sharedToolActive;
    TaskCompletionSource<bool>? sharedCompletion;
    bool CanDetachShared => sharedPending && pendingReply != "" && !stopping && !sharedToolActive && sendingDecision == null;
    async void ClearChatTools()
    {
        if (Busy || current.ServiceId is not { Length: > 0 } id) return;
        if (sharedPending || stopping)
        {
            SetStatus("Stop the reply or wait for it to finish before clearing permissions.", true);
            return;
        }
        var request = Begin("Clearing chat permissions…");
        try
        {
            if ((await chats.Chat(id, request.Token)).Pending) throw new Notice("A reply is running.");
            await chats.ClearTools(id, request.Token);
            sharedToolActive = false; Web.IsChecked = false; current.Search = false;
            SetStatus("Screen control and web permissions cleared for this chat.");
        }
        catch { SetStatus("Permissions were not confirmed off. Stop any running reply, then try again.", true); }
        finally { Finish(); }
    }
    void StopWaiting_Click(object sender, RoutedEventArgs e) => StopPending();

    void DisplayStopped(OracleChat snapshot)
    {
        sharedPending = false;
        ApplyChat(current, snapshot);
        ShowToolState(snapshot);
        RenderMessages(follow ? null : Reader.VerticalOffset);
        RenderHistory();
    }

    async void StopPending() => await StopPendingAsync();
    async Task<bool> StopPendingAsync(bool confirmed = false)
    {
        if (Busy || stopping || !sharedPending || current.ServiceId is not { Length: > 0 } id) return false;
        string target = pendingReply;
        if (target == "") { SetStatus("Press F5 to check which reply is still running before stopping it.", true); return false; }
        if (!confirmed && !Sheet.Confirm(this, "Stop this chat’s current reply?",
            "This stops the current reply even if it started on another device." +
            (sharedToolActive ? " Oracle will clear its web or screen access after it stops." : ""), "Stop reply")) return false;
        if (Busy || exiting || !sharedPending || target != pendingReply || current.ServiceId != id) return false;
        stopping = true;
        EndApprovalWatch();
        var request = Begin("Stopping the current reply…");
        try
        {
            var permissions = sharedToolActive ? await chats.Chat(id, request.Token) : null;
            if (permissions != null && permissions.PendingMessageId != target) throw new Notice("The reply changed.");
            await chats.Stop(id, request.Token, target);
            SetStatus("Checking the saved reply and its permissions…");
            var final = await chats.StoppedReply(id, target, permissions, request.Token);
            if (exiting || pendingReply != target || current.ServiceId != id) return false;
            DisplayStopped(final);
            return true;
        }
        catch { SetStatus("Stop or permission cleanup could not be confirmed. Check this chat before continuing.", true); return false; }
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
        var owner = current;
        stopping = true;
        EndApprovalWatch();
        SetStatus("Stopping Oracle…");
        try
        {
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(8));
            var target = await chats.StopOwned(id, pendingReply == "" ? null : pendingReply, deadline.Token);
            if (active == operation) active?.Cancel();
            // A confirmed Stop is not enough to close until Send has released
            // this reply's temporary web or screen permission.
            if (cleanup == null || !await cleanup.Task.WaitAsync(TimeSpan.FromSeconds(16))) return false;
            if (exiting || current != owner || current.ServiceId != id || Busy) return false;
            if (target == null || !sharedPending) return true;
            var check = Begin("Checking the saved reply and its permissions…");
            try
            {
                var final = await chats.StoppedReply(id, target, null, check.Token);
                if (exiting || current != owner || current.ServiceId != id) return false;
                DisplayStopped(final);
                return true;
            }
            finally { Finish(); }
        }
        catch
        {
            if (!exiting && current == owner && (active == operation || !Busy))
                SetStatus("Stop wasn’t confirmed. Check the reply and its permissions before continuing.", true);
            return false;
        }
        finally
        {
            stopping = false;
            if (!exiting && current == owner && !Busy && sharedPending && watchingApproval == null)
                WatchPendingChat(owner, id);
        }
    }

    void PreviewShared(Conversation chat, LiveReply? live, string text)
    {
        if (exiting || stopping || !sharedPending || current != chat || live == null || PendingApproval != null ||
            chat.Turns.LastOrDefault() is not { InProgress: true } pending || Messages.Children.Count == 0 ||
            Messages.Children[^1] is not StackPanel row || !live.IsDescendantOf(row)) return;
        row.Tag = chat.Turns[^1] = pending with { Text = text };
        live.Show(text);
        if (talkChatOf == chat) talk?.Reply(text, false);
    }
    // spoken: said in a voice conversation. The draft in the message box stays as it is.
    async Task SendShared(bool screen, string? spoken = null)
    {
        if (!loaded || Busy || !UsingService || OnPage || !connected || exiting) return;
        if (sharedPending)
        {
            if (PendingApproval != null || pendingReply == "" || screen)
                SetStatus("A reply is still pending. Review any request, or press F5 to check its status.", true);
            else await QueueShared();
            return;
        }
        if (current.Waiting.Length > 0) { SetStatus("A message is waiting. Choose Send now or Remove above your draft first.", true); return; }
        string text = spoken ?? Draft.Text.Trim();
        string? photo = spoken == null ? current.PendingImage : null;
        if (photo != null && text.Length == 0) text = "Describe this picture.";
        if (text.Length == 0) return;
        if (Privacy.Secret(text)) { SetStatus("Remove private credentials before sending.", true); return; }
        if (toolsState?.Current is not { Usable: true } model)
        {
            SetStatus("Choose an available model in Models & tools.", true); Navigate("tools"); return;
        }
        if (photo != null && model.Vision == false) { SetStatus("Choose a vision model to send this picture.", true); return; }
        bool web = spoken != null ? talkWeb && toolsState.Web : !screen && photo == null && Web.IsEnabled && Web.IsChecked == true;
        if (screen)
        {
            if (photo != null || toolsState is not { ReadyForScreen: true })
            { SetStatus("Open Models & tools to check screen control and test the model first.", true); return; }
            if (!Sheet.Confirm(this, "Enable screen control in this chat?",
                "Oracle can view and operate this PC using " + model.Name + ". Close private windows first. " +
                (model.Remote ? "Screen images go to a paired machine. " : "") +
                "Use Esc to stop. This setting applies to the chat until cleared after the reply. Don’t send another message here from a second device.", "Enable and send")) return;
        }
        if (web && spoken == null && !Sheet.Confirm(this, "Enable web search in this chat?",
            "Oracle may send search terms based on this conversation to public search providers. This applies to the chat until cleared after the reply. Use Parallel search for exact terms.", "Allow search")) return;

        var chat = current;
        var run = Begin("Connecting to Oracle…");
        // The service transport owns its timeout and distinguishes it from a confirmed Stop.
        run.CancelAfter(Timeout.InfiniteTimeSpan);
        accepted = false;
        bool completedSafely = false, lost = false;
        var completion = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        LiveReply? live = null;
        try
        {
            if (chat.ServiceId == "")
            {
                string effort = chat.Effort, council = chat.Council;
                var created = await chats.CreateChat(chat.ProjectId, chat.NewFolders, run.Token);
                ApplyChat(chat, created);
                chat.NewFolders = [];
                if (effort != "auto") chat.Effort = await chats.SetEffort(created.Id, effort, run.Token);
                if (council != "" && council != created.Council) chat.Council = await chats.SetCouncil(created.Id, council, run.Token);
                run.Token.ThrowIfCancellationRequested();
            }
            pendingReply = "";
            nextExpected = false;
            sharedToolActive = web || screen;
            sharedCompletion = completion;
            sendingShared = true;
            void Progress(OracleChat snapshot)
            {
                if (exiting || current != chat || (snapshot.Pending && run.IsCancellationRequested)) return;
                sharedPending = snapshot.Pending;
                // Another client may have armed a tool after submission. Keep
                // detaching disabled until a final snapshot confirms it is off.
                if (snapshot.Pending) sharedToolActive |= snapshot.Web || snapshot.Screen;
                bool first = !accepted;
                if (first)
                {
                    LibraryChanged();
                    accepted = true; responding = true;
                    if (spoken == null)
                    {
                        Draft.IsUndoEnabled = false; Draft.Clear(); Draft.IsUndoEnabled = true;
                        chat.PendingImage = null; DisplayImage();
                        CheckpointDrafts();
                    }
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
                }, previewServiceText ? PreviewText : null, spoken != null);
            completedSafely = true;
        }
        catch (Exception failure)
        {
            completedSafely = failure is OperationCanceledException && (run.IsCancellationRequested || stopping);
            lost = accepted && !completedSafely && failure is Notice { Transient: true };
            if (!exiting && !leaving)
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
                    if (follow && spoken == null && !leaving) Draft.Focus();
                    // Stay with the chat: the next message goes out by itself, and a reply that
                    // waits for an answer is still there after the connection comes back.
                    if (chat.ServiceId is { Length: > 0 } id && (completedSafely && (nextExpected || chat.Turns.LastOrDefault() is { InProgress: true }) && !run.IsCancellationRequested || lost || leaving))
                        FollowNext(chat, id);
                }
                await RefreshIndex(quiet: true);
            }
        }
    }
}
