using System.Net;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    static async Task ServiceToolsChecks()
    {
        var service = new OracleService(19874);
        const string original = """
            {"current":"local","models":[
              {"id":"local","name":"Qwen 4","source":"folder","state":"unloaded","usable":true,"tools":false,
               "contextMax":131072,"settings":{"systemPrompt":"unused"},"path":"unused"},
              {"id":"remote","name":"Remote vision","source":"machine","machine":{"name":"Delphi"},
               "usable":true,"state":"unloaded","quant":"Q4","vision":true},
              {"id":"shared","name":"Local pool","source":"cache","pooled":true,"state":"unloaded","usable":true},
              {"id":"broken","name":"Broken","source":"folder","usable":false,"state":"unloaded"}]}
            """;
        const string status = """
            {"model":{"id":"local","state":"loaded","tools":true,"vision":true,"contextSize":32768},
             "screen":{"enabled":true,"checked":true,"available":"","active":false,"model":"pass","ask":"unused"}}
            """;
        string listing = original, live = status;
        HttpStatusCode code = HttpStatusCode.OK;
        List<string> writes = [];
        using var api = new ServiceToolsApi(service, new Fake(async (request, token) =>
        {
            var path = request.RequestUri!.AbsolutePath;
            Verify(service.Local(request.RequestUri.AbsoluteUri) && request.RequestUri.Query == "" &&
                request.Headers.GetValues("Origin").Single() == "http://127.0.0.1:19874" &&
                request.Headers.Authorization == null && !request.Headers.Contains("Cookie"), "service-only tool request");
            if (code != HttpStatusCode.OK) return new HttpResponseMessage(code);
            if (request.Method == HttpMethod.Get)
                return Reply(path switch
                {
                    "/api/models" => listing,
                    "/api/status" => live,
                    "/api/web/status" => """{"enabled":true}""",
                    _ => throw new Exception("Unexpected read route")
                });
            writes.Add(path);
            Verify(request.Method == (path == "/api/settings" ? HttpMethod.Put : HttpMethod.Post) &&
                request.Content?.Headers.ContentType?.MediaType == "application/json", "tool JSON verb");
            using var doc = JsonDocument.Parse(await request.Content!.ReadAsByteArrayAsync(token));
            var body = doc.RootElement;
            if (path == "/api/models/select")
            {
                Verify(body.EnumerateObject().Single().Value.GetString() == "remote" &&
                    body.GetProperty("id").GetString() == "remote", "service model id only");
                return Reply("""{"ok":true,"notice":"unused"}""");
            }
            if (path == "/api/settings")
            {
                var field = body.EnumerateObject().Single();
                Verify(field.Name is "screenControl" or "webSearch" && !field.Value.GetBoolean(), "single tool change");
                return Reply("""{"webSearch":false,"screenControl":false}""");
            }
            Verify(!body.EnumerateObject().Any(), "no test or stop payload");
            return Reply(path switch
            {
                "/api/screen/stop" => """{"ok":true}""",
                "/api/screen/check" => """{"ok":false}""",
                "/api/screen/test" => """{"hits":6,"total":9,"verdict":"fail"}""",
                _ => throw new Exception("Unexpected change route")
            });
        }));
        var ct = CancellationToken.None;
        var snapshot = await api.Load(ct);
        Verify(writes.Count == 0 && snapshot is { ScreenEnabled: true, Web: true, Checked: true, CanTest: true, Active: false },
            "service tool page is initially read-only");
        Verify(snapshot.Current is { Name: "Qwen 4", Loaded: true, Context: 32768, Maximum: 131072, Remote: false } &&
            snapshot.Verdict == "pass" && !snapshot.Current.ToString().Contains("unused"), "live model overrides cached metadata");
        var remote = snapshot.Models[1];
        Verify(remote is { Destination: "Delphi", Remote: true, Vision: true, Tools: null } &&
            snapshot.Models[2].Remote && !snapshot.Models[3].Usable, "machine, pooled and unusable models");
        await Reject<Notice>(() => api.Select(snapshot.Models[3], ct), "reject disabled models");
        listing = original.Replace("Delphi", "Other");
        await Reject<Notice>(() => api.Select(remote, ct), "destination changed before selection");
        listing = original;
        live = status.Replace("\"active\":false", "\"active\":true");
        await Reject<Notice>(() => api.Test(snapshot.Current!, ct), "no pointing test during control");
        Verify(writes.Count == 0, "failed preflight prevents changes");
        await api.Stop(ct);
        Verify(writes.Single() == "/api/screen/stop", "direct stop while active");
        live = status;
        Verify((await api.Select(remote, ct)).Contains("queued"), "explicit model switch reports queue");
        Verify((await api.Test(snapshot.Current!, ct)).Contains("failed"), "six hits fail");
        Verify((await api.CheckPc(ct)).Contains("failed"), "PC check reports failure");
        await api.SetEnabled(false, false, ct);
        await api.SetEnabled(true, false, ct);
        Verify(writes.Count == 6, "each approved action runs once");
        live = status.Replace("\"model\":{\"id\"", "\"sync\":{\"state\":\"linked\"},\"model\":{\"id\"");
        listing = original.Replace("\"source\":\"folder\"", "\"source\":\"folder\",\"where\":{\"name\":\"Home\"}");
        Verify(await api.Load(ct) is { Linked: true, CanTest: false, Current.Destination: "Home", Verdict: "" },
            "linked model and PC test kept separate");
        live = status.Replace("32768", "8192");
        listing = original;
        Verify((await api.Load(ct)).Readiness.Contains("16,000"), "real context limit");
        live = status.Replace("local", "stale");
        await Reject<Notice>(() => api.Load(ct), "inconsistent model selection");
        live = status;
        listing = """{"current":"local","models":[],"models":[]}""";
        await Reject<Notice>(() => api.Load(ct), "ambiguous model JSON");
        foreach (var failure in new[] { HttpStatusCode.Redirect, HttpStatusCode.Unauthorized, HttpStatusCode.Locked })
        {
            code = failure;
            await Reject<Notice>(() => api.SetEnabled(true, true, ct), "no retry or fallback for refused action");
        }
        Verify(writes.Count == 6, "no implicit retries");
    }
}
