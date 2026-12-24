using System.Collections.Concurrent;
using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow
{
    bool responding;
    async void SendOrStop(object? sender, RoutedEventArgs? e)
    {
        if (Busy) { StopOperation(); return; }
        await Ask(false);
    }
    async void RetryReply(object sender, RoutedEventArgs e) { await Ask(true); }
    internal async Task Ask(bool retry)
    {
        if (UsingService) { if (!retry) await SendShared(false); return; }
        if (!loaded || Busy || current.Earlier || current.Archived || Selected is not Model model) return;
        int last = current.Turns.FindLastIndex(t => t.Role == "user");
        if (retry && last < 0) return;
        string text = retry ? current.Turns[last].Text : Draft.Text.Trim();
        string? photo = retry ? current.Turns[last].Image : current.PendingImage;
        if (photo != null && text.Length == 0) text = "Describe this picture.";
        if (text == "") return;
        if (session != null && !owned.OwnsEndpoint())
        {
            Models.ItemsSource = null; Lamp.Fill = B("Warn");
            Intro.Text = "Your local model stopped. Choose Local models to restart it.";
            SetStatus(Intro.Text, true); Controls(); return;
        }
        if (photo != null && (session != null && !sessionVision || model.Vision == false))
        {
            SetStatus("This model is running in text mode. Open Local models and include photo support.", true); return;
        }
        if (Privacy.Secret(text)) { SetStatus("Remove private credentials before sending.", true); return; }
        if (retry && photo != null && !Sheet.Confirm(this, "Send the saved photo again?",
            "This sends the last photo and its message to " + model.Label + ". Any paired helpers in use may see them. Your current draft stays in the composer.",
            "Retry with photo")) return;
        string? query = null;
        if (photo == null && Web.IsChecked == true)
        {
            var sheet = new SearchSheet(this, text);
            if (sheet.ShowDialog() != true) return;
            if (!sheet.Skip) query = sheet.Query;
        }
        var run = Begin(query == null ? "Waiting for the local server…" : "Looking up your approved terms…", directReply: true);
        var queue = new ConcurrentQueue<string>();
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(65) };
        var partial = new System.Text.StringBuilder();
        long thinkingAt = 0;
        int shownSeconds = -1;
        TextBox? live = null;
        void Flush()
        {
            if (live == null) return;
            var chunk = new System.Text.StringBuilder();
            while (queue.TryDequeue(out var item)) chunk.Append(item);
            if (chunk.Length == 0)
            {
                long since = Interlocked.Read(ref thinkingAt);
                if (since != 0 && partial.Length == 0)
                {
                    int seconds = (int)Stopwatch.GetElapsedTime(since).TotalSeconds;
                    if (shownSeconds != seconds)
                    {
                        live.Text = $"Thinking… {seconds / 60}:{seconds % 60:00}";
                        shownSeconds = seconds;
                    }
                }
                return;
            }
            if (partial.Length == 0) { live.Clear(); live.Foreground = B("Ink"); SetStatus("Receiving reply   ·   Esc to stop"); }
            partial.Append(chunk); live.AppendText(chunk.ToString());
            if (follow) Reader.ScrollToEnd();
        }
        timer.Tick += (_, _) => Flush();
        var before = current.Turns.ToList();
        string beforeTitle = current.Title;
        var beforeSearch = current.Search;
        var beforeDate = current.Updated;
        var sources = Array.Empty<Citation>();
        bool started = false, requested = false, saving = false, offerSettings = false;
        try
        {
            if (query != null)
            {
                try { sources = await api.Search(query, run.Token); }
                catch (Exception) when (!run.IsCancellationRequested) { sources = []; }
                run.Token.ThrowIfCancellationRequested();
                if (sources.Length == 0 && !Sheet.Confirm(this, "Web search unavailable",
                    "No usable results came back. Send your original message to the selected model without web results?",
                    "Send without search"))
                {
                    SetStatus("Message kept. Review your search or switch off web search.");
                    return;
                }
                SetStatus("Waiting for the model…");
            }
            if (run.IsCancellationRequested || exiting) return;
            current.Search = Web.IsChecked == true;
            if (!retry)
            {
                if (current.Turns.Count == 0) current.Title = Privacy.Short(text, 64);
                current.Turns.Add(new Turn("user", text, Image: photo));
                if (!current.Temporary) await db.SaveAsync(current, run.Token);
                Draft.IsUndoEnabled = false; Draft.Clear(); Draft.IsUndoEnabled = true;
                current.PendingImage = null; DisplayImage();
                CheckpointDrafts();
            }
            started = true;
            pageEnd = int.MaxValue;
            if (!current.Temporary)
            {
                history.Remove(current); history.Insert(0, current); Filter.Clear();
                if (CurrentScope is HistoryScope.Archive or HistoryScope.Earlier or HistoryScope.InProgress || CurrentScope == HistoryScope.Pinned && !current.Pinned)
                    Scope.SelectedIndex = 0;
            }
            // The outgoing request has its own snapshot. The user can now
            // compose the next message, but it can only be sent explicitly.
            responding = true;
            Controls();
            RenderHistory(); RenderChat();
            live = Append(new Turn("assistant", "", model.Label), true); timer.Start();
            // Retry sends only through the preceding prompt. Keep the previous
            // answer on screen and on disk until a replacement can be saved.
            var historyCopy = retry ? before.GetRange(0, last + 1) : current.Turns.ToList();
            Draft.Focus();
            var clock = Stopwatch.StartNew();
            requested = true;
            var answer = await Task.Run(() => api.Reply(model.Id, historyCopy, options, sources, queue.Enqueue, run.Token,
                () => Interlocked.Exchange(ref thinkingAt, Stopwatch.GetTimestamp())));
            run.Token.ThrowIfCancellationRequested();
            if (Privacy.Secret(answer)) throw new Notice("Reply withheld due to possible credentials.");
            saving = true;
            await SaveAnswer(new Turn("assistant", answer, model.Label, false, sources, Seconds: clock.Elapsed.TotalSeconds,
                Truncated: api.LastReplyTruncated, Omitted: api.Omitted), run.Token, retry ? last + 1 : current.Turns.Count);
            if (api.LastReplyTruncated) SetStatus("Reply limit reached. Ask to continue or increase the limit in Settings.", true);
            else SetStatus((current.Temporary ? "Temporary   ·   No local history" : "Saved on this PC") + $"   ·   {model.Label}   ·   {answer.Length:N0} characters");
        }
        catch (Exception err)
        {
            string reason = run.IsCancellationRequested ? "Stopped." : Friendly(err);
            if (!started)
            {
                current.Turns.Clear(); current.Turns.AddRange(before);
                current.Title = beforeTitle; current.Search = beforeSearch; current.Updated = beforeDate;
            }
            else if (requested && !exiting && (!saving || run.IsCancellationRequested))
            {
                Flush();
                string textSoFar = api.PartialReply.Length > 0 ? api.PartialReply : partial.ToString();
                if (!string.IsNullOrWhiteSpace(textSoFar) && !Privacy.Secret(textSoFar))
                {
                    try
                    {
                        var incomplete = new Turn("assistant", textSoFar, model.Label, true, sources,
                            Reason: Privacy.Short(reason, 300), Omitted: api.Omitted);
                        await SaveAnswer(incomplete, CancellationToken.None, retry ? last + 1 : current.Turns.Count);
                    }
                    catch { SetStatus("Could not save the partial answer. Check storage and reopen the chat before retrying.", true); return; }
                }
                offerSettings = !run.IsCancellationRequested && api.ThinkingLimit && options.Limit < 65536;
            }
            SetStatus(reason, !run.IsCancellationRequested);
        }
        finally
        {
            timer.Stop(); responding = false; Finish();
            if (!exiting)
            {
                // Keep the reader's place when streaming text becomes formatted text.
                // A cancelled search has not changed the message view at all.
                if (started)
                {
                    RenderMessages(follow ? null : Reader.VerticalOffset);
                    RenderHistory();
                }
                if (follow) Draft.Focus();
            }
        }
        if (offerSettings && !exiting && IsVisible && Application.Current is not App { LayoutOnly: true } &&
            Sheet.Confirm(this, "Thinking used the reply limit", "Increase Reply limit in Settings, then choose Retry. Nothing will be sent automatically.", "Open Settings"))
            Settings(null, null);
    }
    async Task SaveAnswer(Turn turn, CancellationToken token, int replaceAt)
    {
        var date = current.Updated;
        var replaced = current.Turns.GetRange(replaceAt, current.Turns.Count - replaceAt);
        current.Turns.RemoveRange(replaceAt, replaced.Count);
        current.Turns.Add(turn);
        try { if (!current.Temporary) await db.SaveAsync(current, token); }
        catch
        {
            current.Turns.RemoveAt(replaceAt);
            current.Turns.AddRange(replaced);
            current.Updated = date;
            throw;
        }
    }
}
