using System.IO;
using System.Net.Http;
using System.Text.Json;

namespace OracleWindows;

internal sealed record MachineModel(string Name, string Quant, bool? Vision, bool? Tools, int? Context,
    bool Selected, bool Loaded, double? Progress);

// One paired computer. The key stays inside the app: it only says which one was chosen.
internal sealed record PairedMachine(string Name, string Os, string State)
{
    internal string Key { get; init; } = "";
    internal string Kind => Os switch
    {
        "macos" when Name.Contains("book", StringComparison.OrdinalIgnoreCase) => "MacBook   ·   macOS",
        "macos" => "Mac   ·   macOS", "windows" => "Windows PC", "linux" => "Linux computer", _ => "Computer"
    };
}

internal sealed record MachineSnapshot(string State, string Message, double? Cpu, string GpuName, double? Gpu,
    long? RamUsed, long? RamTotal, string LoadedName, int? Replies, int? ForOthers, double? LiveRate,
    double? LastRate, double? Progress, IReadOnlyList<MachineModel> Models)
{
    internal bool Online => State == "ok";
    internal string Phase { get; init; } = "";
    internal int? ReplyTokens { get; init; }
    internal double? ReplySeconds { get; init; }
    internal string Version { get; init; } = "";
    internal PairedMachine? Machine { get; init; }
    internal IReadOnlyList<PairedMachine> Machines { get; init; } = [];
}

// Workspace authenticates its paired machines. We only read its two existing
// loopback views. Never follow addresses supplied by either view or request pairing data.
internal sealed class MachineMonitor(OracleService service, HttpMessageHandler? test = null) : IDisposable
{
    readonly HttpClient http = new(test ?? new SocketsHttpHandler
    {
        UseCookies = false, UseProxy = false, AllowAutoRedirect = false,
        PooledConnectionLifetime = TimeSpan.FromMinutes(1)
    })
    {
        BaseAddress = service.Root, MaxResponseContentBufferSize = 4 << 20, Timeout = TimeSpan.FromSeconds(6)
    };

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
    static string Label(JsonElement row, string field = "name", string machine = "")
    {
        string value = Text(row, field).Trim();
        string suffix = " · " + machine;
        if (machine != "" && value.EndsWith(suffix, StringComparison.Ordinal)) value = value[..^suffix.Length].TrimEnd();
        return value.Length <= 120 && Privacy.Public(value) &&
            value.All(c => char.IsLetterOrDigit(c) || " .-_+()[]·×".Contains(c)) ? value : "";
    }

    // A person chose this name on their own network. Keep it as typed, without anything
    // that could disguise it: control characters and text-direction marks.
    internal static string MachineName(string? raw)
    {
        string name = new((raw ?? "").Where(c => !char.IsControl(c) && !char.IsSurrogate(c) &&
            c is not ((>= '\u200b' and <= '\u200f') or (>= '\u2028' and <= '\u202e') or (>= '\u2066' and <= '\u2069') or '\ufeff')).ToArray());
        name = name.Trim();
        if (name.Length > 60) name = name[..60].TrimEnd() + "…";
        return name == "" || Privacy.Secret(name) ? "Unnamed machine" : name;
    }
    internal static bool MachineKey(string id) =>
        id.Length == 32 && id.AsSpan().IndexOfAnyExcept("0123456789abcdef".AsSpan()) < 0;

    static MachineSnapshot Unavailable(string state, string message) =>
        new(state, message, null, "", null, null, null, "", null, null, null, null, null, []);
    static bool ReadError(Exception ex) => ex is HttpRequestException or IOException or JsonException
        or InvalidOperationException or OperationCanceledException;

    // Reads one machine: the wanted one, or the first that answers when none was chosen yet
    // or the chosen one was removed.
    public async Task<MachineSnapshot> Read(string wanted, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        PairedMachine? machine = null;
        PairedMachine[] machines = [];
        MachineSnapshot Closed(string state, string message) =>
            Unavailable(state, message) with { Machine = machine, Machines = machines };
        try
        {
            using var monitor = await Get("api/monitor", token).ConfigureAwait(false);
            var rows = Rows(monitor.RootElement, "machines").Where(x =>
                Field(x, "self").ValueKind is JsonValueKind.Undefined or JsonValueKind.False).ToArray();
            // The monitor uses full 32-character IDs. Model IDs carry only the first 12, so two
            // machines that share those can't be told apart and neither is shown.
            var all = Rows(monitor.RootElement, "machines").Select(x => Text(x, "id")).ToArray();
            var clear = rows.Where(x => MachineKey(Text(x, "id")) &&
                all.Count(id => id.StartsWith(Text(x, "id")[..12], StringComparison.Ordinal)) == 1).ToArray();
            machines = clear.Select(x => new PairedMachine(MachineName(Text(x, "name")), Text(x, "os"), Text(x, "state"))
                { Key = Text(x, "id") }).ToArray();
            if (rows.Length == 0)
                return Closed("missing", "No other machine is connected yet. Choose Add a machine.");
            if (machines.Length == 0)
                return Closed("ambiguous", "Oracle could not tell the paired machines apart. Remove them and add them again.");
            machine = machines.FirstOrDefault(m => m.Key == wanted) ??
                machines.FirstOrDefault(m => m.State == "ok") ?? machines[0];
            var mac = clear.First(x => Text(x, "id") == machine.Key);
            string key = machine.Key[..12], name = machine.Name, told = Text(mac, "name");
            switch (machine.State)
            {
                case "offline": return Closed("offline", $"{name} is unreachable or sharing is off.");
                case "paused": return Closed("paused", $"{name} is paused on this PC. Choose Use again to connect.");
                case "old": return Closed("old", $"Update Oracle on {name} to see live readings.");
                case "ok": break;
                default: return Closed("failed", $"{name} did not return a live reading.");
            }
            var live = Field(mac, "live");
            if (live.ValueKind != JsonValueKind.Object || Text(live, "os") is var os && os != "" && os != machine.Os)
                throw new JsonException();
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
                Rows(live, "gpus", 64).OrderByDescending(g => Text(g, "vendor") is "apple" or "nvidia").FirstOrDefault() : default;
            string version = Text(live, "version");
            var names = loaded.Where(m => Text(m, "state") == "loaded").Select(m => Label(m, machine: told)).Where(n => n != "");
            var snapshot = new MachineSnapshot("ok", "Connected to " + name, Number(Field(live, "cpu"), "percent", 100),
                Label(gpu), Number(gpu, "percent", 100), total.HasValue ? Count(ram, "usedBytes", total.Value) : null, total,
                string.Join(" · ", names.Distinct().Take(3)), replies.Length, (int?)Count(activity, "forOthers", int.MaxValue),
                Number(reply, "tokensPerSecond"), Text(last, "model").Contains('@') ? null : Number(last, "tokensPerSecond"),
                loaded.Where(m => Text(m, "state") == "loading").Select(m => Number(m, "progress", 1)).FirstOrDefault(), [])
            {
                Phase = Text(reply, "phase"),
                ReplyTokens = (int?)Count(reply, "tokens", int.MaxValue),
                ReplySeconds = Number(reply, "seconds", 86400),
                Version = version.Length <= 24 && Version.TryParse(version, out var v) && v.Revision < 0 ? v.ToString() : "",
                Machine = machine, Machines = machines
            };
            try
            {
                using var catalog = await Get("api/models", token).ConfigureAwait(false);
                var models = Models(catalog.RootElement, key, told, loaded);
                token.ThrowIfCancellationRequested();
                return snapshot with
                {
                    Models = models,
                    Message = models.Count > 0 ? snapshot.Message : name + " is online. None of its models are listed on this PC."
                };
            }
            catch (Exception ex) when (ReadError(ex) && !token.IsCancellationRequested)
            {
                return snapshot with { Message = name + " is online. Its model list is unavailable." };
            }
        }
        catch (Exception ex) when (ReadError(ex))
        {
            token.ThrowIfCancellationRequested();
            return Closed("unavailable", "Could not read the local Oracle monitor. Check the Oracle service and refresh.");
        }
    }

    static IReadOnlyList<MachineModel> Models(JsonElement root, string key, string owner, JsonElement[] loaded)
    {
        string suffix = "@" + key;
        bool Matches(JsonElement machine) => Text(machine, "id") == key && Text(machine, "name") == owner;
        var models = new List<MachineModel>();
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
            string name = Label(row, machine: owner);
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
