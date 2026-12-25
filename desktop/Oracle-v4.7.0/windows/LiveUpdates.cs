using System.Windows;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow
{
    // The service says at once when something changed on any device. The refresh every half minute stays as a net.
    readonly DispatcherTimer newsDelay = new();
    ServiceNews? news;
    long refreshedAt;
    bool catching;
    (string Id, DateTimeOffset Updated) caught;

    async void ListenForNews()
    {
        if (Application.Current is App { LayoutOnly: true } or App { Inspecting: true }) return;
        newsDelay.Tick += (_, _) =>
        {
            newsDelay.Stop();
            refreshedAt = Environment.TickCount64;
            RefreshVisibleLibrary(null, EventArgs.Empty); // (Nothing while Oracle works here: that ends with a refresh of its own.)
        };
        int pause = 2;
        try
        {
            while (!exiting)
            {
                if (connected)
                {
                    long began = Environment.TickCount64;
                    await chats.Listen(now => Dispatcher.InvokeAsync(() => Hear(now)), lifetime.Token);
                    pause = Environment.TickCount64 - began > 60_000 ? 2 : Math.Min(pause * 2, 60);
                }
                await Task.Delay(TimeSpan.FromSeconds(pause), lifetime.Token);
            }
        }
        catch (Exception error) when (error is OperationCanceledException or ObjectDisposedException) { }
    }

    void Hear(ServiceNews now)
    {
        if (exiting || now == news) return;
        if (now.Reminders != news?.Reminders && (now.Due || reminders.Length > 0)) ReadReminders();
        news = now;
        if (newsDelay.IsEnabled) return;
        // Several changes come together, such as a message and the start of its reply.
        newsDelay.Interval = TimeSpan.FromMilliseconds(Math.Max(300, 2000 - (Environment.TickCount64 - refreshedAt)));
        newsDelay.Start();
    }

    // (A reply under way here is followed by itself, and a voice conversation hears only its own replies.)
    bool CanCatchUp => !exiting && !noService && loaded && connected && UsingService && !Busy && !OnPage && !sharedPending && !sendingShared && !queueing &&
        watchingApproval == null && sendingDecision == null && talk == null && current.ServiceId is { Length: > 0 };

    /// <summary>The open chat shows what was written, asked or answered on another device meanwhile. The draft, the
    /// place in the text and every message that is still the same stay as they are.</summary>
    async Task CatchUp()
    {
        if (catching || !CanCatchUp) return;
        var chat = current;
        string id = chat.ServiceId!;
        if (summaries.FirstOrDefault(c => c.Id == id) is not { } row || !row.Generating && caught == (id, row.Updated)) return;
        catching = true;
        try
        {
            var fresh = await chats.Chat(id, lifetime.Token);
            if (current != chat || !CanCatchUp) return;
            caught = (id, row.Updated);
            if (fresh.Pending)
            {
                sharedPending = true;
                nextExpected = fresh.Waiting.Length > 0;
                WatchPendingChat(chat, id, fresh);
                return;
            }
            bool same = fresh.Turns.Length == chat.Turns.Count && chat.Turns.Zip(fresh.Turns).All(pair => SameMessage(pair.First, pair.Second));
            bool more = fresh.Turns.Length > chat.Turns.Count;
            double place = Reader.VerticalOffset;
            LiveReply? live = null;
            if (same) fresh = fresh with { Turns = [.. chat.Turns] };
            if (same || fresh.Turns.Length == 0 || pageEnd < chat.Turns.Count) ApplyChat(chat, fresh);
            else ShowSharedSnapshot(fresh, false, ref live);
            sharedToolActive = fresh.Web || fresh.Screen;
            if (!same)
            {
                if (fresh.Turns.Length == 0 || pageEnd < chat.Turns.Count) RenderMessages(follow ? null : place);
                if (more) SetStatus("This chat was continued on another device.");
            }
            UpdateThreadTitle();
            RenderHistory();
            Controls();
        }
        catch (Exception error) when (error is Notice or OperationCanceledException or ObjectDisposedException) { } // The next refresh tries again.
        finally { catching = false; }
    }
}
