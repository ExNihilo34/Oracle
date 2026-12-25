using System.Windows;

namespace OracleWindows;

public partial class MainWindow
{
    bool queueing;
    // A message waits, so another reply follows the current one without a new Send from here.
    bool nextExpected;

    void ShowWaiting()
    {
        var waiting = UsingService ? current.Waiting : [];
        WaitingBar.Visibility = waiting.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        if (waiting.Length == 0) return;
        var next = waiting[0];
        string text = next.Text.Length > 0 ? Privacy.Short(next.Text, 160) : "Photo";
        WaitingText.Text = text;
        WaitingTitle.Text = sharedPending || sendingShared
            ? waiting.Length == 1 ? "Goes out when this reply ends" : $"{waiting.Length} messages go out after this reply"
            : waiting.Length == 1 ? "1 message is waiting" : $"{waiting.Length} messages are waiting";
        bool idle = !Busy && !sharedPending && connected && !queueing;
        WaitingSend.Visibility = idle ? Visibility.Visible : Visibility.Collapsed;
        WaitingEdit.Visibility = next.Photo ? Visibility.Collapsed : Visibility.Visible;
        WaitingEdit.IsEnabled = WaitingRemove.IsEnabled = !queueing && connected;
    }

    // Enter while Oracle writes: the message waits with the chat and goes out by itself.
    async Task QueueShared()
    {
        if (queueing || exiting || OnPage || stopping || current.ServiceId is not { Length: > 0 } id) return;
        string text = Draft.Text.Trim();
        string? photo = current.PendingImage;
        if (photo != null && text.Length == 0) text = "Describe this picture.";
        if (text.Length == 0) return;
        if (Privacy.Secret(text)) { SetStatus("Remove private credentials before sending.", true); return; }
        if (sharedToolActive || Web.IsChecked == true)
        {
            SetStatus("Draft kept. Send a message about web or screen access when this reply ends.", true);
            return;
        }
        var chat = current;
        string typed = Draft.Text;
        await ChangeWaiting(async token =>
        {
            chat.Waiting = await chats.Queue(id, text, photo, token);
            if (chat != current || exiting) return;
            nextExpected = true;
            if (Draft.Text == typed && chat.PendingImage == photo)
            {
                Draft.IsUndoEnabled = false; Draft.Clear(); Draft.IsUndoEnabled = true;
                chat.PendingImage = null; DisplayImage();
                CheckpointDrafts();
            }
            SetStatus("Your message waits and goes out when this reply ends.");
        });
    }

    async void SendWaitingNow(object sender, RoutedEventArgs e)
    {
        if (Busy || sharedPending || current.ServiceId is not { Length: > 0 } id || current.Waiting is not [var next, ..]) return;
        var chat = current;
        bool sent = false;
        await ChangeWaiting(async token => { await chats.SendWaiting(id, next, token); sent = true; });
        if (sent && chat == current) FollowNext(chat, id);
    }

    async void EditWaiting(object sender, RoutedEventArgs e)
    {
        if (current.ServiceId is not { Length: > 0 } id || current.Waiting is not [var next, ..] || next.Photo) return;
        if (Draft.Text.Trim().Length > 0) { SetStatus("Send or clear your draft first, then edit the waiting message.", true); return; }
        var chat = current;
        await ChangeWaiting(async token =>
        {
            chat.Waiting = await chats.TakeBack(id, next, token);
            chat.Draft = next.Text;
            if (chat != current || exiting) return;
            Draft.Text = next.Text; Draft.CaretIndex = Draft.Text.Length; Draft.Focus();
            SetStatus("Edit the message, then press Enter.");
        });
    }

    async void RemoveWaiting(object sender, RoutedEventArgs e)
    {
        if (current.ServiceId is not { Length: > 0 } id || current.Waiting is not [var next, ..]) return;
        var chat = current;
        await ChangeWaiting(async token =>
        {
            chat.Waiting = await chats.TakeBack(id, next, token);
            if (chat == current && !exiting) SetStatus("The waiting message was removed.");
        });
    }

    async Task ChangeWaiting(Func<CancellationToken, Task> change)
    {
        if (queueing || exiting) return;
        queueing = true;
        ShowWaiting();
        try
        {
            using var request = CancellationTokenSource.CreateLinkedTokenSource(lifetime.Token);
            request.CancelAfter(TimeSpan.FromSeconds(30));
            await change(request.Token);
        }
        catch (Exception error) when (error is Notice or OperationCanceledException or ObjectDisposedException)
        { if (!exiting) SetStatus(error is Notice ? error.Message : "The waiting messages were not changed.", true); }
        finally
        {
            queueing = false;
            if (!exiting) { ShowWaiting(); Controls(); }
        }
    }

    // The service starts the next reply a moment after the last one ended.
    void FollowNext(Conversation chat, string id)
    {
        if (exiting || Busy || current != chat || chat.ServiceId != id || watchingApproval != null) return;
        sharedPending = nextExpected = true;
        WatchPendingChat(chat, id);
    }
}
