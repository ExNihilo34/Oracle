using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Net.ServerSentEvents;
using System.Text;
using System.Text.Json;

namespace OracleWindows;

internal sealed partial class OracleChats
{
    // These previews never authorize tools, finish a turn or change chat state.
    // Every exit goes back through a normal receipt-bound chat read.
    async Task FollowText(string path, string target, string initial, Action<string> preview, CancellationToken token)
    {
        using var idle = CancellationTokenSource.CreateLinkedTokenSource(token);
        var ct = idle.Token;
        idle.CancelAfter(TimeSpan.FromSeconds(3));
        using var request = new HttpRequestMessage(HttpMethod.Get, path + "/stream");
        request.Headers.Accept.ParseAdd("text/event-stream");
        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, ct);
            if (!response.IsSuccessStatusCode || response.Content.Headers.ContentType?.MediaType != "text/event-stream")
                return;
            await using var input = await response.Content.ReadAsStreamAsync(ct);
            using var bounded = new BoundedEventInput(input, 4 << 20, "Reply preview limit reached.");
            var clock = Stopwatch.StartNew();
            string last = initial;
            var buffer = new StringBuilder();
            long next = 0;
            int events = 0;
            bool started = false;
            idle.CancelAfter(TimeSpan.FromSeconds(8));
            await foreach (var item in SseParser.Create(bounded).EnumerateAsync(ct))
            {
                ct.ThrowIfCancellationRequested();
                if (++events > 32768 || item.Data.Length > 524288 || item.EventType == "error") return;
                if ((events & 127) == 0) await Task.Yield();
                idle.CancelAfter(TimeSpan.FromSeconds(8));
                using var doc = JsonDocument.Parse(item.Data, new JsonDocumentOptions { MaxDepth = 48, AllowDuplicateProperties = false });
                var data = doc.RootElement;
                if (Field(data, "messageId") != target) return;
                switch (Field(data, "type"))
                {
                    case "snapshot":
                        var message = data.GetProperty("message");
                        if (Field(message, "id") != target || Field(message, "role") != "assistant" ||
                            !Flag(message, "pending") || message.GetProperty("content").ValueKind != JsonValueKind.String)
                            return;
                        if (message.TryGetProperty("steps", out var steps) &&
                            (steps.ValueKind != JsonValueKind.Array || steps.EnumerateArray().Any(s => Field(s, "status") == "waiting")))
                            return;
                        // A resync replaces the buffer. Appending it duplicates the answer.
                        buffer.Clear().Append(Field(message, "content"));
                        started = true;
                        break;
                    case "delta" when started:
                        if (!data.TryGetProperty("content", out var delta) || delta.ValueKind != JsonValueKind.String) return;
                        var fragment = delta.GetString();
                        if (string.IsNullOrEmpty(fragment)) continue;
                        buffer.Append(fragment);
                        break;
                    default:
                        // Step events in particular need an immediate authoritative read.
                        return;
                }
                if (buffer.Length > 262144) return;
                if (clock.ElapsedMilliseconds < next) continue;
                var text = buffer.ToString();
                if (text == last) continue;
                if (Privacy.Secret(text)) return;
                ct.ThrowIfCancellationRequested();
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
    }
}
