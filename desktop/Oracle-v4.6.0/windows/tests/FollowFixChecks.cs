using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    sealed class ReplyFragments(params string[] fragments) : Stream
    {
        int index;
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            if (index == fragments.Length) return 0;
            var fragment = fragments[index++];
            if (fragment == "drop") throw new IOException("Simulated stream disconnect");
            if (fragment == "hold")
            {
                await Task.Delay(Timeout.Infinite, token);
                return 0;
            }
            if (fragment == "pause")
            {
                await Task.Delay(9050, token);
                fragment = fragments[index++];
            }
            return Encoding.UTF8.GetBytes(fragment, buffer.Span);
        }
        public override bool CanRead => true;
        public override bool CanSeek => false;
        public override bool CanWrite => false;
        public override long Length => throw new NotSupportedException();
        public override long Position { get => throw new NotSupportedException(); set => throw new NotSupportedException(); }
        public override void Flush() { }
        public override int Read(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }

    static async Task FollowFixChecks()
    {
        const string chat = "abcedf01", route = "/api/chats/" + chat, messageId = "a1";
        const string question = "Where is it?", final = "The library is by the sea.";
        var message = new { id = "u1", role = "user", content = question };
        object Assistant(string content, bool pending = true) => new { id = messageId, role = "assistant", content, pending };
        string Event(object body) => "data: " + JsonSerializer.Serialize(body) + "\n\n";
        string Start(string text) => Event(new { type = "snapshot", messageId, message = Assistant(text) });
        string More(string content) => Event(new { type = "delta", messageId, content });
        HttpResponseMessage Stream(params string[] pieces)
        {
            var content = new StreamContent(new ReplyFragments(pieces));
            content.Headers.ContentType = new MediaTypeHeaderValue("text/event-stream");
            return new HttpResponseMessage(HttpStatusCode.OK) { Content = content };
        }
        HttpResponseMessage Json(object body) => Reply(JsonSerializer.Serialize(body));
        int sends = 0, streams = 0, reads = 0, patches = 0, stops = 0;
        bool armed = false, interrupted = false;
        var held = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var list = new List<string>();
        HttpResponseMessage State(bool empty = false) => Json(new
        {
            id = chat, tools = new { web = armed }, generating = !empty && reads < 4,
            messages = empty ? Array.Empty<object>() : new[] { message, Assistant(reads switch
            {
                1 => "The", 2 => "The library", 3 => "The library is", _ => final
            }, reads < 4) }
        });
        HttpResponseMessage Respond(HttpRequestMessage request)
        {
            if (request.Method == HttpMethod.Get)
                switch (request.RequestUri!.PathAndQuery)
                {
                    case "/api/ping": return Json(new { app = "oracle", version = "3.6.1" });
                    case "/api/auth": return Json(new { authenticated = true, local = true, pairingRequired = false });
                    case "/api/status": return Json(new { screen = new { active = false }, reach = new { screens = new { }, running = new { } } });
                    case "/api/web/status": return Json(new { enabled = true });
                    case route:
                        if (sends != 0) reads++;
                        return State(sends == 0);
                    case route + "/stream":
                        Verify(++streams == reads && armed, "one read per reconnect, tool stays armed while pending");
                        if (interrupted) held.TrySetResult();
                        return streams switch
                        {
                            1 when interrupted => Stream(Start("The"), "hold"),
                            1 => Stream(Start("The"), "pause", ": ping\n\n", More(" library"),
                                Event(new { type = "step", messageId, step = new { status = "running" } })),
                            2 => Stream(Start("The library"), More(" is"), "drop"),
                            3 => Stream(Start("The library is"), More(" by the sea"),
                                Event(new { type = "done", messageId, message = Assistant("Wrong ending.", false) })),
                            _ => throw new Exception("Unexpected extra stream")
                        };
                }
            if (request.Method == HttpMethod.Patch && request.RequestUri!.PathAndQuery == route)
            {
                patches++;
                Verify(patches == 1 || reads >= 4 || stops == 1, "no permission cleanup in a pending chat");
                armed = patches == 1;
                return State(sends == 0);
            }
            if (request.Method == HttpMethod.Post && request.RequestUri!.PathAndQuery == route + "/send")
            {
                Verify(++sends == 1 && armed, "one submission with permission");
                return Json(new { message, assistantId = messageId });
            }
            if (request.Method == HttpMethod.Post && request.RequestUri!.PathAndQuery == route + "/stop")
            {
                Verify(++stops == 1 && armed, "one stop before releasing a tool");
                return Json(new { ok = true });
            }
            throw new Exception("Unexpected operation in stream recovery");
        }
        using var api = new OracleChats(new OracleService(19483), new Fake((request, _) => Task.FromResult(Respond(request))));
        using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(20));
        var answer = await api.Send(chat, question, true, false, null, deadline.Token, null, null, null, null, list.Add);
        Verify(answer.Turns.Last().Text == final && !answer.Pending && !answer.Web && sends == 1 &&
            streams == 3 && reads == 4 && patches == 2, "resume after quiet start, step and disconnect, one verified ending");
        Verify(list.SequenceEqual(new[] { "The library", "The library is", "The library is by the sea" }),
            "no duplicates or unconfirmed endings after reconnect");

        // A real Stop ends the permission early. A lost preview never does.
        interrupted = true;
        sends = streams = reads = patches = 0;
        using var stop = new CancellationTokenSource();
        var pending = api.Send(chat, question, true, false, null, stop.Token, null, null, null, null, list.Add);
        await held.Task.WaitAsync(TimeSpan.FromSeconds(4));
        Verify(streams == 1 && armed, "held stream in progress");
        await api.Stop(chat, deadline.Token);
        stop.Cancel();
        await Reject<OperationCanceledException>(() => pending.WaitAsync(TimeSpan.FromSeconds(4)), "stop releases stream");
        Verify(stops == 1 && sends == 1 && patches == 2 && !armed, "confirmed stop clears permission once");

        Verify(OracleChats.PreviewSilence >= TimeSpan.FromSeconds(45), "allow at least two 20-second service pings");
        int activity = 0;
        using var input = new ReplyFragments(": ping\n\n", "dat", "a: {}\n\n");
        using var bounded = new BoundedEventInput(input, 512, "test", () => activity++);
        while (await bounded.ReadAsync(new byte[64]) > 0) { }
        Verify(activity == 3, "ping, partial line and remainder all reset silence timeout");
    }
}
