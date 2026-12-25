using System.Net;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    static async Task MachineMonitorTests()
    {
        const string fullId = "0123456789abcdef0123456789abcdef";
        const string mac = """
            {"name":"Delphi","id":"0123456789abcdef0123456789abcdef","os":"macos","state":"ok",
             "live":{"name":"Delphi","os":"macos","version":"3.6.0",
              "ram":{"usedBytes":3456,"totalBytes":7890},"cpu":{"percent":23.5},
              "gpus":[{"name":"Apple M5 Pro","vendor":"apple","percent":54}],
              "models":{"loaded":[{"id":"gemma","name":"Gemma 4","state":"loaded"},
                                  {"id":"qwen","name":"Qwen 3","state":"loading","progress":0.61}],
               "replies":[{"machine":"Elsewhere","phase":"writing","tokensPerSecond":69},
                          {"machine":"","model":"gemma","phase":"writing","tokens":80,"seconds":4,"tokensPerSecond":20}],
               "forOthers":2,"last":{"model":"gemma","tokensPerSecond":21.7}}}}
            """;
        const string model = """
            {"name":"Gemma 4 · Delphi","id":"gemma@0123456789ab","machine":{"name":"Delphi","id":"0123456789ab"},
             "source":"machine","state":"unloaded","quant":"Q4_K_M","vision":true,"tools":false,
             "contextMax":8192,"settings":{"systemPrompt":"do not copy"}}
            """;
        const string second = """
            {"name":"Qwen 3","id":"qwen@0123456789ab","machine":{"name":"Delphi","id":"0123456789ab"},
             "source":"machine","state":"loaded","contextMax":0}
            """;
        static string Machines(params string[] rows) => "{\"machines\":[" + string.Join(",", rows) + "]}";
        static string Models(params string[] rows) => "{\"current\":\"gemma@0123456789ab\",\"models\":[" +
            string.Join(",", rows) + "]}";
        var service = new OracleService(18445);
        var paths = new List<string>();
        string monitor = Machines("""{"name":"This PC","self":true,"os":"windows","state":"ok"}""", mac);
        string catalog = Models(model, second,
            """{"id":"local","source":"folder","name":"do not copy"}""",
            """{"id":"other@0123456789ab","source":"machine","machine":{"id":"0123456789ab","name":"Elsewhere"},"name":"do not copy"}""");
        using var reader = new MachineMonitor(service, new Fake((request, _) =>
        {
            var uri = request.RequestUri!;
            Verify(service.Local(uri.AbsoluteUri) && request.Method == HttpMethod.Get && request.Content == null &&
                uri.Query == "" && request.Headers.Authorization == null && !request.Headers.Contains("Cookie"),
                "Delphi uses anonymous read-only loopback calls");
            paths.Add(uri.AbsolutePath);
            return Task.FromResult(uri.AbsolutePath switch
            {
                "/api/monitor" => Reply(monitor),
                "/api/models" => Reply(catalog),
                _ => throw new Exception("Unexpected monitor request")
            });
        }));
        var live = await reader.Read("", default);
        Verify(paths.SequenceEqual(["/api/monitor", "/api/models"]), "Delphi uses only monitor and models");
        Verify(live is { Online: true, Cpu: 23.5, GpuName: "Apple M5 Pro", Gpu: 54, RamUsed: 3456, RamTotal: 7890,
            Version: "3.6.0", LoadedName: "Gemma 4", Replies: 1, Machine: { Name: "Delphi", Kind: "Mac   ·   macOS" }, ForOthers: 2, Phase: "writing", ReplyTokens: 80,
            ReplySeconds: 4, LiveRate: 20, LastRate: 21.7, Progress: .61 }, "Delphi live readings and local reply");
        Verify(live.Models.Count == 2 && live.Models[0] == new MachineModel("Gemma 4", "Q4_K_M", true, false, 8192, true, true, null) &&
            live.Models[1] == new MachineModel("Qwen 3", "", null, null, null, false, false, .61),
            "Delphi model capabilities and actual residency override cached catalog state");
        var projection = JsonSerializer.Serialize(live);
        Verify(!projection.Contains("do not copy") && !projection.Contains(fullId[..12]), "no machine IDs, settings or unrelated fields");

        foreach (var bad in new[]
        {
            model.Replace("gemma@", "gemma@extra@"),
            model.Replace("gemma@0123456789ab", "gemma@aaaaaaaaaaaa"),
            model.Replace("\"id\":\"0123456789ab\"", "\"id\":\"aaaaaaaaaaaa\""),
            model.Replace("\"source\":\"machine\"", "\"source\":\"folder\""),
            model.Replace("\"source\":", "\"where\":null,\"source\":"),
            model.Replace("Gemma 4 · Delphi", "192.0.2.1"),
            model.Replace("\"state\":\"unloaded\"", "\"state\":\"downloading\""),
            model.Replace("\"source\":", "\"usable\":false,\"source\":")
        })
        {
            catalog = Models(bad);
            Verify((await reader.Read("", default)).Models.Count == 0, "Delphi rejects mismatched or unsafe catalog metadata");
        }
        catalog = Models(model, model);
        Verify((await reader.Read("", default)).Models.Count == 0, "duplicate model IDs hidden");
        catalog = "{";
        Verify(await reader.Read("", default) is { Online: true, Cpu: 23.5, Models.Count: 0 }, "catalog failure preserves live readings");
        monitor = Machines(mac.Replace("23.5", "123.5").Replace("3456,", "9999,").Replace("0.61", "-1"));
        Verify(await reader.Read("", default) is { Online: true, Cpu: null, RamUsed: null, Progress: null },
            "impossible telemetry shown as unknown");

        foreach (var (body, state) in new[]
        {
            (Machines(), "missing"),
            (Machines(mac.Replace("\"state\":\"ok\"", "\"self\":true,\"state\":\"ok\"")), "missing"),
            (Machines(mac, mac), "ambiguous"),
            (Machines(mac, """{"name":"Other","id":"0123456789abaaaaaaaaaaaaaaaaaaaa"}"""), "ambiguous"),
            (Machines(mac.Replace(fullId, fullId[..12])), "ambiguous"),
            (Machines(mac.Replace("\"os\":\"macos\",\"version\"", "\"os\":\"windows\",\"version\"")), "unavailable"),
            (Machines(mac.Replace("\"ok\"", "\"paused\"")), "paused"),
            (Machines(mac.Replace("\"ok\"", "\"offline\"")), "offline"),
            (Machines(mac.Replace("\"ok\"", "\"old\"")), "old"),
            (Machines(mac.Replace("\"ok\"", "\"failed\"")), "failed"),
            ("""{ "machines":[], "machines":[] }""", "unavailable"),
            ("{}", "unavailable")
        })
        {
            monitor = body;
            paths.Clear();
            var snapshot = await reader.Read("", default);
            Verify(!snapshot.Online && snapshot.State == state && snapshot.Cpu == null && snapshot.Models.Count == 0 &&
                paths.SequenceEqual(["/api/monitor"]), "no stale data or catalog lookup for " + state);
        }
        // A MacBook and a PC beside the Mac mini. Any of them can be shown.
        const string bookId = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", pcId = "cccccccccccccccccccccccccccccccc";
        string book = mac.Replace(fullId, bookId).Replace("Delphi", "Travel MacBook Air").Replace("23.5", "11.5");
        string pc = mac.Replace(fullId, pcId).Replace("Delphi", "Studio PC").Replace("\"macos\"", "\"windows\"")
            .Replace("{\"name\":\"Apple M5 Pro\",\"vendor\":\"apple\"", "{\"name\":\"RTX 4060\",\"vendor\":\"nvidia\"");
        monitor = Machines(mac.Replace("\"ok\"", "\"offline\""), book, pc);
        catalog = Models(model, model.Replace("0123456789ab", bookId[..12]).Replace("Delphi", "Travel MacBook Air"));
        var first = await reader.Read("", default);
        Verify(first is { Online: true, Cpu: 11.5, Machine: { Name: "Travel MacBook Air", Kind: "MacBook   ·   macOS" } } &&
            first.Machines.Count == 3 && first.Machine!.Key == bookId, "without a choice, the first machine that answers");
        Verify(first.Models.Count == 1 && first.Models[0].Name == "Gemma 4", "only the shown machine's models, without its name");
        var offline = await reader.Read(fullId, default);
        Verify(offline is { Online: false, State: "offline", Message: "Delphi is unreachable or sharing is off." } &&
            offline.Machines.Count == 3 && offline.Machine!.Key == fullId, "a chosen machine stays chosen while it is offline");
        var studio = await reader.Read(pcId, default);
        Verify(studio is { Online: true, GpuName: "RTX 4060", Machine: { Name: "Studio PC", Kind: "Windows PC" } } &&
            studio.Models.Count == 0, "a paired PC");
        Verify((await reader.Read("dddddddddddddddddddddddddddddddd", default)).Machine!.Key == bookId, "a removed machine is replaced by one that answers");
        monitor = Machines(book, book.Replace(bookId, pcId));
        var twins = await reader.Read(pcId, default);
        Verify(twins.Machines.Count == 2 && twins.Machine!.Key == pcId, "two machines may have the same name");
        projection = JsonSerializer.Serialize(twins);
        Verify(!projection.Contains(pcId[..12]) && !projection.Contains(bookId[..12]), "machine keys stay out of anything serialized");
        Verify(MachineMonitor.MachineName(" Alex’s\u202e MacBook\n ") == "Alex’s MacBook" && MachineMonitor.MachineName("\u200b") == "Unnamed machine" &&
            MachineMonitor.MachineName(new string('x', 90)).Length == 61, "readable machine names");
        using var denied = new MachineMonitor(service, new Fake((_, _) =>
            Task.FromResult(new HttpResponseMessage(HttpStatusCode.Forbidden))));
        Verify((await denied.Read("", default)).State == "unavailable", "denied monitor access");
        using var canceled = new CancellationTokenSource();
        canceled.Cancel();
        await Reject<OperationCanceledException>(() => reader.Read("", canceled.Token), "Delphi honors cancellation");
    }
}
