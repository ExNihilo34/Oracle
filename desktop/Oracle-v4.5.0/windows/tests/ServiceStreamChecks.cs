using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // A stream that stays open after its first events. A preview must be
    // observable before EOF, and cancelling must release the pending reader.
    sealed class HeldEvents(string events) : MemoryStream(Encoding.UTF8.GetBytes(events))
    {
        internal bool Released;
        static async Task<int> Hold(CancellationToken token)
        {
            await Task.Delay(Timeout.Infinite, token);
            return 0;
        }
        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default) =>
            Position < Length ? base.ReadAsync(buffer, token) : new ValueTask<int>(Hold(token));
        public override Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken token) =>
            Position < Length ? base.ReadAsync(buffer, offset, count, token) : Hold(token);
        protected override void Dispose(bool disposing)
        {
            Released |= disposing;
            base.Dispose(disposing);
        }
    }

    static async Task ServiceStreamChecks()
    {
        const string chat = "a123456789abcdef", path = "/api/chats/" + chat, reply = "answer01";
        const string question = "When does the ferry leave?", saved = "The verified crossing is at midday.";
        const string media = "text/event-stream", draft = "The ferry", interim = "The ferry leaves at noon.";
        const string privateText = "private fixture reasoning";
        const string verifiedAsk = "0011223344556677";
        string Event(object item) => "data: " + JsonSerializer.Serialize(item) + "\n\n";
        object Step(string ask) => new { id = "s1", tool = "run_python", kind = "code", status = "waiting",
            ask = "Run this program on the PC?", askId = ask, askOnce = true, code = "print(2+2)", detail = "print(2+2)" };
        object Assistant(string text, bool pending, string id = reply, bool waiting = false) => new
        {
            id, role = "assistant", content = text, pending, reasoning = privateText,
            steps = waiting ? new[] { Step(verifiedAsk) } : Array.Empty<object>()
        };
        string Snapshot(string text, string id = reply, string nested = reply) =>
            Event(new { type = "snapshot", messageId = id, message = Assistant(text, true, nested) });
        string Delta(string text, string id = reply) =>
            Event(new { type = "delta", messageId = id, content = text, reasoning = privateText });
        string end = Event(new { type = "done", messageId = reply, message = Assistant("Stream-only ending", false) });
        string valid = Snapshot(draft) + Delta(" leaves") + Delta(" at noon.");
        string waitingStep = Event(new { type = "step", messageId = reply, step = Step("abcdef0123456789") });
        var user = new { id = "user01", role = "user", content = question };
        HttpResponseMessage Json(object value) => Reply(JsonSerializer.Serialize(value));
        HttpResponseMessage Transcript(bool pending, bool waiting = false, string id = reply) => Json(new
        {
            id = chat, generating = pending,
            messages = new[] { user, Assistant(pending ? draft : saved, pending, id, waiting) }
        });

        async Task Exercise(string label, Func<HttpResponseMessage> events, bool requirePreview = false,
            bool waiting = false, bool cancel = false, bool wrongFinal = false)
        {
            int streams = 0, reads = 0, sends = 0, unexpected = 0;
            var changes = new List<OracleChat>();
            var previews = new List<string>();
            var seen = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            using var cancellation = new CancellationTokenSource();
            using var api = new OracleChats(new OracleService(19483), new Fake(async (request, token) =>
            {
                var uri = request.RequestUri!;
                Verify(uri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483" &&
                    request.Headers.GetValues("Origin").Single() == "http://127.0.0.1:19483" &&
                    !request.Headers.Contains("Cookie") && request.Headers.Authorization == null, label + " local service only");
                if (request.Method == HttpMethod.Get && request.Content == null)
                {
                    switch (uri.PathAndQuery)
                    {
                        case "/api/ping": return Json(new { app = "oracle", version = "3.6.1" });
                        case "/api/auth": return Json(new { authenticated = true, local = true, pairingRequired = false });
                        case "/api/status": return Json(new { screen = new { active = false },
                            reach = new { screens = new { }, running = new { } } });
                        case path:
                            if (sends == 0) return Json(new { id = chat, messages = Array.Empty<object>() });
                            if (++reads == 1) return Transcript(true);
                            if (waiting && reads == 2) return Transcript(true, true);
                            return Transcript(false, id: wrongFinal ? "replacement" : reply);
                        case path + "/stream":
                            Verify(sends == 1 && reads == 1 && ++streams == 1, label + " stream only after verified pending GET");
                            return events();
                    }
                }
                if (request.Method == HttpMethod.Post && uri.PathAndQuery == path + "/send")
                {
                    string body = await request.Content!.ReadAsStringAsync(token);
                    Verify(++sends == 1 && body == JsonSerializer.Serialize(new { content = question }), label + " one message only");
                    return Json(new { message = user, assistantId = reply });
                }
                unexpected++;
                throw new InvalidOperationException("Unexpected stream request");
            }));

            var send = api.Send(chat, question, false, false, changes.Add, cancellation.Token, null, null, null, null,
                text => { previews.Add(text); seen.TrySetResult(); });
            if (cancel)
            {
                try { await seen.Task.WaitAsync(TimeSpan.FromSeconds(8)); }
                finally { cancellation.Cancel(); }
                await Reject<OperationCanceledException>(() => send.WaitAsync(TimeSpan.FromSeconds(8)), "cancel a live preview");
                Verify(reads == 1 && changes.All(change => change.Pending), "no invented final answer on cancel");
            }
            else if (wrongFinal)
            {
                await Reject<Notice>(() => send, "the final chat must still match the receipt");
                Verify(reads >= 2 && changes.All(change => change.Pending), "stream completion cannot confirm another reply");
            }
            else
            {
                var final = await send.WaitAsync(TimeSpan.FromSeconds(12));
                Verify(!final.Pending && final.Turns.Last().Text == saved && reads >= (waiting ? 3 : 2) &&
                    changes.Count(change => !change.Pending) == 1 && changes.Last() == final,
                    label + " final answer comes from a fresh chat read");
            }
            Verify(sends == 1 && streams == 1 && unexpected == 0, label + " no retransmission, answer or tool mutation");
            Verify(previews.All(text => text.Length > 0 && interim.StartsWith(text, StringComparison.Ordinal)) &&
                (!requirePreview || previews.Any(text => text.Length > draft.Length)), label + " only verified interim text");
            Verify(changes.All(change => change.Turns.All(t => t.Text == question || t.Text == draft || t.Text == saved)),
                label + " no private reasoning or streaming fragments in chat history");
            var approvals = changes.Where(change => change.NeedsApproval).ToArray();
            Verify(waiting ? approvals.Length == 1 && approvals[0].Approval?.AskId == verifiedAsk : approvals.Length == 0,
                label + " only the authoritative chat may request approval");
        }

        await Exercise("snapshot and deltas", () => Reply(valid + end, media), requirePreview: true);
        await Exercise("foreign snapshot", () => Reply(Snapshot("Other reply", "another", "another") + end, media));
        await Exercise("mismatched message", () => Reply(Snapshot("Wrong nested ID", nested: "another") + end, media));
        await Exercise("foreign delta", () => Reply(Snapshot(draft) + Delta("wrong reply", "another") + end, media));
        await Exercise("malformed JSON", () => Reply("data: {broken\n\n", media));
        await Exercise("wrong media type", () => Reply(Snapshot("Untrusted body") + end, "text/plain"));
        await Exercise("endpoint unavailable", () => new HttpResponseMessage(HttpStatusCode.NotFound));
        await Exercise("tool question", () => Reply(Snapshot(draft) + waitingStep + Delta("after request") + end, media),
            waiting: true);
        await Exercise("replaced final", () => Reply(valid + end, media), wrongFinal: true);
        using var held = new HeldEvents(valid);
        await Exercise("cancellation", () =>
        {
            var content = new StreamContent(held);
            content.Headers.ContentType = new MediaTypeHeaderValue(media);
            return new HttpResponseMessage(HttpStatusCode.OK) { Content = content };
        }, requirePreview: true, cancel: true);
        Verify(held.Released, "cancellation closes stream resources");
    }
}
