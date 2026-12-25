using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;

namespace OracleWindows;

public partial class MainWindow
{
    internal ToolApproval? PendingApproval { get; private set; }
    ToolReviewSheet? review;
    CancellationTokenSource? watchingApproval, sendingDecision;
    (string Chat, string Message, string Ask)? answered;
    bool uncertain;
    string pendingReply = "";

    void SetReviewAvailable(bool available)
    {
        // The switcher must never disclose a chat title, file name or command.
        // Keep the Oracle suffix so screen control excludes our own window.
        Title = available ? "Review needed – Oracle" : "Home – Oracle";
        ReviewRequest.IsEnabled = available;
        ReviewRequest.Visibility = available ? Visibility.Visible : Visibility.Collapsed;
    }

    void Reconnecting(int attempt)
    {
        PendingApproval = null;
        review?.Invalidate();
        sendingDecision?.Cancel();
        SetReviewAvailable(false);
        StopWaiting.Visibility = !sendingShared && pendingReply.Length != 0 ? Visibility.Visible : Visibility.Collapsed;
        ApprovalTitle.Text = "Reconnecting to this reply…";
        ApprovalHint.Text = $"Checking the connection · {attempt} of 3. Your message won’t be sent again.";
        ApprovalBar.Visibility = Visibility.Visible;
        SetStatus("Connection interrupted. Waiting for an updated request.", true);
    }

    void Offline(int seconds)
    {
        ApprovalTitle.Text = "Oracle isn’t answering";
        ApprovalHint.Text = $"Checking again in {seconds} seconds. A request that waits for you stays in the chat.";
        ApprovalBar.Visibility = Visibility.Visible;
        SetStatus("Connection lost. Oracle keeps trying to reach this reply.", true);
    }

    static (string, string, string) QuestionKey(ToolApproval item) =>
        (item.ChatId, item.MessageId, item.AskId);

    void EndApprovalWatch()
    {
        replyAsks = false;
        watchingApproval?.Cancel();
        watchingApproval = null;
        sendingDecision?.Cancel();
        PendingApproval = null;
        review?.Invalidate();
        SetReviewAvailable(false);
        ApprovalBar.Visibility = Visibility.Collapsed;
    }

    void ShowToolState(OracleChat snapshot)
    {
        if (exiting || snapshot.Id != current.ServiceId || stopping && snapshot.Pending) return;
        pendingReply = snapshot.Pending ? snapshot.PendingMessageId : "";
        replyAsks = snapshot.Pending && snapshot.NeedsApproval;
        talk?.Refresh();
        bool reopened = snapshot.Pending && !sendingShared;
        if (!sendingShared || !snapshot.Pending) sharedToolActive = snapshot.Web || snapshot.Screen;
        StopWaiting.Visibility = reopened && pendingReply.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        var next = snapshot.Pending && snapshot.NeedsApproval ? snapshot.Approval : null;
        bool changed = next != PendingApproval;
        if (changed)
        {
            PendingApproval = next;
            review?.Invalidate();
        }
        if (!snapshot.Pending || !snapshot.NeedsApproval)
        {
            ApprovalBar.Visibility = reopened ? Visibility.Visible : Visibility.Collapsed;
            SetReviewAvailable(false);
            if (reopened)
            {
                ApprovalTitle.Text = "Reply in progress";
                ApprovalHint.Text = pendingReply == "" ? "Press F5 to check the latest reply." : "You can draft your next message while you wait.";
            }
            var status = snapshot.ToolStatus.Length != 0 ? snapshot.ToolStatus :
                snapshot.Status.Length != 0 ? snapshot.Status : snapshot.Pending ? "Oracle is writing…" : "Saved in Oracle";
            if (status != Status.Text) SetStatus(status);
            return;
        }

        bool announce = changed || ApprovalBar.Visibility != Visibility.Visible;
        bool submitted = next != null && answered == QuestionKey(next);
        bool replying = submitted && sendingDecision != null;
        SetReviewAvailable(next != null && !submitted && sendingDecision == null);
        ApprovalTitle.Text = next == null ? "Approval required on the host" :
            replying ? "Sending your decision…" :
            submitted ? uncertain ? "Decision not confirmed" : "Decision received" :
            next.Kind switch
            {
                "code" => next.Tool switch
                {
                    "run_command" => "Review a command before it runs",
                    "running_programs" => "Review before a program is stopped",
                    _ => "Review a program before it runs"
                },
                "folder" => "Review a requested change",
                _ => "A tool is waiting for your decision"
            };
        ApprovalHint.Text = next == null ? "This request cannot be verified here. Check the host or stop the reply." :
            submitted ? uncertain ? "Check the host before continuing. The request won’t be repeated." :
                "Waiting for the service to update this step." :
            next is { CanAllow: true, Why.Length: > 0 } ? PermissionChoice.Asking(next.Why) + " Choose Review or press Ctrl+Shift+Y." :
            next.CanAllow ? "Choose Review or press Ctrl+Shift+Y. " + (RequestsWait ? "Oracle waits for your answer." :
                "Before version 3.7 the service stops asking after 10 minutes.") :
                "The full action isn’t available. You can review and deny it.";
        ApprovalBar.Visibility = Visibility.Visible;
        AutomationProperties.SetName(ApprovalBar, ApprovalTitle.Text + ". " + ApprovalHint.Text);
        if (!announce) return;
        if (compact && SideBar.IsVisible) SetPanel(false);
        SetStatus(RequestsWait ? "Oracle is waiting for your answer." : "Oracle paused for approval.", true);
        if (ApprovalBar.IsVisible && AutomationPeer.ListenerExists(AutomationEvents.LiveRegionChanged))
            UIElementAutomationPeer.CreatePeerForElement(ApprovalTitle)?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
    }

    async void ReviewWaiting(object? sender, RoutedEventArgs? args)
    {
        if (PendingApproval is not { } request || review != null || !ReviewRequest.IsEnabled || exiting) return;
        var sheet = review = new ToolReviewSheet(this, request);
        try
        {
            if (sheet.ShowDialog() != true || sheet.Decision is not bool allow) return;
            review = null;
            await DecideApproval(request, allow, sheet.AllowReply);
        }
        finally { if (review == sheet) review = null; }
    }

    internal Task DecideApproval(ToolApproval expected, bool allow) => DecideApproval(expected, allow, false);

    async Task DecideApproval(ToolApproval expected, bool allow, bool reply)
    {
        if (exiting || sendingDecision != null || !sharedPending || stopping || PendingApproval != expected ||
            current.ServiceId != expected.ChatId || answered == QuestionKey(expected) ||
            (allow && !expected.CanAllow) || (reply && (!allow || !expected.CanAllowReply))) return;
        // The regular reply is still active. Don't replace its cancellation source
        // or mistake confirmation of a decision for successful execution.
        using var request = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
        request.CancelAfter(TimeSpan.FromSeconds(16));
        sendingDecision = request;
        answered = QuestionKey(expected);
        uncertain = false;
        SetReviewAvailable(false);
        ApprovalTitle.Text = "Sending your decision…";
        ApprovalHint.Text = "Checking the current request with the service.";
        try
        {
            await chats.Answer(expected, allow, request.Token, reply);
            if (exiting || PendingApproval != expected) return;
            ApprovalTitle.Text = "Decision received";
            ApprovalHint.Text = "Waiting for the service to update this step.";
            SetStatus(allow ? "Permission sent. Waiting for a tool result." : "Denied. Waiting for Oracle to continue.");
        }
        catch (Exception)
        {
            uncertain = chats.DecisionSubmitted(expected);
            if (!uncertain) answered = null;
            if (exiting || PendingApproval != expected) return;
            if (!uncertain)
            {
                PendingApproval = null;
                ApprovalBar.Visibility = Visibility.Collapsed;
                SetStatus("Decision not sent. Wait for an updated request or press F5 to reconnect.", true);
                return;
            }
            ApprovalTitle.Text = "Decision not confirmed";
            ApprovalHint.Text = "This request may have changed. Check the host or stop the reply.";
            SetStatus("Oracle could not confirm your decision. It won’t send it twice.", true);
        }
        finally
        {
            sendingDecision = null;
            SetReviewAvailable(PendingApproval != null && answered != QuestionKey(PendingApproval));
        }
    }

    // Chats opened in the middle of a reply have no local Send task. Follow that
    // chat read-only until it finishes, the user moves away or the connection fails.
    async void WatchPendingChat(Conversation chat, string id, OracleChat? initial = null)
    {
        using var watch = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
        watchingApproval = watch;
        bool Current() => !exiting && !watch.IsCancellationRequested && watchingApproval == watch &&
            current == chat && chat.ServiceId == id;
        LiveReply? live = null;
        int settling = 0, outages = 0;
        try
        {
            Controls();
            void Preview(string text)
            {
                if (Current() && !Busy && !OnPage) PreviewShared(chat, live, text);
            }
            var follower = new OracleChats.ReplyFollower(chats, previewServiceText ? Preview : null);
            var snapshot = initial;
            while (Current() && sharedPending)
            {
                if (Busy || OnPage)
                {
                    snapshot = null;
                    await Task.Delay(400, watch.Token);
                    continue;
                }
                try
                {
                    snapshot ??= await chats.ReadReply(id, watch.Token, attempt =>
                    {
                        if (Current()) Reconnecting(attempt);
                    });
                    outages = 0;
                }
                catch (Notice lost) when (lost.Transient && Current())
                {
                    // A request waits for as long as it takes, so keep looking for it: the service
                    // may restart, or this PC may have been asleep.
                    int seconds = Math.Min(30, 5 << Math.Min(outages++, 3));
                    Offline(seconds);
                    await Task.Delay(TimeSpan.FromSeconds(seconds), watch.Token);
                    continue;
                }
                if (!Current()) break;
                if (Busy || OnPage) continue;
                if (snapshot.Pending) settling = 0;
                else if (nextExpected && ++settling <= 6)
                {
                    await Task.Delay(300, watch.Token);
                    snapshot = null;
                    continue;
                }
                else nextExpected = false;
                sharedPending = snapshot.Pending;
                // Keep earlier pages in place. Update the latest page in place
                // so a draft and the reader’s selection survive reconnect.
                if (pageEnd >= chat.Turns.Count) ShowSharedSnapshot(snapshot, false, ref live);
                else ApplyChat(chat, snapshot);
                ShowToolState(snapshot);
                if (!sharedPending)
                {
                    if (pageEnd < chat.Turns.Count) RenderMessages(follow ? null : Reader.VerticalOffset);
                    RenderHistory();
                    Controls();
                    break;
                }
                await follower.Wait(snapshot, watch.Token);
                snapshot = null;
            }
        }
        catch (Exception)
        {
            if (!Current()) return;
            EndApprovalWatch();
            EndSharedProgress(live);
            SetStatus("Couldn’t check this reply. Press F5 to reconnect before reviewing a request.", true);
        }
        finally { if (watchingApproval == watch) watchingApproval = null; }
    }
}
