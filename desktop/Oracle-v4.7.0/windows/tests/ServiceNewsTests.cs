using System.Net;
using System.Text;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    static async Task ServiceNewsTests()
    {
        static ServiceNews Read(string status) { using var doc = JsonDocument.Parse(status); return ServiceNews.Read(doc.RootElement); }
        const string full = """
            {"chats":{"version":7},"threads":{"version":2},"sync":{"state":"linked","home":"a1"},"reminders":{"version":3,"unseen":1},
             "model":{"id":"m","name":"Qwen","state":"loaded","contextSize":8192,"contextSetting":0,"message":"private words"},
             "approvals":{"mode":"auto","bypass":false,"alwaysAsk":"Broker"},"server":{"state":"running"}}
            """;
        var all = Read(full);
        Verify(all == Read(full) && !all.ToString().Contains("private"), "the same status is no news");
        foreach (var (was, next) in new[] { ("\"version\":7", "\"version\":8"), ("\"version\":2", "\"version\":9"), ("\"linked\"", "\"offline\""),
            ("\"unseen\":1", "\"unseen\":0"), ("\"loaded\"", "\"unloaded\""), ("\"auto\"", "\"ask\""), ("Broker", "Bank") })
            Verify(Read(full.Replace(was, next)) != all, "news: " + next);
        Verify(Read(full.Replace("running", "stopped")) == all, "what no part of the app shows is no news");
        Verify(all.Due && !Read(full.Replace("\"unseen\":1", "\"unseen\":0")).Due && !Read("{}").Due && !Read("""{"reminders":{"version":3}}""").Due, "a reminder is due");
        var odd = Read("""{"chats":[],"model":{"id":["odd"],"state":null},"approvals":7}""");
        Verify(!odd.ToString().Contains("odd") && odd with { Model = "" } == Read("{}"), "an unreadable status");

        async Task<List<ServiceNews>> Hear(HttpResponseMessage answer, Action<HttpRequestMessage>? asked = null)
        {
            var heard = new List<ServiceNews>();
            using var api = new OracleChats(new OracleService(19874), new Fake((request, _) => { asked?.Invoke(request); return Task.FromResult(answer); }));
            using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(5));
            await api.Listen(heard.Add, stop.Token);
            Verify(!stop.IsCancellationRequested, "the stream ended by itself");
            return heard;
        }
        static HttpResponseMessage Events(string text, string media = "text/event-stream") => new(HttpStatusCode.OK) { Content = new StringContent(text, Encoding.UTF8, media) };
        string line = full.ReplaceLineEndings(""), changed = line.Replace("\"version\":7", "\"version\":8");
        string stream = $": ping\n\nevent: status\ndata: {line}\n\nevent: status\ndata: {line}\n\nevent: other\ndata: nonsense\n\nevent: status\ndata: {changed}\n\n";
        var told = await Hear(Events(stream), request => Verify(request.Method == HttpMethod.Get && request.RequestUri!.PathAndQuery == "/api/events" &&
            request.Content == null, "only listens"));
        Verify(told.Count == 2 && told[0] == all && told[1] != all, "told once per change");
        Verify((await Hear(Events(stream, "application/json"))).Count == 0, "an older service without the stream");
        Verify((await Hear(new HttpResponseMessage(HttpStatusCode.NotFound))).Count == 0, "no stream");
        Verify((await Hear(Events($"event: status\ndata: {line}\n\nevent: status\ndata: broken\n\nevent: status\ndata: {changed}\n\n"))).Count == 1, "an unreadable event ends it");

        // It stays open without news, and closing the window ends it.
        var held = new HeldEvents($"event: status\ndata: {line}\n\n");
        var open = new HttpResponseMessage(HttpStatusCode.OK) { Content = new StreamContent(held) };
        open.Content.Headers.ContentType = new("text/event-stream");
        using var chats = new OracleChats(new OracleService(19874), new Fake((_, _) => Task.FromResult(open)));
        using var leave = new CancellationTokenSource();
        var first = new TaskCompletionSource();
        var listening = chats.Listen(_ => first.TrySetResult(), leave.Token);
        await first.Task.WaitAsync(TimeSpan.FromSeconds(5));
        Verify(!listening.IsCompleted, "listens on");
        leave.Cancel();
        try { await listening.WaitAsync(TimeSpan.FromSeconds(5)); } catch (OperationCanceledException) { }
        Verify(listening.IsCompleted && held.Released, "stops at once and lets go of the connection");
        Console.WriteLine("News from other devices passed.");
    }
}
