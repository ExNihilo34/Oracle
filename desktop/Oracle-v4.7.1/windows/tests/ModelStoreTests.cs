using System.Net;
using System.Text;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // Downloading and deleting models. test_together.py does the same with a real service.
    static async Task ModelStoreTests()
    {
        static T Read<T>(string json, Func<JsonElement, T> read) { using var doc = JsonDocument.Parse(json); return read(doc.RootElement); }
        var catalog = Read("""
            [{"id":"acme/small-GGUF:Q4_K_M","name":"Small 4B","params":"4B","description":"Quick.\nSecond line","sizeBytes":2684354560,"fit":"gpu","fitText":"Fits your graphics card","installed":true},
             {"id":"acme/huge-GGUF:Q4_K_M","name":" ","sizeBytes":-4,"fit":"too-big","fitText":"Too big for this PC","installed":"yes"},{"id":"../x","name":"bad"},7]
            """, ModelStore.ReadCatalog);
        Verify(catalog is [{ Name: "Small 4B", Fits: true, Installed: true }, { Name: "acme/huge-GGUF:Q4_K_M", Fits: false, Installed: false, Size: 0 }], "the models Oracle recommends");
        Verify(ModelStore.Line(catalog[0]) == "2.5 GB   ·   Fits your graphics card" && ModelStore.Line(catalog[1]) == "Too big for this PC", "size and fit");
        var kept = Read("""
            {"models":[{"id":"acme/small-GGUF:Q4_K_M","name":"Small 4B","quant":"Q4_K_M","source":"cache","sizeBytes":5,"current":true},{"id":"local/mine","name":"Mine","source":"local"},
             {"id":"acme/small-GGUF:Q4_K_M@c12ecadaedb8","name":"There","source":"cache"}]}
            """, ModelStore.ReadKept);
        Verify(kept is [{ Name: "Small 4B Q4_K_M", Current: true }], "only what Oracle downloaded to this PC");
        var downloads = Read("""
            {"downloads":[{"id":"a/b:Q4","name":"B","done":536870912,"total":2147483648,"state":"downloading"},{"id":"a/c","state":"failed","error":"The disk is full."},{"id":"a/d","state":"failed"},
             {"id":"a/e","state":"done"},{"id":"a/f","state":"cancelled"},{"id":"a/g","state":"downloading","done":9,"total":0}]}
            """, ModelStore.ReadDownloads);
        Verify(string.Join("|", downloads.Select(d => $"{d.Id} {d.Error}")) == $"a/b:Q4 |a/c The disk is full.|a/d {ModelStore.Stopped}|a/g ", "what runs and what stopped");
        Verify(ModelStore.Progress(downloads[0]) == "25%   ·   512 MB of 2.0 GB" && ModelStore.Progress(downloads[3]) == "Starting…" && ModelStore.Part(downloads[3]) == 0, "how far it is: " + ModelStore.Progress(downloads[0]));
        Verify(ModelStore.Progress(downloads[0] with { Done = 2147483647 }).StartsWith("99%", StringComparison.Ordinal) && ModelStore.Part(downloads[0] with { Done = long.MaxValue }) == 1, "100% only when it is all here");
        foreach (string id in new[] { "unsloth/gemma-4-12b-it-GGUF:Q4_K_M", "a/b" }) Verify(ModelStore.Valid(id), id);
        foreach (string id in new[] { "", "gemma", "a/b/c", "../b", "a/b:Q4\n", "a/b@c12e", "a/b:Q 4", "https://huggingface.co/a/b", "a/" + new string('b', 200) }) Verify(!ModelStore.Valid(id), "not a model: " + id);
        foreach (var bad in new[] { "{}", "7", """{"models":5,"downloads":{}}""" })
            foreach (var read in new Action[] { () => Read(bad, ModelStore.ReadCatalog), () => Read(bad, ModelStore.ReadKept), () => Read(bad, ModelStore.ReadDownloads) })
                try { read(); Verify(false, "unreadable " + bad); } catch (JsonException) { Verify(true, "unreadable"); }

        var sent = new List<string>();
        string? refusal = null;
        using var api = new OracleChats(new OracleService(19487), new Fake(async (request, token) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            if (request.Method == HttpMethod.Get)
                return Reply(route switch { "/api/ping" => """{"app":"oracle","version":"3.9.0"}""", "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""", _ => throw new Exception("Unexpected read " + route) });
            sent.Add($"{request.Method} {route} {await request.Content!.ReadAsStringAsync(token)}");
            if (refusal != null) return new(HttpStatusCode.Conflict) { Content = new StringContent(JsonSerializer.Serialize(new { error = refusal }), Encoding.UTF8, "application/json") };
            return new(route == "/api/models/download" ? HttpStatusCode.Accepted : HttpStatusCode.OK) { Content = new StringContent("""{"ok":true}""", Encoding.UTF8, "application/json") };
        }));
        await api.DownloadModel(" a/b:Q4 ", default);
        await api.CancelDownload("a/b:Q4", default);
        await api.DeleteModel("a/b:Q4", default);
        Verify(string.Join("|", sent) == """POST /api/models/download {"id":"a/b:Q4"}|POST /api/models/download/cancel {"id":"a/b:Q4"}|DELETE /api/models?id=a%2Fb%3AQ4 {}""", "each change: " + string.Join("|", sent));
        foreach (string id in new[] { "", "local", "a/b@c12ecadaedb8", "a/b&x=1" })
            foreach (var change in new Func<string, CancellationToken, Task>[] { api.DownloadModel, api.CancelDownload, api.DeleteModel }) await Reject<Notice>(() => change(id, default), "only a model");
        Verify(sent.Count == 3, "refused before anything is sent");
        refusal = "This model is writing a reply.";
        try { await api.DeleteModel("a/b", default); Verify(false, "refused"); }
        catch (Notice reason) { Verify(reason.Message == refusal, "Oracle's own reason: " + reason.Message); }
        Console.WriteLine("Downloading and deleting models passed.");
    }
}
