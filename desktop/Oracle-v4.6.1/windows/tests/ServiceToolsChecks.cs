using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;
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
        const string oracle = """{"app":"oracle","version":"3.5.0"}""";
        const string access = """{"authenticated":true,"local":true,"pairingRequired":false}""";
        string approvals = "", kept = "", now = "ask";
        string? list = null;
        string listing = original, live = status, ping = oracle, auth = access;
        static HttpResponseMessage Refused(string why) { var answer = Reply(why); answer.StatusCode = HttpStatusCode.BadRequest; return answer; }
        string unloading = """{"ok":true}""";
        HttpStatusCode code = HttpStatusCode.OK;
        List<string> reads = [], writes = [];
        using var api = new ServiceToolsApi(service, new Fake(async (request, token) =>
        {
            var path = request.RequestUri!.AbsolutePath;
            Verify(service.Local(request.RequestUri.AbsoluteUri) && request.RequestUri.Query == "" &&
                request.Headers.GetValues("Origin").Single() == "http://127.0.0.1:19874" &&
                request.Headers.Authorization == null && !request.Headers.Contains("Cookie"), "service-only tool request");
            // Count attempts before any simulated refusal. Even one rejected
            // write would mean the client crossed the trust boundary.
            if (request.Method == HttpMethod.Get) reads.Add(path);
            else writes.Add(path);
            if (code != HttpStatusCode.OK) return new HttpResponseMessage(code);
            if (request.Method == HttpMethod.Get)
            {
                Verify(request.Content == null, "preflight reads send no payload");
                return Reply(path switch
                {
                    "/api/ping" => ping,
                    "/api/auth" => auth,
                    "/api/models" => listing,
                    "/api/status" => live,
                    "/api/web/status" => """{"enabled":true}""",
                    _ => throw new Exception("Unexpected read route")
                });
            }
            Verify(request.Method == (path is "/api/settings" or "/api/approvals" ? HttpMethod.Put : HttpMethod.Post) &&
                request.Content?.Headers.ContentType?.MediaType == "application/json", "tool JSON verb");
            using var doc = JsonDocument.Parse(await request.Content!.ReadAsByteArrayAsync(token));
            var body = doc.RootElement;
            if (path == "/api/models/select")
            {
                Verify(body.EnumerateObject().Single().Value.GetString() == "remote" &&
                    body.GetProperty("id").GetString() == "remote", "service model id only");
                return Reply("""{"ok":true,"notice":"unused"}""");
            }
            if (path == "/api/models/context")
            {
                Verify(body.EnumerateObject().Count() == 2 && body.GetProperty("id").GetString() == "local", "context size of the selected model only");
                int size = body.GetProperty("contextSize").GetInt32();
                return size == 7 ? Refused("""{"error":"This model takes at most 4 tokens of context."}""")
                    : size == 8 ? Refused("""{"error":["odd"]}""")
                    : Reply("{\"model\":{\"id\":\"local\"},\"notice\":\"" + (size == 9 ? "It reloads once the reply is finished." : "") + "\"}");
            }
            if (path == "/api/approvals")
            {
                Verify(body.EnumerateObject().All(f => f.Name is "mode" or "alwaysAsk"), "permission choices only");
                if (body.TryGetProperty("alwaysAsk", out var words)) list = words.GetString();
                if (body.TryGetProperty("mode", out var chosen)) now = chosen.GetString()!;
                Verify(now is "ask" or "auto" or "bypass", "permission mode only");
                string mode = kept == "" ? now : kept;
                return Reply(list == null ? "{\"mode\":\"" + mode + "\"}" : JsonSerializer.Serialize(new
                    { mode = mode == "bypass" ? "auto" : mode, bypass = mode == "bypass", alwaysAsk = list }));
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
                "/api/models/unload" => unloading,
                "/api/screen/check" => """{"ok":false}""",
                "/api/screen/test" => """{"hits":6,"total":9,"verdict":"fail"}""",
                _ => throw new Exception("Unexpected change route")
            });
        }));
        var ct = CancellationToken.None;
        var snapshot = await api.Load(ct);
        Verify(snapshot is { Approvals: "", AlwaysAsk: null }, "a service before 3.7 has no Auto");
        foreach (var (mode, expected) in new[] { ("\"auto\"", "auto"), ("\"ask\"", "ask"), ("\"always\"", "ask"), ("true", "ask") })
        {
            approvals = mode;
            live = status.Replace("{\"model\"", "{\"approvals\":{\"mode\":" + approvals + "},\"model\"");
            Verify((await api.Load(ct)).Approvals == expected, "permission mode " + mode);
        }
        // Service 3.8: "mode" stays "auto" for older apps, "bypass" says the rest.
        foreach (var (given, mode, words) in new[]
        {
            ("""{"mode":"auto","bypass":true,"alwaysAsk":"Broker bot"}""", "bypass", "Broker bot"), ("""{"mode":"auto","bypass":false,"alwaysAsk":""}""", "auto", ""),
            ("""{"mode":"ask","bypass":"yes","alwaysAsk":"x"}""", "ask", null), ("""{"mode":"ask","bypass":false,"alwaysAsk":7}""", "ask", null)
        })
        {
            live = status.Replace("{\"model\"", "{\"approvals\":" + given + ",\"model\"");
            Verify(await api.Load(ct) is var read && read.Approvals == mode && read.AlwaysAsk == words, "permissions " + given);
        }
        live = status;
        Verify(await api.SetApprovals("auto", null, ct) == ("auto", null) && await api.SetApprovals("ask", null, ct) == ("ask", null) &&
            writes.SequenceEqual(["/api/approvals", "/api/approvals"]), "change the permission mode");
        list = "";
        Verify(await api.SetApprovals("bypass", null, ct) == ("bypass", "") && await api.SetApprovals(null, "Broker bot", ct) == ("bypass", "Broker bot") &&
            await api.SetApprovals("ask", "", ct) == ("ask", ""), "bypass and the list");
        kept = "ask";
        await Reject<Notice>(() => api.SetApprovals("bypass", null, ct), "an unconfirmed mode is reported");
        Verify(PermissionChoice.Note("bypass").Contains("without asking") && PermissionChoice.Note("bypass").Contains("trading and money") &&
            PermissionChoice.Name("something new") == "Ask" && PermissionChoice.Count(1) == "1 action without asking", "words for the permissions");
        writes.Clear();
        Verify(writes.Count == 0 && snapshot is { ScreenEnabled: true, Web: true, Checked: true, CanTest: true, Active: false },
            "service tool page is initially read-only");
        Verify(snapshot.Current is { Name: "Qwen 4", Loaded: true, Context: 32768, Maximum: 131072, Remote: false } &&
            snapshot.Verdict == "pass" && !snapshot.Current.ToString().Contains("unused"), "live model overrides cached metadata");
        var remote = snapshot.Models[1];
        Verify(remote is { Destination: "Delphi", Remote: true, Vision: true, Tools: null } &&
            snapshot.Models[2].Remote && !snapshot.Models[3].Usable, "machine, pooled and unusable models");

        async Task RefuseChanges(string reason, bool expectAuth)
        {
            (string Name, Func<Task> Run)[] actions =
            [
                ("select model", () => api.Select(remote, ct)),
                ("check PC", () => api.CheckPc(ct)),
                ("enable screen control", () => api.SetEnabled(true, true, ct)),
                ("enable search", () => api.SetEnabled(false, true, ct)),
                ("test pointing", () => api.Test(snapshot.Current!, ct))
            ];
            foreach (var (name, run) in actions)
            {
                reads.Clear();
                await Reject<Notice>(run, $"{name}: {reason}");
                Verify(writes.Count == 0 && reads.Contains("/api/ping") && reads.Contains("/api/auth") == expectAuth,
                    $"{name} blocked before a write: {reason}");
            }
        }
        foreach (var invalid in new[]
        {
            """{"app":"other","version":"3.6.1"}""",
            """{"app":"oracle","version":"3.4.9"}""",
            """{"app":"oracle","version":"3.5"}"""
        })
        {
            ping = invalid;
            await RefuseChanges("unrecognized service or protocol", false);
        }
        ping = oracle;
        foreach (var denied in new[]
        {
            """{"authenticated":false,"local":true,"pairingRequired":false}""",
            """{"authenticated":true,"local":false,"pairingRequired":false}""",
            """{"authenticated":true,"local":true,"pairingRequired":true}""",
            """{"authenticated":true,"local":true}"""
        })
        {
            auth = denied;
            await RefuseChanges("local access not confirmed", true);
        }
        auth = access;

        // Keep the current model ID and label constant. A display string
        // alone cannot tell whether the same machines will see a message.
        string CurrentModel(Action<JsonObject> change)
        {
            var data = JsonNode.Parse(original)!;
            change(data["models"]![0]!.AsObject());
            return data.ToJsonString();
        }
        await api.VerifyDestination(snapshot.Current!, ct);
        listing = CurrentModel(model =>
        {
            model["source"] = "cache";
            model["pooled"] = true;
            model["poolText"] = "Helper A";
        });
        var pooled = (await api.Load(ct)).Current!;
        Verify(pooled.Remote, "helpers make an otherwise local model remote");
        await api.VerifyDestination(pooled, ct);
        listing = listing.Replace("Helper A", "Helper B");
        await Reject<Notice>(() => api.VerifyDestination(pooled, ct), "helper roster changed for same model");

        listing = CurrentModel(model =>
        {
            model["source"] = "machine";
            model["machine"] = new JsonObject { ["id"] = "a123456789abcdef", ["name"] = "Delphi" };
        });
        var machine = (await api.Load(ct)).Current!;
        Verify(machine is { Remote: true, Destination: "Delphi" }, "model runs on named machine");
        await api.VerifyDestination(machine, ct);
        listing = listing.Replace("a123456789abcdef", "b123456789abcdef");
        await Reject<Notice>(() => api.VerifyDestination(machine, ct), "same machine name, different machine ID");

        string linked = status.Replace("\"model\":{\"id\"", "\"sync\":{\"state\":\"linked\"},\"model\":{\"id\"");
        listing = CurrentModel(model => model["where"] = new JsonObject { ["name"] = "Home" });
        var unlinked = (await api.Load(ct)).Current!;
        var (keptList, keptLive) = (listing, live);
        Verify((await api.Load(ct)).Home == "", "this PC's own chats");
        live = linked;
        Verify((await api.Load(ct)).Home == "another machine", "shared chats without a name");
        live = linked.Replace("\"state\":\"linked\"", "\"state\":\"linked\",\"name\":\"Studio Mac\"");
        Verify((await api.Load(ct)).Home == "Studio Mac", "the machine that keeps the chats");
        live = linked.Replace("\"state\":\"linked\"", "\"state\":\"offline\",\"name\":\"Studio Mac\"");
        Verify((await api.Load(ct)).Home == "", "out of reach: this PC's own chats and seats");
        live = keptLive;
        const string gone = "MacBook Air stopped lending its memory to Qwen 4, so the model was unloaded. " +
            "It loads again when MacBook Air is back or with your next message.";
        listing = original;
        live = status.Replace("\"state\":\"loaded\"", $"\"state\":\"unloaded\",\"message\":\"{gone}\"");
        Verify((await api.Load(ct)).Current is { State: "unloaded" } away && away.Reason == gone, "why the model was unloaded");
        live = status.Replace("\"state\":\"loaded\"", $"\"state\":\"loaded\",\"message\":\"{gone}\"");
        Verify((await api.Load(ct)).Current!.Reason == "", "a loaded model needs no reason");
        (listing, live) = (keptList, keptLive);
        live = linked;
        await Reject<Notice>(() => api.VerifyDestination(unlinked, ct), "storage link changed for unchanged inference machine");
        listing = CurrentModel(model => model["where"] = null);
        var linkedLocal = await api.Load(ct);
        Verify(linkedLocal is { Linked: true, CanTest: false, Current.Remote: true } &&
            linkedLocal.Current.Destination.StartsWith("This PC", StringComparison.Ordinal),
            "local inference with linked storage keeps the remote warning");
        await api.VerifyDestination(linkedLocal.Current!, ct);
        live = status;
        await Reject<Notice>(() => api.VerifyDestination(linkedLocal.Current!, ct), "storage link disconnected");
        listing = original;
        Verify(writes.Count == 0, "all destination checks are read-only");
        await Reject<Notice>(() => api.Select(snapshot.Models[3], ct), "reject disabled models");
        listing = original.Replace("Delphi", "Other");
        await Reject<Notice>(() => api.Select(remote, ct), "destination changed before selection");
        listing = original;
        live = status.Replace("\"active\":false", "\"active\":true");
        await Reject<Notice>(() => api.Test(snapshot.Current!, ct), "no pointing test during control");
        Verify(writes.Count == 0, "failed preflight prevents changes");
        reads.Clear();
        ping = auth = "{}";
        await api.Stop(ct);
        Verify(reads.Count == 0 && writes.Single() == "/api/screen/stop", "direct stop while active even if identity checks are unavailable");
        ping = oracle;
        auth = access;
        live = status;
        Verify((await api.Select(remote, ct)).Contains("queued"), "explicit model switch reports queue");
        Verify((await api.Test(snapshot.Current!, ct)).Contains("failed"), "six hits fail");
        Verify((await api.CheckPc(ct)).Contains("failed"), "PC check reports failure");
        await api.SetEnabled(false, false, ct);
        await api.SetEnabled(true, false, ct);
        Verify(writes.Count == 6, "each approved action runs once");

        // Unloading and the context size. The service says so when it waits for a reply.
        Verify((await api.Unload(ct)).Contains("loads it again"), "unload the model");
        unloading = """{"ok":true,"notice":"Oracle unloads it once the reply is finished."}""";
        Verify(await api.Unload(ct) == "Oracle unloads it once the reply is finished.", "unload waits for the reply");
        Verify(snapshot.Current!.Setting == null, "a service without context sizes");
        await Reject<Notice>(() => api.SetContext(snapshot.Current!, 8192, ct), "no size without the choice");
        live = status.Replace("\"contextSize\":32768", "\"contextSize\":32768,\"contextSetting\":-1");
        var sized = (await api.Load(ct)).Current!;
        Verify(sized is { Setting: -1, Maximum: 131072 }, "the chosen size");
        writes.Clear();
        Verify((await api.SetContext(sized, 0, ct)).Contains("Reloading Qwen 4 with a context size of Auto") &&
            await api.SetContext(sized, 9, ct) == "It reloads once the reply is finished.", "change the size");
        foreach (var (wrong, reason) in new[] { (7, "at most 4 tokens"), (8, "could not complete") })
        {
            try { await api.SetContext(sized, wrong, ct); Verify(false, "a refused size"); }
            catch (Notice refused) { Verify(refused.Message.Contains(reason), "why a size is refused"); }
        }
        Verify(writes.Count == 4, "each size is sent once");
        await Reject<Notice>(() => api.SetContext(remote, 8192, ct), "the size of another model");
        foreach (var odd in new[] { "\"8192\"", "-2", "1.5", "null" })
        {
            live = status.Replace("\"contextSize\":32768", "\"contextSetting\":" + odd);
            Verify((await api.Load(ct)).Current!.Setting == null, "an unreadable size " + odd);
        }
        live = status.Replace("\"contextSize\":32768", "\"contextSetting\":0");
        listing = CurrentModel(model => { model["source"] = "machine"; model["machine"] = new JsonObject { ["name"] = "Delphi" }; });
        Verify((await api.Load(ct)).Current!.Setting == null, "a model on another machine has its size there");
        Verify(writes.Count == 4, "reading changes nothing");
        listing = original;
        live = status;

        // The same rows and words as ui/context.js and the phone apps.
        Verify(string.Join(" ", new[] { 0, 512, 1500, 16384, 40960, 1048576, 1572864 }.Select(ContextSize.Short)) == " 512 1K 16K 40K 1M 1536K", "short sizes");
        Verify(ContextSize.Rows(0, 0).Select(r => r.Label).SequenceEqual(["Auto", "8K", "16K", "32K", "64K", "128K", "256K", "Max"]), "every size");
        Verify(ContextSize.Rows(40960, 131072).Select(r => r.Label).SequenceEqual(["Auto", "8K", "16K", "32K", "40K", "64K", "Max (128K)"]), "an unusual size is listed");
        Verify(ContextSize.Rows(131072, 131072).Length == 6 && ContextSize.Checked(131072, 131072) == -1 && ContextSize.Checked(-1, 0) == -1 &&
            ContextSize.Checked(8192, 131072) == 8192 && ContextSize.Checked(-7, 0) == 0, "the ticked row");
        Verify(ContextSize.Changed(-1, sized with { State = "unloaded" }, "") == "Context size Max (128K). It applies when Qwen 4 loads.", "a size for later");
        live = linked;
        listing = original.Replace("\"source\":\"folder\"", "\"source\":\"folder\",\"where\":{\"name\":\"Home\"}");
        Verify(await api.Load(ct) is { Linked: true, CanTest: false, Current.Destination: "Home", Verdict: "" },
            "linked model and PC test kept separate");
        live = status.Replace("32768", "8192");
        listing = original;
        Verify((await api.Load(ct)).Readiness.Contains("16,000"), "real context limit");
        await Reject<Notice>(() => api.VerifyDestination(snapshot.Current!, ct, true), "screen needs sufficient active context");
        Verify(snapshot.ReadyForScreen && !(snapshot with { Checked = false }).ReadyForScreen &&
            !(snapshot with { Active = true }).ReadyForScreen && !(snapshot with { Verdict = "" }).ReadyForScreen &&
            !(snapshot with { Available = false }).ReadyForScreen && !(snapshot with { ScreenEnabled = false }).ReadyForScreen &&
            !(snapshot with { Current = snapshot.Current! with { Vision = false } }).ReadyForScreen, "all pointing prerequisites");
        string Result(object value) => ServiceToolsApi.PointingResult(JsonSerializer.SerializeToElement(value));
        Verify(Result(new { hits = 7, total = 9, verdict = "pass", coords = "pixels" }).Contains("passed using pixels") &&
            Result(new { hits = 3, total = 9, verdict = "fail", habit = "swapped" }).Contains("reversed"),
            "explain coordinate format without changing score");
        foreach (object bad in new object[]
        {
            new { total = 9, verdict = "fail" }, new { hits = -1, total = 9, verdict = "fail" },
            new { hits = 6, total = 9, verdict = "pass" }, new { hits = 10, total = 9, verdict = "pass" },
            new { hits = 7, total = 8, verdict = "pass" }, new { hits = "9", total = 9, verdict = "pass" }
        })
        {
            bool rejected = false;
            try { _ = Result(bad); } catch (Notice) { rejected = true; }
            Verify(rejected, "reject inconsistent screen scores");
        }
        live = status.Replace("local", "stale");
        await Reject<Notice>(() => api.Load(ct), "inconsistent model selection");
        live = status;
        listing = """{"current":"local","models":[],"models":[]}""";
        await Reject<Notice>(() => api.Load(ct), "ambiguous model JSON");
        listing = original;
        foreach (var failure in new[] { HttpStatusCode.Redirect, HttpStatusCode.Unauthorized, HttpStatusCode.Locked })
        {
            reads.Clear();
            code = failure;
            await Reject<Notice>(() => api.SetEnabled(true, true, ct), "no retry or fallback for refused action");
            Verify(reads.SequenceEqual(["/api/ping"]), "a refused first check ends the request without retries");
        }
        Verify(writes.Count == 4, "no implicit retries");
    }
}
