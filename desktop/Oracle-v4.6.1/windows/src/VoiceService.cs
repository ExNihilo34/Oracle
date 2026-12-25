using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;

namespace OracleWindows;

internal sealed record Heard(string Id, string Text, string Partial, double Seconds, string Language);

// The voice part of Oracle on this PC. A Notice that is Transient may be tried again.
internal interface IVoiceService
{
    Task<string> Open(CancellationToken token);
    Task<Heard> Piece(string id, int number, byte[] audio, bool final, CancellationToken token);
    Task Drop(string id);
    Task Warm(CancellationToken token);
    Task<byte[]> Say(string sentence, string language, CancellationToken token);
}

// What was said goes to Oracle on 127.0.0.1 only: no proxy, no redirects, nothing kept in a file.
internal sealed class VoiceService : IVoiceService, IDisposable
{
    const string Broken = "Voice typing stopped. Please try again.";
    readonly HttpClient http;
    long confirmed = long.MinValue / 2;
    static readonly JsonDocumentOptions Strict = new() { MaxDepth = 40, AllowDuplicateProperties = false };

    internal VoiceService(OracleService service, HttpMessageHandler? handler = null)
    {
        http = new HttpClient(handler ?? new SocketsHttpHandler
        {
            UseProxy = false, UseCookies = false, AllowAutoRedirect = false, PooledConnectionLifetime = TimeSpan.FromMinutes(1)
        }, handler == null)
        {
            BaseAddress = service.Root, Timeout = Timeout.InfiniteTimeSpan, MaxResponseContentBufferSize = 24 * 1024 * 1024
        };
        http.DefaultRequestHeaders.Add("Origin", service.Root.GetLeftPart(UriPartial.Authority));
    }

    // Before the first sound leaves the app: is it really Oracle that listens on this port?
    async Task Confirm(CancellationToken token)
    {
        if (Environment.TickCount64 - confirmed < 60_000) return;
        using var ping = await Json(HttpMethod.Get, "api/ping", null, 4, token).ConfigureAwait(false);
        using var auth = await Json(HttpMethod.Get, "api/auth", null, 4, token).ConfigureAwait(false);
        if (!OracleService.Compatible(ping.RootElement) || !OracleService.Authorized(auth.RootElement))
            throw new Notice("Oracle on this PC did not answer as expected. Press F5 to reconnect.");
        confirmed = Environment.TickCount64;
    }

    async Task<(byte[] Data, string? Kind)> Request(HttpMethod method, string path, object? body, int seconds, CancellationToken token)
    {
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(token);
        limit.CancelAfter(TimeSpan.FromSeconds(seconds));
        using var request = new HttpRequestMessage(method, path);
        if (body != null) request.Content = JsonContent.Create(body);
        try
        {
            using var response = await http.SendAsync(request, limit.Token).ConfigureAwait(false);
            var data = await response.Content.ReadAsByteArrayAsync(limit.Token).ConfigureAwait(false);
            if (response.IsSuccessStatusCode) return (data, response.Content.Headers.ContentType?.MediaType);
            throw new Notice(Reason(data) ?? Broken, response.StatusCode is HttpStatusCode.ServiceUnavailable or HttpStatusCode.GatewayTimeout);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        { throw new Notice("Oracle took too long. Please try again.", true); }
        catch (Exception e) when (e is IOException or HttpRequestException)
        { throw new Notice("The connection to Oracle on this PC was lost.", true); }
    }

    // The service's own sentence, for example what is still being downloaded.
    static string? Reason(byte[] data)
    {
        if (data.Length > 16384) return null;
        try
        {
            using var doc = JsonDocument.Parse(data, Strict);
            return doc.RootElement.ValueKind == JsonValueKind.Object && doc.RootElement.TryGetProperty("error", out var error) &&
                error.ValueKind == JsonValueKind.String && error.GetString() is { Length: > 0 } text && Privacy.Label(text, 400) ? text : null;
        }
        catch (JsonException) { return null; }
    }

    async Task<JsonDocument> Json(HttpMethod method, string path, object? body, int seconds, CancellationToken token)
    {
        var (data, _) = await Request(method, path, body, seconds, token).ConfigureAwait(false);
        try
        {
            var doc = JsonDocument.Parse(data, Strict);
            if (doc.RootElement.ValueKind == JsonValueKind.Object) return doc;
            doc.Dispose();
        }
        catch (JsonException) { }
        throw new Notice("Oracle returned an answer this app can’t read. Press F5 to reconnect.");
    }

    static Heard Read(JsonElement root)
    {
        string Text(string key) => root.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString()! : "";
        string id = Text("id"), text = Text("text"), partial = Text("partial"), language = Text("language");
        if (!Known(id) || text.Length + partial.Length > 400_000 || language.Length > 16) throw new Notice(Broken);
        double seconds = root.TryGetProperty("seconds", out var s) && s.ValueKind == JsonValueKind.Number ? s.GetDouble() : 0;
        return new(id, text, partial, seconds, language);
    }
    static bool Known(string id) => id.Length is > 0 and <= 64 && id.All(char.IsAsciiLetterOrDigit);

    public async Task<string> Open(CancellationToken token)
    {
        await Confirm(token).ConfigureAwait(false);
        using var doc = await Json(HttpMethod.Post, "api/dictation", new { }, 20, token).ConfigureAwait(false);
        return Read(doc.RootElement).Id;
    }

    // The first piece can take a while: the voice model is still being loaded.
    public async Task<Heard> Piece(string id, int number, byte[] audio, bool final, CancellationToken token)
    {
        if (!Known(id)) throw new Notice(Broken);
        using var doc = await Json(HttpMethod.Post, $"api/dictation/{id}/audio",
            new { seq = number, audio = Convert.ToBase64String(audio), final }, 90, token).ConfigureAwait(false);
        return Read(doc.RootElement);
    }

    public async Task Drop(string id)
    {
        if (!Known(id)) return;
        try { using var _ = await Json(HttpMethod.Delete, "api/dictation/" + id, new { }, 8, default).ConfigureAwait(false); }
        catch (Exception e) when (e is Notice or ObjectDisposedException or OperationCanceledException) { /* It ends by itself after two minutes. */ }
    }

    public async Task Warm(CancellationToken token)
    {
        using var _ = await Json(HttpMethod.Post, "api/speech/warm", new { }, 60, token).ConfigureAwait(false);
    }

    public async Task<byte[]> Say(string sentence, string language, CancellationToken token)
    {
        await Confirm(token).ConfigureAwait(false);
        object body = language.Length > 0 ? new { text = sentence, language } : new { text = sentence };
        var (data, kind) = await Request(HttpMethod.Post, "api/speech", body, 90, token).ConfigureAwait(false);
        return kind == "audio/wav" ? data : throw new Notice("Oracle couldn’t say that. Please try again.");
    }

    internal async Task Install(string part, CancellationToken token)
    {
        if (part is not ("voice" or "speech")) throw new ArgumentOutOfRangeException(nameof(part));
        await Confirm(token).ConfigureAwait(false);
        using var _ = await Json(HttpMethod.Post, $"api/{part}/install", new { }, 30, token).ConfigureAwait(false);
    }

    internal async Task<VoiceStatus> Status(CancellationToken token)
    {
        using var doc = await Json(HttpMethod.Get, "api/status", null, 12, token).ConfigureAwait(false);
        return VoiceStatus.Read(doc.RootElement);
    }

    // How the person takes turns, the same on every device: Settings → Voice.
    internal async Task<(bool Push, bool Interrupt)> Habits(CancellationToken token)
    {
        using var doc = await Json(HttpMethod.Get, "api/settings", null, 12, token).ConfigureAwait(false);
        var root = doc.RootElement;
        if (root.TryGetProperty("settings", out var inner) && inner.ValueKind == JsonValueKind.Object) root = inner;
        return (root.TryGetProperty("talkMode", out var mode) && mode.ValueKind == JsonValueKind.String && mode.ValueEquals("push"),
            !root.TryGetProperty("talkInterrupt", out var cut) || cut.ValueKind != JsonValueKind.False);
    }

    public void Dispose() => http.Dispose();
}
