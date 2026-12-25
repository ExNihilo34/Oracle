using System.Globalization;
using System.Net.Http;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

// A model Oracle recommends. Fits: this PC, alone or with its other machines, has the memory for it.
internal sealed record StoreModel(string Id, string Name, string Params, string About, long Size, bool Fits, string FitText, bool Installed);
// State: "downloading", or "failed" with what is there so far.
internal sealed record StoreDownload(string Id, string Name, long Done, long Total, string State, string Error);
// A model Oracle downloaded to this PC. Own files, found in a folder, are never listed: Oracle doesn't delete them.
internal sealed record KeptModel(string Id, string Name, long Size, bool Current);

// The same words and rules as on Oracle's page (settings.js, downloads.js).
internal static partial class ModelStore
{
    internal const string Intro = "Models are files from Hugging Face. Once one is here, it runs on this PC, without the internet.",
        ByName = "A GGUF model from Hugging Face as user/repo:QUANT, for example unsloth/gemma-4-12b-it-GGUF:Q4_K_M",
        BadName = "Use the form user/repo:QUANT, for example unsloth/gemma-4-12b-it-GGUF:Q4_K_M.",
        NoneKept = "Models you download appear here. Oracle never deletes model files of your own.",
        Stopped = "The download stopped before it finished.";

    // What the service takes too.
    [GeneratedRegex(@"^[A-Za-z0-9][\w.-]*/[\w.-]+(:[\w.-]+)?\z")] private static partial Regex Name();
    internal static bool Valid(string id) => id.Length <= 200 && Name().IsMatch(id);

    internal static string Size(long bytes) => bytes <= 0 ? "" : (bytes / (1024d * 1024 * 1024)) switch
    {
        >= 100 and var gb => gb.ToString("0", CultureInfo.InvariantCulture) + " GB",
        >= 1 and var gb => gb.ToString("0.0", CultureInfo.InvariantCulture) + " GB",
        var gb => Math.Max(1, Math.Round(gb * 1024)).ToString("0", CultureInfo.InvariantCulture) + " MB"
    };
    internal static double Part(StoreDownload now) => now.Total > 0 ? Math.Clamp((double)now.Done / now.Total, 0, 1) : 0;
    internal static string Progress(StoreDownload now) => now.Total <= 0 ? "Starting…"
        : $"{Math.Floor(Part(now) * 100):0}%   ·   {(now.Done > 0 ? Size(now.Done) : "0 MB")} of {Size(now.Total)}";
    internal static string Line(StoreModel model) => string.Join("   ·   ", new[] { Size(model.Size), model.FitText }.Where(t => t.Length > 0));

    static long Bytes(JsonElement row, string key) => Knowledge.Field(row, key) is { ValueKind: JsonValueKind.Number } value && value.TryGetInt64(out long n) && n > 0 ? n : 0;
    static string Named(JsonElement row, string id) => Knowledge.OneLine(Knowledge.Text(row, "name"), 120) is { Length: > 0 } name ? name : id;

    internal static StoreModel[] ReadCatalog(JsonElement root)
    {
        if (root.ValueKind != JsonValueKind.Array) throw new JsonException();
        return [.. root.EnumerateArray().Take(100).Select(m => (Id: Knowledge.Text(m, "id"), m)).Where(m => Valid(m.Id))
            .Select(m => new StoreModel(m.Id, Named(m.m, m.Id), Knowledge.OneLine(Knowledge.Text(m.m, "params"), 30), Knowledge.OneLine(Knowledge.Text(m.m, "description"), 400),
                Bytes(m.m, "sizeBytes"), Knowledge.Text(m.m, "fit") != "too-big", Knowledge.OneLine(Knowledge.Text(m.m, "fitText"), 160), Knowledge.Yes(m.m, "installed")))];
    }
    internal static KeptModel[] ReadKept(JsonElement root)
    {
        if (Knowledge.Field(root, "models").ValueKind != JsonValueKind.Array) throw new JsonException();
        return [.. Knowledge.List(root, "models", 1000).Select(m => (Id: Knowledge.Text(m, "id"), m)).Where(m => Knowledge.Text(m.m, "source") == "cache" && Valid(m.Id))
            .Select(m => new KeptModel(m.Id, string.Join(' ', new[] { Named(m.m, m.Id), Knowledge.OneLine(Knowledge.Text(m.m, "quant"), 30) }.Where(t => t.Length > 0)), Bytes(m.m, "sizeBytes"), Knowledge.Yes(m.m, "current")))];
    }
    internal static StoreDownload[] ReadDownloads(JsonElement root)
    {
        if (Knowledge.Field(root, "downloads").ValueKind != JsonValueKind.Array) throw new JsonException();
        return [.. Knowledge.List(root, "downloads", 100).Select(d => (Id: Knowledge.Text(d, "id"), State: Knowledge.Text(d, "state"), d))
            .Where(d => Valid(d.Id) && d.State is "downloading" or "failed")
            .Select(d => new StoreDownload(d.Id, Named(d.d, d.Id), Bytes(d.d, "done"), Bytes(d.d, "total"), d.State,
                d.State != "failed" ? "" : Knowledge.OneLine(Privacy.Mask(Knowledge.Text(d.d, "error")), 400) is { Length: > 0 } error ? error : Stopped))];
    }
}

internal sealed partial class OracleChats
{
    const string LateModels = "Oracle took too long. Open this window again to see how things are now.";
    async Task ChangeModels(HttpMethod method, string path, object body, CancellationToken token)
    {
        await ConfirmService(token);
        // Deleting a large file, or taking a model out of memory first, can take a while.
        await Request(method, path, body, Done, token, seconds: 60, explained: true, late: LateModels);
    }
    static string ModelId(string id) => ModelStore.Valid(id.Trim()) ? id.Trim() : throw new Notice(ModelStore.BadName);

    internal Task<StoreModel[]> Catalog(CancellationToken token) => Request(HttpMethod.Get, "api/catalog", null, ModelStore.ReadCatalog, token, explained: true, late: LateModels);
    internal Task<KeptModel[]> KeptModels(CancellationToken token) => Request(HttpMethod.Get, "api/models", null, ModelStore.ReadKept, token, explained: true, late: LateModels);
    internal Task<StoreDownload[]> Downloads(CancellationToken token) => Request(HttpMethod.Get, "api/status", null, ModelStore.ReadDownloads, token, explained: true, late: LateModels);
    // Starts it, or goes on with one that stopped.
    internal async Task DownloadModel(string id, CancellationToken token) => await ChangeModels(HttpMethod.Post, "api/models/download", new { id = ModelId(id) }, token);
    // Stops it and deletes what is there so far.
    internal async Task CancelDownload(string id, CancellationToken token) => await ChangeModels(HttpMethod.Post, "api/models/download/cancel", new { id = ModelId(id) }, token);
    internal async Task DeleteModel(string id, CancellationToken token) => await ChangeModels(HttpMethod.Delete, "api/models?id=" + Uri.EscapeDataString(ModelId(id)), new { }, token);
}
