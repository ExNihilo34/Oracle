namespace OracleWindows;

public partial class MainWindow
{
    // A reply is written by the service, not by this window. Once Oracle has the message, another chat
    // or page can open: the reply goes on, and its chat follows it again when it is opened. Not while
    // a web or screen permission of this reply is still to be taken back, not while a decision is on
    // its way, and not in the middle of a spoken conversation.
    bool leaving;
    bool CanLeaveReply => sendingShared && accepted && CanDetachShared && !leaving && talk == null && !exiting &&
        operation is { IsCancellationRequested: false };
    bool accepted; // the service has the message this window is sending
    bool MayOpen => !Busy || CanLeaveReply;

    /// <summary>True: nothing holds this window. Otherwise <paramref name="open"/> runs as soon as the
    /// reply was let go, or the status says why it can't be.</summary>
    bool Free(Action open)
    {
        if (!Busy) return true;
        if (CanLeaveReply) LeaveReply(open);
        else if (!leaving)
            SetStatus(talk != null ? "End the spoken conversation first." :
                sharedToolActive && sendingShared ? "This reply may use the web or the screen, and Oracle ends that together with it. Wait for the reply, or stop it first." :
                "Wait for this to finish, or stop it first.");
        return false;
    }

    async void LeaveReply(Action open)
    {
        if (sharedCompletion is not { } sent) return;
        leaving = true;
        try
        {
            operation!.Cancel(); // (Ends the reading only. Stop is a request of its own.)
            await sent.Task.WaitAsync(TimeSpan.FromSeconds(5), lifetime.Token);
        }
        catch (Exception error) when (error is TimeoutException or OperationCanceledException or ObjectDisposedException) { return; }
        finally { leaving = false; }
        if (!exiting && !Busy) open();
    }
}
