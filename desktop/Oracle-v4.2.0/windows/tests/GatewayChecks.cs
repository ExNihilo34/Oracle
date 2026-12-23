using System.Net;
using System.Net.Http.Headers;
using System.Text;
using OracleWindows;

static partial class Tests
{
    const string TestModels = """{"data":[{"id":"small","vision":false},{"id":"vision","vision":true}]}""";
    static Gateway ModelGateway(Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> responder,
        string models = TestModels) => new(8080, false, new Fake((req, token) =>
        {
            Verify(req.RequestUri!.Host == "127.0.0.1" && req.RequestUri.Port == 8080, "model endpoint stays local");
            if (req.Method == HttpMethod.Get)
            {
                Verify(req.RequestUri.AbsolutePath == "/v1/models" && req.Content == null, "check catalog before sending a chat");
                return Task.FromResult(Reply(models));
            }
            Verify(req.RequestUri.AbsolutePath == "/v1/chat/completions" && req.Method == HttpMethod.Post, "completion endpoint");
            return responder(req, token);
        }));
    sealed class Segments(string text, int size) : MemoryStream(Encoding.UTF8.GetBytes(text))
    {
        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default) =>
            base.ReadAsync(buffer[..Math.Min(size, buffer.Length)], cancellationToken);
    }
    sealed class WaitingStream : MemoryStream
    {
        public readonly TaskCompletionSource Reading = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
        {
            Reading.TrySetResult();
            await Task.Delay(Timeout.Infinite, cancellationToken);
            return 0;
        }
    }
    static HttpResponseMessage StreamResponse(Stream stream)
    {
        var response = new HttpResponseMessage(HttpStatusCode.OK) { Content = new StreamContent(stream) };
        response.Content.Headers.ContentType = new MediaTypeHeaderValue("text/event-stream");
        return response;
    }
    static async Task GatewayChecks()
    {
        var turns = new List<Turn> { new("user", "Example") };
        List<string> parts = [];
        Task<string> Ask(Gateway api, CancellationToken token = default) => api.Reply("small", turns, new(), [], parts.Add, token);
        const string delta = "data: {\"model\":\"small\",\"choices\":[{\"index\":0,\"delta\":{\"content\":\"Hello\"}}]}";
        const string streamed = "\uFEFF: hello\r\nid: 1\r\nevent: message\r\ndata: {\"choices\":\r\ndata: [{\"delta\":{\"content\":\"🌿 first\"}}]}\r\n\r\n" +
            "data:{\"choices\":[{\"delta\":{\"content\":\" Ω\"}}]}\r\rdata: {\"choices\":[]}\n\ndata: [DONE]\r\n\r\n";
        foreach (int chunk in new[] { 1, 2, 3, 7, 128, 8192 })
        {
            parts.Clear();
            var parser = new StreamingReply(new("small", "small"), parts.Add);
            using var stream = new Segments(streamed, chunk);
            var result = await parser.ReadAsync(stream, default, TimeSpan.FromSeconds(3));
            Verify(result == "🌿 first Ω" && string.Concat(parts) == result, "fragmented UTF-8, mixed EOL, BOM and multiline SSE");
        }
        using (var limited = ModelGateway((_, _) => Task.FromResult(Reply(delta + "\n\n" +
            "data: {\"choices\":[{\"delta\":{},\"finish_reason\":\"length\"}]}\n\n", "text/event-stream"))))
        {
            Verify(await Ask(limited) == "Hello" && limited.LastReplyTruncated, "length limit is explicit");
        }
        using (var helper = new MemoryStream(Encoding.UTF8.GetBytes(delta + "\n\ndata: [DONE]\n\n")))
        {
            var parser = new StreamingReply(new("small@study", "Remote", true), _ => { });
            Verify(await parser.ReadAsync(helper, default, TimeSpan.FromSeconds(2)) == "Hello", "Java helper reports inner ID");
        }
        string longPiece = new('x', 110);
        var repeated = "data: {\"choices\":[{\"delta\":{\"content\":\"" + longPiece + "\"}}]}\n\n";
        using (var streamedLong = ModelGateway((_, _) => Task.FromResult(Reply(string.Concat(Enumerable.Repeat(repeated, 512)) +
            "data: [DONE]\n\n", "text/event-stream"))))
        {
            parts.Clear();
            var answer = await Ask(streamedLong);
            Verify(parts.Count > 1 && answer.Length == 110 * 512 && string.Concat(parts) == answer, "incremental delivery without duplication");
        }
        foreach (string invalid in new[]{
            delta+"\n\ndata: [DONE]\n", // EOF cannot dispatch an incomplete event.
            "event: error\ndata: internal details\n\n",
            "data: {\"error\":{\"message\":\"internal details\"}}\n\n",
            "data: {broken}\n\n",
            delta.Replace("small","other")+"\n\ndata: [DONE]\n\n",
            delta.Replace("\"index\":0","\"index\":1")+"\n\ndata: [DONE]\n\n",
            delta.Replace("Hello","autho")+"\n\n"+delta.Replace("Hello","rization:")+"\n\ndata: [DONE]\n\n",
            "data: "+new string('a',StreamingReply.MaxEventBytes)+"\n\n",
            string.Concat(Enumerable.Repeat("data: "+new string('x',1200)+"\n",900))+"\n"
        })
        {
            parts.Clear();
            using var bad = ModelGateway((_, _) => Task.FromResult(Reply(invalid, "text/event-stream")));
            await Reject<Notice>(() => Ask(bad), "malformed, interrupted, oversized or sensitive SSE");
            Verify(parts.Count == 0, "invalid short events never reach the screen");
        }
        foreach (string invalid in new[]{
            """{"model":"different","choices":[{"message":{"content":"No"}}]}""",
            """{"model":"different","model":"small","choices":[{"message":{"content":"No"}}]}""",
            """{"choices":[{"message":{"content":"No"},"finish_reason":"tool_calls"}]}""",
            """{"choices":[{"message":{"role":"system","content":"No"}}]}""",
            """{"choices":[{"message":{"content":"No"}},{"message":{"content":"Other"}}]}""",
            """{"choices":[{"message":{"content":"  "}}]}"""
        })
        {
            parts.Clear();
            using var bad = ModelGateway((_, _) => Task.FromResult(Reply(invalid)));
            await Reject<Notice>(() => Ask(bad), "unexpected JSON reply");
            Verify(parts.Count == 0, "unexpected reply hidden");
        }
        foreach (var status in new[] { HttpStatusCode.Redirect, HttpStatusCode.Conflict, HttpStatusCode.Locked, HttpStatusCode.TooManyRequests, HttpStatusCode.BadGateway })
        {
            int sends = 0;
            using var failure = ModelGateway((_, _) =>
            {
                sends++;
                return Task.FromResult(new HttpResponseMessage(status) { Content = new StringContent("untrusted text") });
            });
            await Reject<Notice>(() => Ask(failure), "HTTP errors handled safely");
            Verify(sends == 1, "never replay a failed generation");
        }
        foreach (var data in new[]{
            """{"data":[{"id":"other"}]}""",
            """{"data":[{"id":"small","source":"machine"}]}""",
            """{"data":[{"id":"small"},{"id":"small","source":"machine"}]}""",
            """{"data":[{"id":"small","status":"downloading"}]}""",
            """{"data":[{"id":"small","status":{"value":"incomplete"}}]}""",
            """{"data":[{"id":"small","usable":false}]}""",
            """{"data":[{"id":"small","where":{"name":"Studio"}}]}""",
            """{"data":[{"id":"small","pooled":true}]}""",
            """{"data":[{"id":"small","status":{"args":["llama-server","--rpc","example"]}}]}""",
            """{"data":[{"id":"small","status":{"args":["--rpc=example"]}}]}""",
            """{"data":[{"id":"small","status":{"preset":"[small]\r\n rpc = example\r\n"}}]}""",
            """{"data":[{"id":"small","name":"one"},{"id":"small","name":"two"}]}""",
            """{"data":"invalid"}"""
        })
        {
            using var unavailable = ModelGateway((_, _) => throw new Exception("Unexpected prompt transmission."), data);
            await Reject<Notice>(() => Ask(unavailable), "stale, remote, malformed or ambiguous model");
        }
        using (var router = ModelGateway((_, _) => throw new Exception("Unexpected router request."), """
            {"data":[
              {"id":"small@123456789abc"},
              {"id":"small@revision","architecture":{"input_modalities":["text"]},"status":{"value":"unloaded"}},
              {"id":"photo","architecture":{"input_modalities":["text","image"]},"status":"loaded"},
              {"id":"disabled","settings":{"vision":false},"vision":true},
              {"id":"unknown","architecture":{"input_modalities":[]}}
            ]}
            """))
        {
            var available = await router.Models(default);
            Verify(available.Count == 4 && available.All(m => m.Id != "small@123456789abc"), "Oracle router helper suffix");
            Verify(available.Single(m => m.Id == "small@revision").Vision == false, "local alias and plain text modality");
            Verify(available.Single(m => m.Id == "photo").Vision == true, "image modality");
            Verify(available.Single(m => m.Id == "disabled").Vision == false, "vision disabled in model preferences");
            Verify(available.Single(m => m.Id == "unknown").Vision == null, "unknown modalities preserved");
        }
        using (var blocked = ModelGateway((_, _) => throw new Exception("Unexpected picture transmission.")))
        {
            var picture = new Turn("user", "What is here?", Image: Privacy.ImagePrefix + "/9j/AAAB/9k=");
            await Reject<Notice>(() => blocked.Reply("small", [picture], new(), [], _ => { }, default), "known text-only model");
            await Reject<Notice>(() => blocked.Reply("vision", [picture], new(), [new("Title", "https://example.org/", "Text")], _ => { }, default),
                "image and web reference cannot be combined");
        }
        using (var stall = new WaitingStream())
        {
            var parser = new StreamingReply(new("small", "small"), _ => { });
            await Reject<Notice>(() => parser.ReadAsync(stall, default, TimeSpan.FromMilliseconds(50))
                .WaitAsync(TimeSpan.FromSeconds(3)), "idle body timeout");
        }
        foreach (bool close in new[] { false, true })
        {
            using var stall = new WaitingStream();
            using var api = ModelGateway((_, _) => Task.FromResult(StreamResponse(stall)));
            using var stop = new CancellationTokenSource();
            var receiving = Ask(api, stop.Token);
            await stall.Reading.Task.WaitAsync(TimeSpan.FromSeconds(3));
            if (close) api.Dispose(); else stop.Cancel();
            await Reject<OperationCanceledException>(() => receiving.WaitAsync(TimeSpan.FromSeconds(3)), "cancel during streaming body");
        }
        using var search = new Gateway(8080, false, new Fake((_, _) => throw new Exception("Private query sent.")));
        foreach (string text in new[] { "news.host.uk", "topic\u200Bhere", "person＠example.org", "[fe80::1]", "x%40example", "session id:" })
            await Reject<Notice>(() => search.Search(text, default), "unsafe search");
        Verify(Gateway.PublicQuery("How tall is Mount Fuji?") && Gateway.PublicQuery("東京 天気"), "public text and multilingual search");
        using var xml = new Gateway(8080, false, new Fake((_, _) => Task.FromResult(Reply(
            "<!DOCTYPE rss [<!ENTITY test 'example'>]><rss>&test;</rss>", "application/rss+xml"))));
        await Reject<Notice>(() => xml.Search("Example query", default), "forbid XML document type declarations");
    }
}
