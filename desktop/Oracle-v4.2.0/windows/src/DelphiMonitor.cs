using System.IO;
using System.Net.Http;
using System.Text.Json;

namespace OracleWindows;

internal sealed record DelphiModel(string Name, string Quant, bool? Vision, bool? Tools, int? Context,
    bool Selected, bool Loaded, double? Progress);

internal sealed record DelphiSnapshot(string State, string Message, double? Cpu, string GpuName, double? Gpu,
    long? RamUsed, long? RamTotal, string LoadedName, int? Replies, int? ForOthers, double? LiveRate,
    double? LastRate, double? Progress, IReadOnlyList<DelphiModel> Models)
{
    internal bool Online => State == "ok";
    internal string Phase { get; init; } = "";
    internal int? ReplyTokens { get; init; }
    internal double? ReplySeconds { get; init; }
    internal string Version { get; init; } = "";
}

// Workspace authenticates its paired machines. We only read its two existing
// loopback views. Never follow addresses supplied by either view or request pairing data.
internal sealed class DelphiMonitor(OracleService service, HttpMessageHandler? test = null) : IDisposable
{
    readonly HttpClient http = new(test ?? new SocketsHttpHandler
    {
        UseCookies = false, UseProxy = false, AllowAutoRedirect = false,
        PooledConnectionLifetime = TimeSpan.FromMinutes(1)
    })
    {
        BaseAddress = service.Root, MaxResponseContentBufferSize = 4 << 20, Timeout = TimeSpan.FromSeconds(6)
    };
    string? pinnedId;

    async Task<JsonDocument> Get(string route, CancellationToken token)
    {
        using var response = await http.GetAsync(route, token).ConfigureAwait(false);
        response.EnsureSuccessStatusCode();
        if (!string.Equals(response.Content.Headers.ContentType?.MediaType, "application/json", StringComparison.OrdinalIgnoreCase))
            throw new JsonException();
        var bytes = await response.Content.ReadAsByteArrayAsync(token).ConfigureAwait(false);
        token.ThrowIfCancellationRequested();
        return JsonDocument.Parse(bytes, new JsonDocumentOptions { AllowDuplicateProperties = false, MaxDepth = 32 });
    }

    static JsonElement Field(JsonElement row, string field) =>
        row.ValueKind == JsonValueKind.Object && row.TryGetProperty(field, out var item) ? item : default;
    static string Text(JsonElement row, string field) =>
        Field(row, field) is { ValueKind: JsonValueKind.String } item ? item.GetString() ?? "" : "";
    static bool? Flag(JsonElement row, string field) => Field(row, field).ValueKind switch
    {
        JsonValueKind.True => true, JsonValueKind.False => false, _ => null
    };
    static double? Number(JsonElement row, string field, double upper = double.MaxValue) =>
        Field(row, field) is { ValueKind: JsonValueKind.Number } item && item.TryGetDouble(out var value) &&
        value >= 0 && value <= upper ? value : null;
    static long? Count(JsonElement row, string field, long upper = long.MaxValue) =>
        Field(row, field) is { ValueKind: JsonValueKind.Number } item && item.TryGetInt64(out var value) &&
        value >= 0 && value <= upper ? value : null;
    static JsonElement[] Rows(JsonElement row, string field, int limit = 512) =>
        Field(row, field) is { ValueKind: JsonValueKind.Array } items && items.GetArrayLength() <= limit
            ? items.EnumerateArray().ToArray() : throw new JsonException();

    // No raw server errors, model IDs, paths, machine IDs or network addresses in the view model.
    static string Label(JsonElement row, string field = "name")
    {
        string value = Text(row, field).Trim();
        const string suffix = " · Delphi";
        if (value.EndsWith(suffix, StringComparison.Ordinal)) value = value[..^suffix.Length].TrimEnd();
        return value.Length <= 120 && Privacy.Public(value) &&
            value.All(c => char.IsLetterOrDigit(c) || " .-_+()[]·×".Contains(c)) ? value : "";
    }

    static DelphiSnapshot Unavailable(string state, string message) =>
        new(state, message, null, "", null, null, null, "", null, null, null, null, null, []);
    static bool ReadError(Exception ex) => ex is HttpRequestException or IOException or JsonException
        or InvalidOperationException or OperationCanceledException;

    public async Task<DelphiSnapshot> Read(CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        try
        {
            using var monitor = await Get("api/monitor", token).ConfigureAwait(false);
            var rows = Rows(monitor.RootElement, "machines");
            var candidates = rows.Where(x => Text(x, "name") == "Delphi" && Text(x, "os") == "macos" &&
                Field(x, "self").ValueKind is JsonValueKind.Undefined or JsonValueKind.False).ToArray();
            if (candidates.Length == 0)
                return Unavailable("missing", "No paired Mac named Delphi was found. Check Machines in Workspace.");
            if (candidates.Length != 1)
                return Unavailable("ambiguous", "More than one Mac is named Delphi. Give each machine a unique name.");
            var mac = candidates[0];
            string id = Text(mac, "id");
            // The monitor uses full 32-character IDs. Model IDs carry only the first 12.
            if (id.Length != 32 || id.AsSpan().IndexOfAnyExcept("0123456789abcdef".AsSpan()) >= 0)
                return Unavailable("failed", "Oracle could not identify Delphi.");
            string key = id[..12];
            if (rows.Count(x => Text(x, "id").StartsWith(key, StringComparison.Ordinal)) != 1 ||
                Interlocked.CompareExchange(ref pinnedId, id, null) is string prior && prior != id)
                return Unavailable("ambiguous", "Delphi’s identity changed or conflicts with another machine. Check Machines in Workspace.");
            switch (Text(mac, "state"))
            {
                case "offline": return Unavailable("offline", "Delphi is unreachable or sharing is off.");
                case "paused": return Unavailable("paused", "Delphi is paused in Workspace.");
                case "old": return Unavailable("old", "Update Oracle on Delphi to see live readings.");
                case "ok": break;
                default: return Unavailable("failed", "Delphi did not return a live reading.");
            }
            var live = Field(mac, "live");
            if (live.ValueKind != JsonValueKind.Object || Text(live, "name") is not ("" or "Delphi") ||
                Text(live, "os") is not ("" or "macos")) throw new JsonException();
            var activity = Field(live, "models");
            var loaded = Rows(activity, "loaded");
            var replies = Rows(activity, "replies").Where(r => Text(r, "machine") == "" && !Text(r, "model").Contains('@') &&
                Text(r, "phase") is "reading" or "writing").ToArray();
            var reply = replies.FirstOrDefault();
            var last = Field(activity, "last");
            var ram = Field(live, "ram");
            var total = Count(ram, "totalBytes");
            if (total == 0) total = null;
            var gpu = Field(live, "gpus").ValueKind == JsonValueKind.Array ?
                Rows(live, "gpus", 64).OrderByDescending(g => Text(g, "vendor") == "apple").FirstOrDefault() : default;
            string version = Text(live, "version");
            var names = loaded.Where(m => Text(m, "state") == "loaded").Select(m => Label(m)).Where(n => n != "");
            var snapshot = new DelphiSnapshot("ok", "Connected to Delphi", Number(Field(live, "cpu"), "percent", 100),
                Label(gpu), Number(gpu, "percent", 100), total.HasValue ? Count(ram, "usedBytes", total.Value) : null, total,
                string.Join(" · ", names.Distinct().Take(3)), replies.Length, (int?)Count(activity, "forOthers", int.MaxValue),
                Number(reply, "tokensPerSecond"), Text(last, "model").Contains('@') ? null : Number(last, "tokensPerSecond"),
                loaded.Where(m => Text(m, "state") == "loading").Select(m => Number(m, "progress", 1)).FirstOrDefault(), [])
            {
                Phase = Text(reply, "phase"),
                ReplyTokens = (int?)Count(reply, "tokens", int.MaxValue),
                ReplySeconds = Number(reply, "seconds", 86400),
                Version = version.Length <= 24 && Version.TryParse(version, out var v) && v.Revision < 0 ? v.ToString() : ""
            };
            try
            {
                using var catalog = await Get("api/models", token).ConfigureAwait(false);
                var models = Models(catalog.RootElement, key, loaded);
                token.ThrowIfCancellationRequested();
                return snapshot with
                {
                    Models = models,
                    Message = models.Count > 0 ? snapshot.Message : "Delphi is online. No matching models are listed in Workspace."
                };
            }
            catch (Exception ex) when (ReadError(ex) && !token.IsCancellationRequested)
            {
                return snapshot with { Message = "Delphi is online. Its model list is unavailable." };
            }
        }
        catch (Exception ex) when (ReadError(ex))
        {
            token.ThrowIfCancellationRequested();
            return Unavailable("unavailable", "Could not read the local Oracle monitor. Check the Oracle service and refresh.");
        }
    }

    static IReadOnlyList<DelphiModel> Models(JsonElement root, string key, JsonElement[] loaded)
    {
        string suffix = "@" + key;
        bool Matches(JsonElement machine) => Text(machine, "id") == key && Text(machine, "name") == "Delphi";
        var models = new List<DelphiModel>();
        var residents = loaded.GroupBy(m => Text(m, "id"), StringComparer.Ordinal)
            .Where(g => g.Count() == 1).ToDictionary(g => g.Key, g => g.First(), StringComparer.Ordinal);
        string current = Text(root, "current");
        var groups = Rows(root, "models", 10000).GroupBy(m => Text(m, "id"), StringComparer.Ordinal);
        foreach (var group in groups)
        {
            string id = group.Key;
            if (id.Length is <= 13 or > 512 || !id.EndsWith(suffix, StringComparison.Ordinal) ||
                id.IndexOf('@') != id.Length - 13 || group.Count() != 1) continue;
            var row = group.First();
            if (Text(row, "source") != "machine" || !Matches(Field(row, "machine")) ||
                row.TryGetProperty("where", out var where) && !Matches(where) || Flag(row, "usable") == false ||
                Text(row, "state") is "downloading" or "incomplete") continue;
            string name = Label(row);
            if (name == "") continue;
            // The inventory may be cached. Only a matching live reading establishes residency.
            residents.TryGetValue(id[..^13], out var running);
            bool selected = current == "" ? Flag(row, "current") == true : current == id;
            int? context = (int?)Count(row, "contextMax", int.MaxValue);
            models.Add(new(name, Label(row, "quant"), Flag(row, "vision"), Flag(row, "tools"),
                context > 0 ? context : null, selected, Text(running, "state") == "loaded",
                Text(running, "state") == "loading" ? Number(running, "progress", 1) : null));
        }
        return models;
    }

    public void Dispose() => http.Dispose();
}
