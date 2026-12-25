using System.Net;
using System.Text;
using System.Text.Json;
using OracleWindows;

internal static class DirectFixTests
{
    const string Model = "local";
    const string Complete = """{"choices":[{"message":{"content":"Ready."},"finish_reason":"stop"}]}""";
    const string Limit = """{"choices":[{"message":{"reasoning_content":"do not display this"},"finish_reason":"length"}]}""";
    const string TooLong = """{"error":{"type":"exceed_context_size_error"}}""";
    static void Check(bool ok, string name)
    {
        if (!ok) throw new Exception("Direct reply check failed: " + name);
    }
    static HttpResponseMessage Text(string text, bool stream = false, HttpStatusCode code = HttpStatusCode.OK)
        => new(code) { Content = new StringContent(text, Encoding.UTF8, stream ? "text/event-stream" : "application/json") };
    static Gateway Fixture(Func<HttpRequestMessage, Task<HttpResponseMessage>> respond) => new(8080, false, new Fake((req, _) =>
    {
        if (req.Method == HttpMethod.Get && req.RequestUri!.AbsolutePath == "/v1/models")
            return Task.FromResult(Text("""{"data":[{"id":"local"}]}"""));
        Check(req.Method == HttpMethod.Post && req.RequestUri!.AbsolutePath == "/v1/chat/completions", "loopback requests");
        return respond(req);
    }));
    static async Task Refused(Func<Task> request)
    {
        try { await request(); }
        catch (Notice) { return; }
        throw new Exception("Expected direct reply refusal.");
    }
    static string Event(string piece) => "data: " +
        JsonSerializer.Serialize(new { choices = new[] { new { delta = new { content = piece } } } }) + "\n\n";
    internal static async Task Run()
    {
        List<Turn> prompt = [new("user", "Which shape?")];
        string progress = "";
        int thinking = 0;
        using (var api = Fixture(_ => Task.FromResult(Text(Limit))))
        {
            try { await api.Reply(Model, prompt, new(), [], s => progress += s, default, () => thinking++); }
            catch (Notice n) when (n.Message.Contains("Thinking", StringComparison.OrdinalIgnoreCase)) { }
            Check(thinking == 1 && api.ThinkingLimit && progress == "" && api.PartialReply == "", "thinking-only limit without hidden content");
        }
        var ordinary = "task-management guide " + new string('x', 178);
        using (var api = Fixture(_ => Task.FromResult(Text(Event(ordinary), true))))
        {
            await Refused(() => api.Reply(Model, prompt, new(), [], s => progress += s, default));
            Check(api.PartialReply == ordinary, "recover 200 characters when the stream cuts off between events");
        }
        string madeUp = "sk-" + new string('a', 22) + "2";
        using (var api = Fixture(_ => Task.FromResult(Text(Event("Before " + madeUp[..8]) + Event(madeUp[8..] + " after.") + "data: [DONE]\n\n", true))))
        {
            progress = "";
            var visible = await api.Reply(Model, prompt, new(), [], s => progress += s, default);
            Check(progress == visible && visible.StartsWith("Before ") && visible.EndsWith(" after.") &&
                !visible.Contains(madeUp[..8]) && !visible.Contains(madeUp[8..]), "split key redaction preserves surrounding text");
        }
        var history = Enumerable.Range(0, 41).Select(i =>
            new Turn(i % 2 == 0 ? "user" : "assistant", $"Turn {i} " + new string('z', 2200))).ToList();
        int count = 0, previous = 0;
        using (var api = Fixture(async req =>
        {
            using var sent = JsonDocument.Parse(await req.Content!.ReadAsByteArrayAsync());
            var rows = sent.RootElement.GetProperty("messages");
            int n = rows.GetArrayLength();
            Check(n > 1 && n < 24 && rows[0].GetProperty("content").GetString() == Gateway.NoTools && rows[1].GetProperty("role").GetString() == "user" &&
                rows[n - 1].GetProperty("content").GetString() == history[^1].Text, "recent turns fit and preserve current prompt");
            if (++count == 1) { previous = n; return Text(TooLong, code: HttpStatusCode.BadRequest); }
            Check(n < previous, "server context refusal trims one more time");
            return Text(Complete);
        }))
        {
            var result = await api.Reply(Model, history, new(), [], _ => { }, default);
            Check(result == "Ready." && api.Omitted > 17 && count == 2 && history.Count == 41, "one safe context correction, full original history retained");
        }
        foreach (var (response, expected) in new[] { (TooLong, 2), ("{}", 1) })
        {
            count = 0;
            using var api = Fixture(_ => { count++; return Task.FromResult(Text(response, code: HttpStatusCode.BadRequest)); });
            await Refused(() => api.Reply(Model, history, new(), [], _ => { }, default));
            Check(count == expected, "bounded context retries and no other replay");
        }
        count = 0;
        using (var api = Fixture(_ =>
        {
            count++;
            return Task.FromResult(Text(Event(ordinary) + "data: " + TooLong + "\n\n", true));
        }))
        {
            await Refused(() => api.Reply(Model, history, new(), [], _ => { }, default));
            Check(count == 1 && api.PartialReply == ordinary, "never replay generation after text");
        }
        Check(new Options().Limit == 4096, "longer default");
        foreach (int size in new[] { 0, 8192, 16384, 32768, 65536 })
        {
            var cli = LocalServer.Command("llama-server.exe", "model.gguf", 8080, contextSize: size, supportsFit: true).ArgumentList;
            Check(size == 0 ? cli.Contains("--fit-ctx") && !cli.Contains("--ctx-size") :
                cli.Contains("--ctx-size") && cli.Contains(size.ToString()), "automatic and fixed contexts");
        }
        var fallback = LocalServer.Command("llama-server.exe", "model.gguf", 8080, contextSize: 0).ArgumentList;
        Check(fallback.Contains("8192") && !fallback.Contains("--fit-ctx"), "older engine fallback");
        Console.WriteLine("Direct reasoning, partial text, privacy, context trimming and bounded retry passed.");
    }
}
