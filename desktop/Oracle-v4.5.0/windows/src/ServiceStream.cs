using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Net.ServerSentEvents;
using System.Text;
using System.Text.Json;

namespace OracleWindows;

internal sealed partial class OracleChats
{
    // The service writes a comment every 20 seconds even while the model is
    // loading. Measure silence at the byte stream, not at the JSON event parser.
    internal static readonly TimeSpan PreviewSilence = TimeSpan.FromSeconds(50);
    enum PreviewResult { Interrupted, ReadNow, Unsupported }

    // Both a newly accepted send and a conversation reopened on this PC use
    // this same read-only sequence. The caller always fetches and validates a
    // fresh chat between two stream connections, including after a tool step.
    internal sealed class ReplyFollower(OracleChats owner, Action<string>? preview)
    {
        int polls, retry;
        bool unsupported;
        long lastAttempt;

        internal async Task Wait(OracleChat update, CancellationToken token)
        {
            token.ThrowIfCancellationRequested();
            if (!update.Pending) return;
            if (!unsupported && preview != null && !update.NeedsApproval &&
                update.PendingMessageId is { Length: > 0 } target &&
                update.Turns.LastOrDefault() is { InProgress: true } active)
            {
                // Slow down repeated EOFs/errors. A busy server repeating the
                // same step must not spin a tight GET loop either.
                int delay = Math.Max(retry, lastAttempt == 0 ? 0 :
                    (int)Math.Max(0, 250 - (Environment.TickCount64 - lastAttempt)));
                if (delay > 0) await Task.Delay(delay, token);
                lastAttempt = Environment.TickCount64;
                var result = await owner.FollowText("api/chats/" + Id(update.Id), target, active.Text, preview, token);
                token.ThrowIfCancellationRequested();
                unsupported = result == PreviewResult.Unsupported;
                retry = result == PreviewResult.Interrupted ? Math.Clamp(retry * 2, 400, 4000) : 0;
                polls = 0;
                return;
            }
            int interval = ++polls < 12 ? 400 : polls < 45 ? 850 : 1800;
            if (update.Turns.Length > 200 || update.Turns.Any(t => t.Image != null)) interval = 1800;
            await Task.Delay(interval, token);
        }
    }

    // These previews never authorize tools, finish a turn or change chat state.
    // Every exit goes back through a normal receipt-bound chat read.
    async Task<PreviewResult> FollowText(string path, string target, string initial, Action<string> preview, CancellationToken token)
    {
        using var idle = CancellationTokenSource.CreateLinkedTokenSource(token, closing);
        var ct = idle.Token;
        idle.CancelAfter(PreviewSilence);
        using var request = new HttpRequestMessage(HttpMethod.Get, path + "/stream");
        request.Headers.Accept.ParseAdd("text/event-stream");
        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
            if (!response.IsSuccessStatusCode)
                return (int)response.StatusCode is 408 or 429 or >= 500 ? PreviewResult.Interrupted : PreviewResult.Unsupported;
            if (response.Content.Headers.ContentType?.MediaType != "text/event-stream") return PreviewResult.Unsupported;
            await using var input = await response.Content.ReadAsStreamAsync(ct);
            using var bounded = new BoundedEventInput(input, 4 << 20, "Reply preview limit reached.",
                () => idle.CancelAfter(PreviewSilence));
            var clock = Stopwatch.StartNew();
            string last = initial;
            var buffer = new StringBuilder();
            long next = 0;
            int events = 0;
            bool started = false;
            idle.CancelAfter(PreviewSilence);
            bool held = false;
            await using var items = SseParser.Create(bounded).EnumerateAsync(ct).GetAsyncEnumerator(ct);
            while (true)
            {
                var arrival = items.MoveNextAsync().AsTask();
                if (held)
                {
                    // Nothing new for a moment: show the letters that came too soon after the last ones.
                    int wait = (int)Math.Max(1, next - clock.ElapsedMilliseconds);
                    await Task.WhenAny(arrival, Task.Delay(wait, ct));
                    if (!arrival.IsCompleted && !ct.IsCancellationRequested) Show();
                }
                if (!await arrival) break;
                var item = items.Current;
                ct.ThrowIfCancellationRequested();
                if (++events > 32768 || item.Data.Length > 524288 || item.EventType == "error")
                    return PreviewResult.Interrupted;
                if ((events & 127) == 0) await Task.Yield();
                using var doc = JsonDocument.Parse(item.Data, new JsonDocumentOptions { MaxDepth = 48, AllowDuplicateProperties = false });
                var data = doc.RootElement;
                if (Field(data, "messageId") != target) return PreviewResult.Interrupted;
                switch (Field(data, "type"))
                {
                    case "snapshot":
                        var message = data.GetProperty("message");
                        if (Field(message, "id") != target || Field(message, "role") != "assistant" ||
                            !Flag(message, "pending") || message.GetProperty("content").ValueKind != JsonValueKind.String)
                            return PreviewResult.Interrupted;
                        if (message.TryGetProperty("steps", out var steps) &&
                            (steps.ValueKind != JsonValueKind.Array || steps.EnumerateArray().Any(s => Field(s, "status") == "waiting")))
                            return PreviewResult.ReadNow;
                        // A resync replaces the buffer. Appending it duplicates the answer.
                        buffer.Clear().Append(Field(message, "content"));
                        started = true;
                        break;
                    case "delta" when started:
                        if (!data.TryGetProperty("content", out var delta) || delta.ValueKind != JsonValueKind.String)
                            return PreviewResult.Interrupted;
                        var fragment = delta.GetString();
                        if (string.IsNullOrEmpty(fragment)) continue;
                        buffer.Append(fragment);
                        break;
                    // Another device can add or take back a waiting message.
                    case "step" or "done" or "error" or "queue":
                        return PreviewResult.ReadNow;
                    case "council" or "councilText" when started:
                        continue;
                    default: return PreviewResult.Interrupted;
                }
                if (buffer.Length > 262144) return PreviewResult.Unsupported;
                held = clock.ElapsedMilliseconds < next;
                if (held) continue;
                ct.ThrowIfCancellationRequested();
                Show();
            }
            void Show()
            {
                held = false;
                var text = Privacy.MaskPreview(buffer.ToString());
                if (text == last) return;
                preview(text);
                last = text;
                next = clock.ElapsedMilliseconds + 50;
            }
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested) { }
        catch (Exception ex) when (ex is HttpRequestException or IOException or JsonException or
            InvalidOperationException or KeyNotFoundException or FormatException or Notice)
        {
            token.ThrowIfCancellationRequested();
        }
        closing.ThrowIfCancellationRequested();
        return PreviewResult.Interrupted;
    }
}
