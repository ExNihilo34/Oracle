using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;

namespace OracleWindows;

// Keep identity separate from display labels. Two machines can have the same name.
internal sealed record ServiceRoute(string Source, string MachineId, string Helpers, bool Linked, string Home);

internal sealed record ServiceModel(string Id, string Name, string Destination, string State, bool? Vision,
    bool? Tools, int Context, int Maximum, bool Usable, bool Remote, string Quant)
{
    internal ServiceRoute Route { get; init; } = new("folder", "", "", false, "");
    // Why Oracle had to unload it or couldn't load it, such as a machine that stopped lending its memory.
    internal string Reason { get; init; } = "";
    // The chosen context size: 0 Auto, -1 Max, else tokens. null: a service without the choice, or a
    // model of another machine, where its size is set. (While this PC shows another machine's chats,
    // the models are that machine's, and it takes the size of its own.)
    internal int? Setting { get; init; }
    internal bool SameDestination(ServiceModel other) =>
        Id == other.Id && Name == other.Name && Remote == other.Remote &&
        Destination == other.Destination && Route == other.Route;

    public bool Loaded => State is "loaded" or "sleeping";
    public string Details
    {
        get
        {
            var vision = Vision switch { true => "Vision", false => "Text only", _ => "Vision unknown" };
            var tools = Tools switch { true => "Tools", false => "No tools", _ => "Tools unknown" };
            var size = Context > 0 ? $"{Context:N0} context" : Maximum > 0 ? $"{Maximum:N0} max" : "Context unknown";
            return $"{vision}   ·   {tools}   ·   {size}" + (Quant.Length > 0 ? "   ·   " + Quant : "");
        }
    }
}

internal sealed record ServiceToolsState(ServiceModel? Current, IReadOnlyList<ServiceModel> Models,
    bool Web, bool ScreenEnabled, bool Active, bool Checked, string Verdict, bool Available, bool Linked)
{
    internal int SkippedModels { get; init; }
    // "ask", "auto", "bypass", or "" for a service before 3.7, which always asks.
    internal string Approvals { get; init; } = "";
    // What is asked about in every mode. null: a service before 3.8, without the list and Bypass.
    internal string? AlwaysAsk { get; init; }
    // null: a service without thinking levels. Empty: the model can't think.
    internal string[]? Levels { get; init; }
    // Several models can work on a reply together (a service since 2.3).
    internal bool Council { get; init; }
    // Replies can write documents that are kept with their versions.
    internal bool Artifacts { get; init; }
    // Replies can start programs that keep running (a service since 3.7).
    internal bool Commands { get; init; }
    // What Oracle knows, as far as this service has it, in the order it is shown.
    internal string[] Knows { get; init; } = [];
    // The machine whose chats are shown here, or "". Its settings count when a reply is written.
    internal string Home { get; init; } = "";
    internal VoiceStatus Voice { get; init; } = VoiceStatus.None;
    public bool CanTest => !Active && !Linked && Current is { Loaded: true, Usable: true, Vision: true, Tools: true };
    public bool ReadyForScreen => CanTest && Available && Checked && ScreenEnabled &&
        Current!.Context >= 16000 && Verdict == "pass";
    public string Readiness => this switch
    {
        { Active: true } => "Screen control is active. Press Esc or use Stop screen.",
        { Linked: true } => "Screen tests use the model on this PC. Switch back to this PC’s chats to test it.",
        { Available: false } => "Screen control is unavailable on this desktop.",
        { Checked: false } => "Check this PC before enabling screen control.",
        { Current: not { Loaded: true, Usable: true } } => "Load a vision model to test its pointing accuracy.",
        { Current.Vision: not true } => "The selected model needs image input.",
        { Current.Tools: not true } => "Tool support must be confirmed by the loaded model.",
        { Current.Context: 0 } => "Waiting for the active context size. Refresh after loading.",
        { Current.Context: < 16000 } => "Screen control needs a context of at least 16,000 tokens.",
        { Verdict: "fail" } => "Pointing test failed. Try a different vision model or test again. At least 7 of 9 targets must be correct.",
        { Verdict: not "pass" } => "Choose Test model. It must hit 7 of 9 targets in a sample image. This test doesn’t use your screen.",
        { ScreenEnabled: false } => "Both checks passed. Enable screen control to use it in a chat.",
        _ => "Checks passed. Type a message and choose + → Send with screen control to review the request."
    };
}

// This surface uses only the local Oracle service. No model server, redirects, cookies or saved credentials.
internal sealed class ServiceToolsApi : IDisposable
{
    readonly HttpClient http;
    static readonly JsonDocumentOptions Strict = new() { MaxDepth = 40, AllowDuplicateProperties = false };
    const string Invalid = "Oracle returned incomplete model or tool information. Refresh and try again.";

    internal ServiceToolsApi(OracleService service, HttpMessageHandler? handler = null)
    {
        http = new HttpClient(handler ?? new SocketsHttpHandler
        {
            UseProxy = false, UseCookies = false, AllowAutoRedirect = false,
            PooledConnectionLifetime = TimeSpan.FromMinutes(1)
        })
        {
            BaseAddress = service.Root, Timeout = Timeout.InfiniteTimeSpan, MaxResponseContentBufferSize = 4 * 1024 * 1024
        };
        http.DefaultRequestHeaders.Add("Origin", service.Root.GetLeftPart(UriPartial.Authority));
    }

    async Task ConfirmService(CancellationToken token)
    {
        using var ping = await Request("api/ping", token, seconds: 4).ConfigureAwait(false);
        if (!OracleService.Compatible(ping.RootElement))
            throw new Notice("This port did not identify Oracle. Check the local service and refresh.");
        using var auth = await Request("api/auth", token, seconds: 4).ConfigureAwait(false);
        if (!OracleService.Authorized(auth.RootElement))
            throw new Notice("Oracle needs local access. Check pairing on this PC and refresh.");
    }

    async Task<JsonDocument> Request(string path, CancellationToken token, object? data = null, int seconds = 12)
    {
        // Keep emergency stop independent of discovery, pairing and model loading.
        if (data != null && path != "api/screen/stop") await ConfirmService(token).ConfigureAwait(false);
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
        timeout.CancelAfter(TimeSpan.FromSeconds(seconds));
        var method = data == null ? HttpMethod.Get : path is "api/settings" or "api/approvals" ? HttpMethod.Put : HttpMethod.Post;
        using var request = new HttpRequestMessage(method, path);
        if (data != null) request.Content = JsonContent.Create(data);
        try
        {
            using var response = await http.SendAsync(request, timeout.Token).ConfigureAwait(false);
            if (!response.IsSuccessStatusCode) throw new Notice(await Refusal(path, response, timeout.Token).ConfigureAwait(false) ?? response.StatusCode switch
            {
                HttpStatusCode.Locked => "Stop screen control before changing the model or tools.",
                HttpStatusCode.Unauthorized => "Oracle needs local sign-in on this PC.",
                HttpStatusCode.Forbidden => "Oracle declined this action. Check the PC’s access and approval settings.",
                HttpStatusCode.Conflict => "Oracle isn’t ready for that action. Check the loaded model and screen status.",
                HttpStatusCode.NotFound => "The model or tool is unavailable. Refresh the list.",
                _ => "Oracle could not complete that request. Check the service and refresh."
            });
            var bytes = await response.Content.ReadAsByteArrayAsync(timeout.Token).ConfigureAwait(false);
            if (path == "api/ping" && bytes.Length > 4096 || path == "api/auth" && bytes.Length > 8192)
                throw new Notice(Invalid);
            var doc = JsonDocument.Parse(bytes, Strict);
            if (doc.RootElement.ValueKind == JsonValueKind.Object) return doc;
            doc.Dispose();
            throw new Notice(Invalid);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested)
        {
            throw new Notice("Oracle took too long. A requested action may still finish. Refresh before trying again.");
        }
        catch (JsonException) { throw new Notice(Invalid); }
        catch (Exception e) when (e is IOException or HttpRequestException)
        { throw new Notice("Couldn’t reach Oracle on this PC. Check the local service and refresh."); }
    }

    // Why a context size can't be used is the service's to say ("This model takes at most 32,768 tokens of context.").
    static async Task<string?> Refusal(string path, HttpResponseMessage response, CancellationToken token)
    {
        if (path != "api/models/context" || response.StatusCode != HttpStatusCode.BadRequest) return null;
        try
        {
            var bytes = await response.Content.ReadAsByteArrayAsync(token).ConfigureAwait(false);
            if (bytes.Length > 4096) return null;
            using var doc = JsonDocument.Parse(bytes, Strict);
            return Label(doc.RootElement, "error", 600) is { Length: > 0 } reason ? reason : null;
        }
        catch (JsonException) { return null; }
    }

    static JsonElement Field(JsonElement obj, string key) =>
        obj.ValueKind == JsonValueKind.Object && obj.TryGetProperty(key, out var field) ? field : default;
    static string Label(JsonElement obj, string key, int limit = 160)
    {
        var value = Field(obj, key);
        if (value.ValueKind != JsonValueKind.String || value.GetString() is not string text ||
            !Privacy.Label(text, limit) || text.Any(c => c is >= '\u202a' and <= '\u202e' or >= '\u2066' and <= '\u2069'))
            return "";
        return text.Trim();
    }
    static bool? Flag(JsonElement obj, string key) => Field(obj, key).ValueKind switch
    {
        JsonValueKind.True => true, JsonValueKind.False => false, _ => null
    };
    static bool Required(JsonElement obj, string key) => Flag(obj, key) ?? throw new Notice(Invalid);
    static int Count(JsonElement obj, string key)
    {
        var value = Field(obj, key);
        return value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out int n) && n > 0 ? n : 0;
    }

    static string SelectionId(JsonElement owner, string property)
    {
        var value = Field(owner, property);
        if (value.ValueKind is JsonValueKind.Undefined or JsonValueKind.Null) return "";
        if (value.ValueKind != JsonValueKind.String || value.GetString() != Label(owner, property, 512))
            throw new Notice(Invalid);
        return value.GetString()!;
    }

    internal static ServiceToolsState Parse(JsonElement list, JsonElement status, JsonElement web)
    {
        var screen = Field(status, "screen");
        var selected = Field(status, "model");
        var current = SelectionId(list, "current");
        if (selected.ValueKind != JsonValueKind.Object || SelectionId(selected, "id") != current)
            throw new Notice("The selected model changed. Refresh to check the new selection.");
        var items = Field(list, "models");
        if (items.ValueKind != JsonValueKind.Array || items.GetArrayLength() > 4096) throw new Notice(Invalid);
        var sync = Field(status, "sync");
        bool linked = Label(sync, "state") is not ("" or "off");
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var duplicate = new HashSet<string>(StringComparer.Ordinal);
        var models = new List<ServiceModel>();
        foreach (var entry in items.EnumerateArray())
        {
            string id = "";
            try
            {
                id = Label(entry, "id", 512);
                if (id.Length == 0 || id != Field(entry, "id").GetString()) throw new Notice(Invalid);
                if (!seen.Add(id)) { duplicate.Add(id); continue; }
                models.Add(ParseEntry(entry, id, current == id ? selected : default, linked, sync));
            }
            catch (Exception error) when (error is Notice or JsonException or InvalidOperationException)
            {
                // No untrusted field value is included in the error. Selection
                // and destination checks can never silently switch to a peer.
                if ((current.Length > 0 && current == id) || Flag(entry, "current") == true)
                    throw new Notice(Invalid);
            }
        }
        // Ambiguous IDs are never selectable, regardless of input order.
        if (duplicate.Count > 0) models.RemoveAll(m => duplicate.Contains(m.Id));
        var model = models.FirstOrDefault(m => m.Id == current);
        if (current.Length > 0 && model == null) throw new Notice(Invalid);
        var verdict = Label(screen, "model");
        bool available = Field(screen, "available").ValueKind == JsonValueKind.String &&
                         Field(screen, "available").GetString() == "";
        bool Has(string feature) => Field(status, "features") is { ValueKind: JsonValueKind.Array } features &&
            features.EnumerateArray().Any(f => f.ValueKind == JsonValueKind.String && f.ValueEquals(feature));
        return new(model, models, Required(web, "enabled"), Required(screen, "enabled"),
            Required(screen, "active"), Required(screen, "checked"),
            linked || model == null || verdict is not ("pass" or "fail") ? "" : verdict, available, linked)
        {
            SkippedModels = items.GetArrayLength() - models.Count,
            Approvals = PermissionChoice.Mode(Field(status, "approvals")),
            AlwaysAsk = PermissionChoice.AlwaysAsk(Field(status, "approvals")),
            Voice = VoiceStatus.Read(status),
            Levels = Has("effort") ? ThinkingLevels.Offered(selected) : null,
            Council = Has("council"),
            Artifacts = Has("artifacts"),
            Commands = Has("commands"),
            Knows = [.. new[] { ("Memory", "memory"), ("Learning", "lessons"), ("Reminders", "ownTools"), ("Personality", "lessons") }.Where(k => Has(k.Item2)).Select(k => k.Item1)],
            Home = Label(sync, "state") != "linked" ? "" : Label(sync, "name", 120) is { Length: > 0 } name ? name : "another machine"
        };
    }

    // The mode, the list, or both. null keeps what the service has.
    internal async Task<(string Mode, string? AlwaysAsk)> SetApprovals(string? mode, string? alwaysAsk, CancellationToken token)
    {
        var change = new Dictionary<string, string>();
        if (mode != null) change["mode"] = mode;
        if (alwaysAsk != null) change["alwaysAsk"] = alwaysAsk;
        using var result = await Request("api/approvals", token, change).ConfigureAwait(false);
        string now = PermissionChoice.Mode(result.RootElement);
        if (mode != null && now != mode) throw new Notice("Oracle kept the previous permission mode.");
        return (now, PermissionChoice.AlwaysAsk(result.RootElement));
    }

    static int? ContextSetting(JsonElement live)
    {
        var value = Field(live, "contextSetting");
        return value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out int n) && (n == ContextSize.Max || n >= 0) ? n : null;
    }

    static ServiceModel ParseEntry(JsonElement entry, string id, JsonElement live, bool linked, JsonElement sync)
    {
        var name = Label(entry, "name", 256);
        var where = Field(entry, "where");
        var source = Label(entry, "source");
        if (name.Length == 0 || source is not ("cache" or "folder" or "machine")) throw new Notice(Invalid);
        bool usable = Required(entry, "usable");
        var machine = where.ValueKind == JsonValueKind.Undefined ? Field(entry, "machine") : where;
        // Linked Oracle marks inference on this PC with an explicit null.
        // The conversation is still shared with the linked home.
        if (machine.ValueKind is not (JsonValueKind.Undefined or JsonValueKind.Null or JsonValueKind.Object))
            throw new Notice(Invalid);
        if (Field(machine, "id").ValueKind != JsonValueKind.Undefined && Label(machine, "id", 512).Length == 0)
            throw new Notice(Invalid);
        if (Field(entry, "pooled").ValueKind != JsonValueKind.Undefined && Flag(entry, "pooled") == null)
            throw new Notice(Invalid);
        var helpers = Label(entry, "poolText", 2048);
        var poolText = Field(entry, "poolText");
        if (poolText.ValueKind != JsonValueKind.Undefined &&
            (poolText.ValueKind != JsonValueKind.String || poolText.GetString()!.Length > 0 && helpers.Length == 0))
            throw new Notice(Invalid);
        bool pooled = Flag(entry, "pooled") == true || helpers.Length > 0;
        bool remote = where.ValueKind == JsonValueKind.Object ||
            (where.ValueKind == JsonValueKind.Undefined && (source == "machine" || linked)) ||
            (where.ValueKind == JsonValueKind.Null && !linked && source == "machine");
        string place = remote ? Label(machine, "name") : "This PC";
        if (place.Length == 0) place = "Another machine";
        if (pooled) place += " + helpers";
        if (linked && !remote) place += " · shared chats";
        string state = Label(live, "state");
        if (state.Length == 0) state = Label(entry, "state");
        if (state is not ("loaded" or "sleeping" or "loading" or "unloaded" or "failed")) state = "unknown";
        return new(id, name, place, state,
            Flag(live, "vision") ?? Flag(entry, "vision"), Flag(live, "tools") ?? Flag(entry, "tools"),
            Count(live, "contextSize"), Math.Max(Count(live, "contextMax"), Count(entry, "contextMax")),
            usable, remote || pooled || linked, Label(entry, "quant", 32))
        {
            Route = new(source, Label(machine, "id", 512), helpers, linked, Label(sync, "id", 512)),
            Reason = state is "unloaded" or "failed" ? Label(live, "message", 600) : "",
            Setting = source == "machine" ? null : ContextSetting(live)
        };
    }

    internal async Task<ServiceToolsState> Load(CancellationToken token)
    {
        using var list = await Request("api/models", token).ConfigureAwait(false);
        using var web = await Request("api/web/status", token).ConfigureAwait(false);
        using var status = await Request("api/status", token).ConfigureAwait(false);
        return Parse(list.RootElement, status.RootElement, web.RootElement);
    }

    internal async Task VerifyDestination(ServiceModel expected, CancellationToken token, bool screen = false)
    {
        var now = await Load(token).ConfigureAwait(false);
        if (screen && !now.ReadyForScreen)
            throw new Notice("Screen readiness changed. Check Models & tools before sending.");
        if (now.Active || now.Current is not { Usable: true } model || !model.SameDestination(expected))
            throw new Notice("The model or destination changed. Refresh and check where the reply will run before sending.");
    }

    internal async Task<string> Select(ServiceModel choice, CancellationToken token)
    {
        if (!choice.Usable) throw new Notice("That model is unavailable.");
        var now = await Load(token).ConfigureAwait(false);
        if (now.Active || !now.Models.Any(m => m.Usable && m.SameDestination(choice)))
            throw new Notice("Model availability changed. Refresh and check where the model runs.");
        using var result = await Request("api/models/select", token, new { id = choice.Id }, 45).ConfigureAwait(false);
        if (!Required(result.RootElement, "ok")) throw new Notice(Invalid);
        return Field(result.RootElement, "notice").ValueKind == JsonValueKind.String
            ? "Switch queued until Oracle finishes its current work." : "Selection accepted. Loading can take a moment.";
    }

    // Both wait on the service while a reply uses the model. Its answer then says so.
    internal async Task<string> Unload(CancellationToken token)
    {
        using var result = await Request("api/models/unload", token, new { }, 60).ConfigureAwait(false);
        if (!Required(result.RootElement, "ok")) throw new Notice(Invalid);
        return Label(result.RootElement, "notice", 600) is { Length: > 0 } later ? later : "Model unloaded. Its memory is free. Your next message loads it again.";
    }

    internal async Task<string> SetContext(ServiceModel expected, int size, CancellationToken token)
    {
        var now = await Load(token).ConfigureAwait(false);
        if (now.Active || now.Current is not { Setting: not null } model || !model.SameDestination(expected))
            throw new Notice("The selected model changed. Check it before changing its context size.");
        using var result = await Request("api/models/context", token, new { id = model.Id, contextSize = size }, 60).ConfigureAwait(false);
        if (Field(result.RootElement, "model").ValueKind != JsonValueKind.Object) throw new Notice(Invalid);
        return ContextSize.Changed(size, model, Label(result.RootElement, "notice", 600));
    }

    internal async Task<string> SetEnabled(bool screen, bool enabled, CancellationToken token)
    {
        var key = screen ? "screenControl" : "webSearch";
        using var result = await Request("api/settings", token, new Dictionary<string, bool> { [key] = enabled }, 120)
            .ConfigureAwait(false);
        if (Required(result.RootElement, key) != enabled) throw new Notice("Oracle kept the previous setting.");
        return (screen ? "Screen control" : "Web search") + (enabled ? " is enabled." : " is off.");
    }

    internal async Task<string> CheckPc(CancellationToken token)
    {
        using var result = await Request("api/screen/check", token, new { }, 90).ConfigureAwait(false);
        return Required(result.RootElement, "ok") ? "PC check passed." : "PC check failed. Check display scaling and desktop permissions.";
    }

    internal async Task<string> Test(ServiceModel expected, CancellationToken token)
    {
        var state = await Load(token).ConfigureAwait(false);
        if (!state.CanTest || state.Current?.SameDestination(expected) != true) throw new Notice("Model or screen state changed. Review it before testing.");
        using var result = await Request("api/screen/test", token, new { }, 1800).ConfigureAwait(false);
        return PointingResult(result.RootElement);
    }

    internal static string PointingResult(JsonElement body)
    {
        var score = Field(body, "hits");
        string verdict = Label(body, "verdict");
        if (score.ValueKind != JsonValueKind.Number || !score.TryGetInt32(out var hits) || hits is < 0 or > 9 ||
            Count(body, "total") != 9 || verdict is not ("pass" or "fail") || verdict == "pass" && hits < 7)
            throw new Notice(Invalid);
        string report = $"{hits} of 9 targets hit. ";
        if (verdict == "pass")
            return report + (Label(body, "coords") == "pixels" ? "Pointing test passed using pixels." : "Pointing test passed.");
        if (Label(body, "habit") == "swapped")
            return report + "Pointing test failed. The model reversed horizontal and vertical positions. Choose another vision model.";
        return report + "Pointing test failed. Screen control needs a passing result with at least 7 hits.";
    }

    internal async Task<string> Stop(CancellationToken token)
    {
        using var result = await Request("api/screen/stop", token, new { }, 5).ConfigureAwait(false);
        if (!Required(result.RootElement, "ok")) throw new Notice(Invalid);
        return "Stop requested. Press Esc if screen control is still active.";
    }

    public void Dispose() => http.Dispose();
}
