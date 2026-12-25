using System.IO;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;

namespace OracleWindows;

// A computer that answered on the home network and is not paired yet.
internal sealed record FoundMachine(string Name, string Os, string Address, bool ShowsCode);

// This PC as another machine sees it. The code is on screen for ten minutes and goes nowhere else:
// it has no part in ToString, a log, a file or the clipboard.
internal sealed class ShareState(string name, bool lending, string problem, string code, int secondsLeft, string[] users)
{
    internal string Name => name;
    internal bool Lending => lending;
    internal string Problem => problem;
    internal string Code => code;
    internal int SecondsLeft => secondsLeft;
    internal IReadOnlyList<string> Users => users;
}

// Adds, pauses and removes paired machines through the Oracle service on this PC. The service does
// the pairing itself. This class passes on what the person typed and keeps none of it.
internal sealed partial class MachineLinks : IDisposable
{
    readonly HttpClient http;
    static readonly JsonDocumentOptions Strict = new() { MaxDepth = 32, AllowDuplicateProperties = false };
    const string Invalid = "Oracle returned incomplete machine information. Refresh and try again.";

    internal MachineLinks(OracleService service, HttpMessageHandler? handler = null)
    {
        http = new HttpClient(handler ?? new SocketsHttpHandler
        {
            UseProxy = false, UseCookies = false, AllowAutoRedirect = false,
            PooledConnectionLifetime = TimeSpan.FromMinutes(1)
        })
        {
            BaseAddress = service.Root, Timeout = Timeout.InfiniteTimeSpan, MaxResponseContentBufferSize = 4 << 20
        };
        http.DefaultRequestHeaders.Add("Origin", service.Root.GetLeftPart(UriPartial.Authority));
    }

    static JsonElement Field(JsonElement row, string name) =>
        row.ValueKind == JsonValueKind.Object && row.TryGetProperty(name, out var item) ? item : default;
    static string Text(JsonElement row, string name) =>
        Field(row, name) is { ValueKind: JsonValueKind.String } item ? item.GetString() ?? "" : "";
    static JsonElement[] Rows(JsonElement row, string name) =>
        Field(row, name) is { ValueKind: JsonValueKind.Array } items && items.GetArrayLength() <= 256
            ? items.EnumerateArray().ToArray() : throw new Notice(Invalid);

    async Task<JsonDocument> Request(HttpMethod method, string path, object? body, int seconds, CancellationToken token)
    {
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(token);
        limit.CancelAfter(TimeSpan.FromSeconds(seconds));
        using var request = new HttpRequestMessage(method, path);
        if (body != null) request.Content = JsonContent.Create(body);
        try
        {
            using var response = await http.SendAsync(request, limit.Token).ConfigureAwait(false);
            var bytes = await response.Content.ReadAsByteArrayAsync(limit.Token).ConfigureAwait(false);
            JsonDocument? doc = null;
            try { doc = JsonDocument.Parse(bytes, Strict); }
            catch (JsonException) when (!response.IsSuccessStatusCode) { }
            if (response.IsSuccessStatusCode && doc?.RootElement.ValueKind == JsonValueKind.Object) return doc;
            using (doc)
            {
                if (response.IsSuccessStatusCode) throw new Notice(Invalid);
                // The service explains a refused pairing in one plain sentence ("Oracle couldn't reach…").
                string reason = doc == null ? "" : Text(doc.RootElement, "error").Trim();
                throw new Notice((int)response.StatusCode < 503 && reason.Length is > 0 and <= 400 && Privacy.Label(reason, 400)
                    ? reason : "Oracle could not complete that request. Check the service and try again.");
            }
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        { throw new Notice("Oracle took too long. The change may still finish. Refresh before trying again."); }
        catch (JsonException) { throw new Notice(Invalid); }
        catch (Exception e) when (e is IOException or HttpRequestException)
        { throw new Notice("Couldn’t reach Oracle on this PC. Check the local service and try again."); }
    }

    // Only a confirmed Oracle service that treats this app as local may be asked to change anything.
    async Task Confirm(CancellationToken token)
    {
        using var ping = await Request(HttpMethod.Get, "api/ping", null, 4, token).ConfigureAwait(false);
        if (!OracleService.Compatible(ping.RootElement))
            throw new Notice("This port did not identify Oracle. Check the local service and try again.");
        using var auth = await Request(HttpMethod.Get, "api/auth", null, 4, token).ConfigureAwait(false);
        if (!OracleService.Authorized(auth.RootElement))
            throw new Notice("Oracle needs local access. Check pairing on this PC and try again.");
    }
    async Task<JsonDocument> Change(HttpMethod method, string path, object? body, int seconds, CancellationToken token)
    {
        await Confirm(token).ConfigureAwait(false);
        return await Request(method, path, body, seconds, token).ConfigureAwait(false);
    }

    internal static string Code(string typed)
    {
        var digits = new string(typed.Where(c => !char.IsWhiteSpace(c) && c != '-').ToArray());
        return digits.Length == 6 && digits.All(char.IsAsciiDigit) ? digits : "";
    }
    internal static bool Address(string typed) => typed.Length is > 0 and <= 255 &&
        typed.All(c => char.IsAsciiLetterOrDigit(c) || c is '.' or '-' or ':' or '[' or ']' or '_');

    internal async Task<FoundMachine[]> Search(CancellationToken token)
    {
        using var doc = await Change(HttpMethod.Post, "api/machines/search", new { }, 15, token).ConfigureAwait(false);
        return Rows(doc.RootElement, "found").Where(f => Address(Text(f, "address")))
            .Select(f => new FoundMachine(MachineMonitor.MachineName(Text(f, "name")), Text(f, "os"), Text(f, "address"),
                Field(f, "pairing").ValueKind == JsonValueKind.True)).Take(24).ToArray();
    }

    // Returns the key of the machine that was added, so that the page can show it at once.
    internal async Task<string> Add(string address, string typed, CancellationToken token)
    {
        address = address.Trim();
        if (address == "") throw new Notice("Pick the machine above, or type its address.");
        if (!Address(address)) throw new Notice("Type the other machine’s address, for example 192.168.1.20 or macbook.local.");
        string code = Code(typed);
        if (code == "") throw new Notice("Type the six-digit code the other machine shows.");
        using var before = await Request(HttpMethod.Get, "api/machines", null, 12, token).ConfigureAwait(false);
        var known = Rows(before.RootElement, "machines").Select(m => Text(m, "id")).ToHashSet(StringComparer.Ordinal);
        using var doc = await Change(HttpMethod.Post, "api/machines", new { address, code }, 40, token).ConfigureAwait(false);
        return Rows(doc.RootElement, "machines").Select(m => Text(m, "id"))
            .FirstOrDefault(id => MachineMonitor.MachineKey(id) && !known.Contains(id)) ?? "";
    }

    static string Route(string key) => MachineMonitor.MachineKey(key) ? "api/machines/" + key
        : throw new Notice("Oracle could not identify that machine. Refresh and try again.");
    internal async Task Use(string key, bool enabled, CancellationToken token)
    {
        using var _ = await Change(HttpMethod.Patch, Route(key), new { enabled }, 15, token).ConfigureAwait(false);
    }
    internal async Task Remove(string key, CancellationToken token)
    {
        using var _ = await Change(HttpMethod.Delete, Route(key), null, 20, token).ConfigureAwait(false);
    }

    static ShareState Share(JsonElement root)
    {
        var self = Field(root, "this");
        var pairing = Field(root, "pairing");
        bool open = Field(pairing, "open").ValueKind == JsonValueKind.True;
        int left = Field(pairing, "secondsLeft") is { ValueKind: JsonValueKind.Number } n && n.TryGetInt32(out var s) ? Math.Clamp(s, 0, 3600) : 0;
        string code = open ? Code(Text(pairing, "code")) : "", problem = Text(self, "lendingError");
        return new(MachineMonitor.MachineName(Text(self, "name")), Field(self, "lending").ValueKind == JsonValueKind.True,
            Privacy.Label(problem, 300) ? problem : "", code, code == "" ? 0 : left,
            Rows(root, "users").Select(u => MachineMonitor.MachineName(Text(u, "name"))).ToArray());
    }
    internal async Task<ShareState> Sharing(CancellationToken token)
    {
        using var doc = await Request(HttpMethod.Get, "api/machines", null, 12, token).ConfigureAwait(false);
        return Share(doc.RootElement);
    }
    internal async Task<ShareState> ShowCode(CancellationToken token)
    {
        using (await Change(HttpMethod.Put, "api/settings", new { lendMachine = true }, 15, token).ConfigureAwait(false)) { }
        using var doc = await Change(HttpMethod.Post, "api/machines/pairing", new { }, 15, token).ConfigureAwait(false);
        return Share(doc.RootElement);
    }
    internal async Task HideCode(CancellationToken token)
    {
        using var _ = await Change(HttpMethod.Delete, "api/machines/pairing", null, 12, token).ConfigureAwait(false);
    }

    public void Dispose() => http.Dispose();
}
