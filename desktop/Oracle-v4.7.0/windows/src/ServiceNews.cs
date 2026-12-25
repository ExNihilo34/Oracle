using System.IO;
using System.Net.Http;
using System.Net.ServerSentEvents;
using System.Text.Json;

namespace OracleWindows;

// Marks to compare, nothing else: what changed is then read the usual, checked way.
internal sealed record ServiceNews(string Chats, string Reminders, string Model, string Permissions)
{
    // A reminder came due that nobody closed yet.
    internal bool Due => Reminders.Split('|') is [_, var unseen] && int.TryParse(unseen, out int count) && count > 0;

    internal static ServiceNews Read(JsonElement status)
    {
        string Mark(string owner, params string[] keys) =>
            !status.TryGetProperty(owner, out var from) || from.ValueKind != JsonValueKind.Object ? ""
            : string.Join('|', keys.Select(k => from.TryGetProperty(k, out var value) && value.ValueKind is JsonValueKind.String or JsonValueKind.Number or JsonValueKind.True or JsonValueKind.False
                ? value.GetRawText() is { Length: <= 600 } text ? text : "" : ""));
        // (Another machine's chats, or this PC's own again: the lists come from somewhere else then.)
        return new(Mark("chats", "version") + "/" + Mark("threads", "version") + "/" + Mark("sync", "state", "home"), Mark("reminders", "version", "unseen"),
            Mark("model", "id", "name", "state", "contextSize", "contextSetting"), Mark("approvals", "mode", "bypass", "alwaysAsk"));
    }
}

internal sealed partial class OracleChats
{
    const int NewsLimit = 64 << 20;

    // Tells what changed on any device, from the stream of the service's status, until that ends or
    // goes silent. The caller comes back later. Never on the caller's thread.
    internal async Task Listen(Action<ServiceNews> heard, CancellationToken token)
    {
        using var idle = CancellationTokenSource.CreateLinkedTokenSource(token, closing);
        idle.CancelAfter(PreviewSilence);
        using var request = new HttpRequestMessage(HttpMethod.Get, "api/events");
        request.Headers.Accept.ParseAdd("text/event-stream");
        try
        {
            using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, idle.Token).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode || response.Content.Headers.ContentType?.MediaType != "text/event-stream") return;
            await using var input = await response.Content.ReadAsStreamAsync(idle.Token).ConfigureAwait(false);
            await using var bounded = new BoundedEventInput(input, NewsLimit, "The status stream is renewed.", () => idle.CancelAfter(PreviewSilence));
            ServiceNews? last = null;
            await foreach (var item in SseParser.Create(bounded).EnumerateAsync(idle.Token).ConfigureAwait(false))
            {
                if (item.EventType != "status") continue;
                using var doc = JsonDocument.Parse(item.Data, new JsonDocumentOptions { MaxDepth = 48 });
                if (doc.RootElement.ValueKind != JsonValueKind.Object) return;
                var now = ServiceNews.Read(doc.RootElement);
                if (now == last) continue;
                last = now;
                heard(now);
            }
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested) { }
        catch (Exception error) when (error is HttpRequestException or IOException or JsonException or InvalidOperationException or Notice) { }
    }
}
