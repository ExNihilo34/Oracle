using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json.Nodes;
using OracleWindows;

internal sealed class Fake(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> respond) : HttpMessageHandler
{
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token) => respond(request, token);
}

static partial class Tests
{
    static int checks;
    static void Verify(bool value, string what)
    {
        if (!value) throw new Exception("Failed " + what);
        checks++;
    }
    static async Task Reject<T>(Func<Task> action, string check) where T : Exception
    {
        try { await action(); } catch (T) { checks++; return; }
        throw new Exception("Expected refusal " + check);
    }
    static HttpResponseMessage Reply(string value, string media = "application/json") => new(HttpStatusCode.OK)
    {
        Content = new StringContent(value, Encoding.UTF8, media)
    };
    static async Task Storage()
    {
        string root = Directory.CreateTempSubdirectory("windows-oracle-fixture-").FullName;
        try
        {
            var storage = new Workspace(root);
            Verify(storage.History().Count == 0, "empty storage");
            var prefs = storage.Settings();
            Verify(!prefs.Java && prefs.Port == 8080 && prefs.Model == "" && !prefs.AllowHelpers, "private defaults");
            Verify(prefs.SearchDefault, "search review starts enabled");
            File.WriteAllText(Path.Combine(root, "options.json"), "{\"AllowHelpers\":false,\"AllowHelpers\":true}");
            Verify(!new Workspace(root).Settings().AllowHelpers, "ambiguous settings fail closed");
            Verify(Privacy.Secret("\"passcode\":") && Privacy.Secret("refresh_token =") &&
                Privacy.Secret("'client_secret':") && !Privacy.Secret("A token of appreciation."),
                "credential labels including quoted names");
            File.WriteAllText(Path.Combine(root, "options.json"), "{\"Java\":true,\"Model\":\"one\"}");
            Verify(storage.Settings() is { Java: true, Model: "one", AllowHelpers: false }, "legacy profile requires helper opt-in");
            storage.Save(prefs with { Java = true, TextSize = 20, Model = "one", SearchDefault = false, AllowHelpers = true });
            Verify(!new Workspace(root).Settings().SearchDefault, "search opt out persists");
            Verify(new Workspace(root).Settings() is { Java: true, TextSize: 20, AllowHelpers: true }, "preferences");
            var chat = new Conversation { Title = "Night sky", Draft = "ephemeral", Search = false };
            chat.Turns.Add(new("user", "What is a nebula?"));
            chat.Turns.Add(new("assistant", "Gas and dust.", "one", true, [new Citation("Example", "https://example.org/", "Test")]));
            storage.Save(chat);
            var reopened = new Workspace(root).History().Single();
            Verify(reopened.Search == false, "per-chat search override");
            Verify(reopened.Id == chat.Id && reopened.Turns[1].Partial && reopened.Turns[1].Sources![0].Title == "Example", "round trip");
            Verify(reopened.Draft == "" && !File.ReadAllText(Directory.GetFiles(root).Single(f => !f.EndsWith("options.json"))).Contains("ephemeral"), "draft remains in memory");
            chat.Title = "Another title"; storage.Save(chat);
            Verify(storage.History().Single().Title == "Another title", "atomic replacement");
            var previous = chat.Updated;
            var large = new Turn("assistant", new string('x', 1_000_000));
            chat.Turns.AddRange(Enumerable.Repeat(large, 17));
            await Reject<Notice>(() => { storage.Save(chat); return Task.CompletedTask; }, "oversized conversation");
            Verify(storage.History().Single().Turns.Count == 2 && chat.Updated == previous &&
                !Directory.EnumerateFiles(root, "*.tmp").Any(), "failed write preserves last save and timestamp");
            chat.Turns.RemoveRange(2, 17);
            var source = chat.Turns[1].Sources![0];
            foreach (var invalid in new[]{
                chat.Turns[1] with {Model="authorization:"},
                chat.Turns[1] with {Text="password:"},
                chat.Turns[1] with {Sources=[source with {Title="authorization:"}]},
                chat.Turns[1] with {Sources=[source with {Excerpt="password:"}]},
                chat.Turns[1] with {Sources=[source with {Address="https://example.org/secret%3A"}]},
                chat.Turns[1] with {Sources=[source with {Address="https://example.org/?private=1"}]}
            })
            {
                var invalidChat = new Conversation { Turns = [invalid] };
                await Reject<Notice>(() => { storage.Save(invalidChat); return Task.CompletedTask; }, "unsafe chat metadata");
            }
            string broken = Path.Combine(root, Guid.NewGuid().ToString("N") + ".json");
            File.WriteAllText(broken, "{");
            var unsafeChat = new Conversation { Title = "Unsafe metadata", Turns = [new Turn("assistant", "Example", "invalid\nlabel")] };
            var badMetadata = Path.Combine(root, unsafeChat.Id.ToString("N") + ".json");
            File.WriteAllText(badMetadata, System.Text.Json.JsonSerializer.Serialize(unsafeChat));
            var fresh = new Workspace(root);
            Verify(fresh.History().Count == 1 && fresh.Unreadable == 2 && File.ReadAllText(broken) == "{" &&
                File.Exists(badMetadata), "malformed records skipped and kept untouched");
            storage.Delete(chat);
            Verify(storage.History().Count == 0 && File.Exists(broken), "delete exact local record");
        }
        finally
        {
            foreach (string file in Directory.EnumerateFiles(root)) File.Delete(file);
            Directory.Delete(root);
        }
    }
    static async Task Loopback()
    {
        using var listener = new TcpListener(IPAddress.Loopback, 0); listener.Start();
        int port = ((IPEndPoint)listener.LocalEndpoint).Port;
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        using var api = new Gateway(port);
        async Task Serve()
        {
            using var peer = await listener.AcceptTcpClientAsync(timeout.Token);
            using var io = peer.GetStream();
            using var reader = new StreamReader(io);
            string first = (await reader.ReadLineAsync(timeout.Token))!;
            Verify(first.StartsWith("GET /v1/models "), "local route");
            while (!string.IsNullOrEmpty(await reader.ReadLineAsync(timeout.Token))) { }
            await io.WriteAsync(Encoding.UTF8.GetBytes("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: application/json\r\n\r\n{\"data\":[{\"id\":\"alpha\"},{\"id\":\"alpha\"}]}"), timeout.Token);
        }
        var service = Serve();
        Verify((await api.Models(timeout.Token)).Single().Id == "alpha", "actual loopback transport");
        await service;
    }
    static async Task Main(string[] args)
    {
        if (args is ["--update-fixture", var folder, var zip]) { await WindowsUpdateTests.Rehearse(folder, zip); return; }
        if (args is ["--service-roundtrip", var mode]) { await ServiceRoundTrip(mode); return; }
        if (args is ["--together", var servicePort]) { await Together(int.Parse(servicePort)); return; }
        if (args is ["--live-library"]) { await LiveLibrary(); return; }
        if (args is ["--live-public-lookup"])
        {
            using var lookup = new ParallelLookup(new OracleService(OracleService.DefaultPort));
            using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(20));
            var results = await lookup.Run("blue whale habitat", false, limit.Token);
            Verify(results.Length is >= 1 and <= 4 && results.All(Privacy.ValidCitation), "live public search");
            Console.WriteLine($"Passed live public lookup with {results.Length} validated results. No screen run started.");
            return;
        }
        if (args.Length != 0) throw new ArgumentException("Unknown test selection");
        await EngineTests.Run();
        await VoiceTests();
        SpeedProfileTests.Run();
        SpeedPolicyChecks();
        await SpeedProbeTests.Run();
        await TextImportTests.Run();
        await HistoryTests.Run();
        if (Environment.GetCommandLineArgs().Skip(1).SequenceEqual(new[] { "--service-metadata" }))
        {
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(8));
            var version = await new OracleService(8484).Probe(deadline.Token);
            if (version == null) throw new Exception("Expected an installed Oracle 3.x service.");
            using var gateway = new Gateway(8484);
            var available = await gateway.Models(deadline.Token);
            Console.WriteLine($"Oracle {version} · {available.Count} eligible models from loopback. No chat request sent.");
            if (available.Count == 0) throw new Exception("No eligible model in the service catalog.");
            return;
        }
        if (Environment.GetCommandLineArgs().Skip(1).SequenceEqual(new[] { "--search-check" }))
        {
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(16));
            using var gateway = new Gateway(8484);
            var citations = await gateway.Search("WPF user interface virtualization", deadline.Token);
            Console.WriteLine($"Public search returned {citations.Length} validated sources.");
            if (citations.Length == 0) throw new Exception("No public results from this provider.");
            return;
        }
        var cache = Directory.CreateTempSubdirectory("oracle-discovery-");
        try
        {
            var bin = cache.CreateSubdirectory("b13560-cuda");
            var old = cache.CreateSubdirectory("b9000-cuda");
            File.WriteAllBytes(Path.Combine(bin.FullName, "llama-server.exe"), []);
            File.WriteAllBytes(Path.Combine(old.FullName, "llama-server.exe"), []);
            var files = cache.CreateSubdirectory(@"models--example--test\snapshots\fixture");
            foreach (var name in new[] { "alpha.gguf", "beta.gguf", "mmproj-1.gguf", "reranker.gguf", "embedding.gguf", "zero.gguf" })
                File.WriteAllBytes(Path.Combine(files.FullName, name), new byte[name == "zero.gguf" ? 0 : name == "beta.gguf" ? 15 : 2]);
            ModelLibrary Discover() => ModelLibrary.Discover(cache.FullName, [cache.FullName, cache.FullName]);
            var found = Discover();
            Verify(found.Engine == Path.Combine(bin.FullName, "llama-server.exe"), "highest numeric engine build");
            Verify(found.Files.Count == 2 && Path.GetFileName(found.Files[0].Path) == "alpha.gguf", "unique usable models ordered by size");
            Verify(found.Files.All(x => Path.GetFileName(x.Projector) == "mmproj-1.gguf"), "projector matched in same snapshot");
            File.WriteAllBytes(Path.Combine(files.FullName, "mmproj-2.gguf"), [0]);
            Verify(Discover().Files.All(x => x.Projector == null), "ambiguous projectors never chosen");
        }
        finally
        {
            foreach (var file in cache.GetFiles("*", SearchOption.AllDirectories)) file.Delete();
            foreach (var dir in cache.GetDirectories("*", SearchOption.AllDirectories).OrderByDescending(d => d.FullName.Length)) dir.Delete();
            cache.Delete();
        }
        Verify(LaunchOptions.TryParse([], out var start) && !start.Workspace && start.Port == 8484, "native launch");
        Verify(LaunchOptions.TryParse(["--port", "9543", "--direct"], out var custom) && !custom.Workspace && custom.Port == 9543, "custom chat port");
        Verify(LaunchOptions.TryParse(["--workspace"], out var original) && original.Workspace, "explicit workspace");
        foreach (var invalid in new[] { new[] { "--port" }, new[] { "--port", "1" }, new[] { "--direct", "--workspace" }, new[] { "--invalid" } })
            Verify(!LaunchOptions.TryParse(invalid, out _), "invalid launch flags");
        var visionArgs = LocalServer.Command("llama-server.exe", "sample.gguf", 1234, "vision.gguf").ArgumentList;
        Verify(visionArgs.Contains("--mmproj") && visionArgs.Contains("vision.gguf") && !visionArgs.Contains("--no-mmproj"), "vision projector");
        using (var empty = new LocalServer()) Verify(!empty.OwnsEndpoint(), "no listener before launch");
        using (var testListener = new TcpListener(IPAddress.Loopback, 0))
        {
            testListener.Start();
            var probe = new OracleService(((IPEndPoint)testListener.LocalEndpoint).Port);
            Verify(probe.Listening() == true && !probe.CanStart(), "busy port");
            testListener.Stop();
            Verify(probe.Listening() == false, "released port");
        }
        Verify(OracleService.External("https://example.org/doc") && !OracleService.External("file:///x") &&
            !OracleService.External("https://user@example.org/"), "links opened only after native confirmation");
        Verify(OracleService.Identify("{\"app\":\"oracle\",\"version\":\"3.5.0\"}"u8.ToArray()) == "3.5.0", "reference version");
        Verify(OracleService.Identify("{\"app\":\"oracle\",\"version\":\"2.157.0\"}"u8.ToArray()) == null, "standalone Java stays separate");
        Verify(OracleService.Identify("invalid"u8.ToArray()) == null, "non-Oracle response");
        Verify(OracleService.Identify(new byte[4097]) == null, "bounded discovery");
        await Storage();
        await WindowsUpdateTests.Run();
        ModelFixTests.Run();
        await PhotoStorageChecks();
        await DraftRecoveryTests.Run();
        await PrivacyFixes();
        await DirectFixTests.Run();
        await FollowFixChecks();
        await Loopback();
        await GatewayChecks();
        await CoordinatorChecks();
        await ParallelLookupChecks();
        JavaHistoryChecks();
        ThinkingLineTests();
        LetterFlowTests();
        await MachineMonitorTests();
        await MachineLinksTests();
        await ServiceToolsChecks();
        ReplyActivityChecks();
        await OracleChatsChecks();
        await ServiceStreamChecks();
        await ServiceNewsTests();
        await WaitingMessagesTests();
        await SharedFoldersTests();
        await CouncilTests();
        await ProjectFilesTests();
        await KnowledgeTests();
        await DevicesTests();
        await ModelStoreTests();
        await ArtifactTests();
        var turns = new List<Turn> { new("user", "How tall is the peak?") };
        var plain = new Options();
        int probes = 0;
        using var discovery = new Fake((req, _) =>
        {
            Verify(req.Method == HttpMethod.Get && req.RequestUri!.AbsoluteUri == "http://127.0.0.1:18484/api/ping", "fixed Java discovery");
            probes++; return Task.FromResult(Reply("{\"app\":\"oracle\",\"version\":\"2.157.0\"}"));
        });
        Verify(!(await Gateway.FirstRun(plain, true, discovery)).Java && probes == 0, "respect explicit local connection");
        Verify((await Gateway.FirstRun(plain, false, discovery)).Java && probes == 1, "new install uses verified Java");
        Verify(!(await Gateway.FirstRun(plain, false, new Fake((_, _) => Task.FromResult(Reply("{}"))))).Java, "unrecognized service ignored");
        foreach (var version in new[] { "", "3.6.0", "2", "invalid" })
        {
            using var wrong = new Gateway(8080, true, new Fake((req, _) =>
            {
                Verify(req.Method == HttpMethod.Get && req.RequestUri!.AbsolutePath == "/api/ping", "no chat sent on wrong service identity");
                return Task.FromResult(Reply("{\"app\":\"oracle\",\"version\":\"" + version + "\"}"));
            }));
            await Reject<Notice>(() => wrong.Reply("one", turns, plain, [], _ => { }, default), "unexpected Java version");
        }
        var fallback = await Gateway.FirstRun(plain, false, new Fake((_, _) => Task.FromResult(Reply("{}"))), () => Task.FromResult(true));
        Verify(!fallback.Java && fallback.Port == 8484, "fall back to a verified original workspace");
        Verify(Gateway.Exclusions(new JsonArray("hidden", "back"), new() { ["back"] = true, ["off"] = false })
            .SequenceEqual(new[] { "hidden", "off" }), "preserve absent machine exclusions");
        var events = new List<string>();
        var ct = CancellationToken.None;
        using var api = ModelGateway(async (req, token) =>
        {
            Verify(req.RequestUri!.Host == "127.0.0.1" && req.RequestUri.Port == 8080 && req.Method == HttpMethod.Post, "loopback only");
            Verify(req.Headers.Authorization == null, "no authorization header");
            var sent = JsonNode.Parse(await req.Content!.ReadAsStringAsync(token))!;
            Verify(sent["stream"]!.GetValue<bool>() && sent["model"]!.ToString() == "small", "streaming model");
            Verify(sent["oracle_helpers"] == null, "never send helper flags directly");
            Verify(sent["messages"]![0]!["role"]!.ToString() == "system" && sent["messages"]![0]!["content"]!.ToString() == Gateway.NoTools &&
                sent["messages"]![1]!["content"]!.ToString() == turns[0].Text, "user text, and that nothing can be run here");
            return Reply(": keep-alive\r\n\r\ndata: {\"choices\":[{\"delta\":{\"reasoning_content\":\"internal\"}}]}\n\n" +
                "data: {\"choices\":[{\"delta\":{\"content\":\"First \"}}]}\r\n\r\n" +
                "data: {\"choices\":[{\"delta\":{\"content\":\"Ω\"}}]}\n\ndata: [DONE]\n\n", "text/event-stream");
        });
        var reply = await api.Reply("small", turns, plain with { AllowHelpers = true }, [], events.Add, ct);
        Verify(reply == "First Ω" && string.Concat(events) == reply, "Unicode SSE and private reasoning");
        string jpeg = Privacy.ImagePrefix + "/9j/AAAB/9k=";
        var photoTurn = new Turn("user", "Show me the horizon", Image: jpeg);
        int sentCount = 0;
        using var vision = ModelGateway(async (req, token) =>
        {
            var sent = JsonNode.Parse(await req.Content!.ReadAsStringAsync(token))!;
            var content = sent["messages"]![1]!["content"]!;
            if (++sentCount == 1)
            {
                Verify(content[0]!["type"]!.ToString() == "text" && content[0]!["text"]!.ToString() == photoTurn.Text, "vision prompt");
                Verify(content[1]!["type"]!.ToString() == "image_url" && content[1]!["image_url"]!["url"]!.ToString() == jpeg, "vision image bytes");
            }
            else Verify(content.ToString() == photoTurn.Text && !sent.ToString().Contains(jpeg), "follow-up only sends text");
            return Reply("{\"choices\":[{\"message\":{\"content\":\"Here\"}}]}");
        });
        await vision.Reply("vision", [photoTurn], plain, [], _ => { }, ct);
        await vision.Reply("vision", [photoTurn, new Turn("assistant", "Here"), new Turn("user", "And now?")], plain, [], _ => { }, ct);
        foreach (string invalid in new[] { "https://example.org/test.jpg", "file:///example.jpg", Privacy.ImagePrefix + "/9j/!!BAD===" })
        {
            await Reject<Notice>(() => vision.Reply("vision", [photoTurn with { Image = invalid }], plain, [], _ => { }, ct), "invalid data URL");
        }
        Verify(sentCount == 2, "reject untrusted image input before sending");
        using var interrupted = ModelGateway((_, _) => Task.FromResult(Reply(
            "data: {\"choices\":[{\"delta\":{\"content\":\"unfinished\"}}]}\n\n", "text/event-stream")));
        await Reject<Notice>(() => interrupted.Reply("small", turns, plain, [], _ => { }, ct), "incomplete reply");
        using var cancelled = ModelGateway(async (_, token) => { await Task.Delay(3000, token); return Reply("{}"); });
        using (var stop = new CancellationTokenSource(25))
            await Reject<OperationCanceledException>(() => cancelled.Reply("small", turns, plain, [], _ => { }, stop.Token), "stop");
        using var ordinary = ModelGateway((_, _) => Task.FromResult(Reply("{\"choices\":[{\"message\":{\"content\":\"Plain\"}}]}")));
        Verify(await ordinary.Reply("small", turns, plain, [], _ => { }, ct) == "Plain", "non-streaming server");
        int external = 0;
        using var search = new Gateway(8080, false, new Fake((req, _) =>
        {
            external++;
            Verify(req.RequestUri!.GetLeftPart(UriPartial.Path) == "https://www.bing.com/search" &&
                req.RequestUri.Query.EndsWith("mountain%20heights") && req.Content == null, "approved search terms only");
            return Task.FromResult(Reply("<rss><channel><item><title>Mountain range</title><description>Public excerpt</description><link>https://example.org/peak?x=1</link></item>" +
                "<item><link>file:///example</link><description>unsafe</description></item></channel></rss>", "application/rss+xml"));
        }));
        foreach (string query in new[] { "127.0.0.1:80", "user@example.org", "https://example.org/private", @"C:\test", "555-555-1234" })
            await Reject<Notice>(() => search.Search(query, ct), "private query");
        var sources = await search.Search("mountain heights", ct);
        Verify(external == 1 && sources.Single().Address == "https://example.org/peak", "bounded public references");
        int writes = 0, submissions = 0;
        bool helperOnline = true;
        using var java = new Gateway(8080, true, new Fake(async (req, token) =>
        {
            Verify(req.RequestUri!.IsLoopback && req.RequestUri.Port == 18484, "fixed Java bridge");
            switch (req.RequestUri.AbsolutePath)
            {
                case "/api/ping": return Reply("{\"app\":\"oracle\",\"version\":\"2.157.0\"}");
                case "/v1/chat/completions":
                    submissions++;
                    var chat = JsonNode.Parse(await req.Content!.ReadAsStringAsync(token))!;
                    if (submissions == 1) Verify(chat["oracle_helpers"] == null && chat["model"]!.ToString() == "home", "local-only Java request");
                    else Verify(chat["oracle_helpers"]!.GetValue<bool>() && chat["model"]!.ToString() == "remote-a", "opt-in Java helper routing");
                    return Reply("{\"choices\":[{\"message\":{\"content\":\"Routed\"}}]}");
                case "/api/models":
                    return Reply(helperOnline ?
                    """{"models":[{"id":"remote-a","name":"Helper model","source":"machine","machine":{"name":"Study"}},{"id":"home"},{"id":"skip","name":"authorization:"}]}""" :
                    """{"models":[{"id":"home"}]}""");
                case "/api/machines/refresh": Verify(req.Method == HttpMethod.Post && await req.Content!.ReadAsStringAsync(token) == "{}", "explicit helper refresh"); break;
                case "/api/machines":
                    if (req.Method == HttpMethod.Put)
                    {
                        writes++;
                        var body = JsonNode.Parse(await req.Content!.ReadAsStringAsync(token))!;
                        Verify(body["disabled"]![0]!.ToString() == "helper-two" && body["version"]!.GetValue<int>() == 4, "machine version and exact helper");
                    }
                    break;
                default: throw new Exception("Unexpected Java route");
            }
            return Reply("{\"version\":4,\"helpers\":[]}");
        }));
        var catalog = await java.Models(ct);
        Verify(catalog.Count == 2 && catalog[0] is { Remote: true, Label: "Remote · Study · Helper model" }, "visible remote destination and clean catalog");
        Verify(Model.Resolve(catalog, "") == catalog[1], "one local model selected ahead of remote");
        Verify(Model.Resolve(catalog, "remote-a") == catalog[0], "exact preference");
        Verify(Model.Resolve(catalog, "missing") == null, "missing preference cannot select another model");
        Verify(Model.Resolve([catalog[0]], "") == null, "remote-only needs explicit choice");
        Verify(Model.Resolve([catalog[1], new Model("other", "Other")], "") == null, "ambiguous choices require selection");
        Verify((await java.OracleHome(ct)).AbsoluteUri == "http://127.0.0.1:18484/", "verified local Oracle home");
        await Reject<Notice>(() => api.OracleHome(ct), "non-Java connection cannot open as Oracle");
        var local = plain with { Java = true };
        var allowed = local with { AllowHelpers = true };
        await Reject<Notice>(() => java.Reply("remote-a", turns, local, [], _ => { }, ct), "remote opt-in required");
        await Reject<Notice>(() => java.Reply("stale", turns, allowed, [], _ => { }, ct), "stale model must not fall back");
        await Reject<Notice>(() => java.Reply("home", turns, local, [new Citation("private", "https://example.org/", "password:")], _ => { }, ct), "private citation blocked");
        Verify(submissions == 0, "nothing sent for invalid or unapproved requests");
        Verify(await java.Reply("home", turns, allowed, [], _ => { }, ct) == "Routed", "local Java model never auto-routes when helpers are available");
        Verify(await java.Reply("remote-a", turns, allowed, [], _ => { }, ct) == "Routed", "permitted Java reply");
        helperOnline = false;
        await Reject<Notice>(() => java.Reply("remote-a", turns, allowed, [], _ => { }, ct), "helper went offline");
        Verify(submissions == 2, "no silent substitute after helper disconnects");
        await java.Machines(false, null, ct); await java.Machines(true, null, ct);
        await java.Machines(false, new { enabled = true, mode = "same", pool = "auto", disabled = new[] { "helper-two" }, version = 4 }, ct);
        Verify(writes == 1, "one explicit write");
        var launch = LocalServer.Command("llama-server.exe", "model with spaces.gguf", 3456);
        Verify(!launch.UseShellExecute && launch.CreateNoWindow && launch.ArgumentList.Contains("--offline") &&
            launch.ArgumentList.Contains("127.0.0.1") && launch.ArgumentList.Contains("model with spaces.gguf"), "shell-free launcher");
        Console.WriteLine($"Passed {checks} synthetic checks. Only a private temporary folder and a loopback fixture were used.");
    }
}
