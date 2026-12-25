using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // Messages that wait for a reply to end, and chats with shared folders. test_together.py covers
    // the same with a real service; these are the cases a real one doesn't produce on request.
    static async Task WaitingMessagesTests()
    {
        const string chat = "abcdef01", path = "/api/chats/" + chat;
        string Json(object value) => JsonSerializer.Serialize(value);
        var writes = new List<string>();
        object[] messages = [new { id = "u1", role = "user", content = "Hi" }, new { id = "a1", role = "assistant", content = "", pending = true }];
        OracleChats Client(string state, Func<string, string>? write = null, bool screen = false) =>
            new(new OracleService(19483), new Fake(async (request, token) =>
            {
                string route = request.RequestUri!.PathAndQuery;
                if (request.Method == HttpMethod.Get) return Reply(route switch
                {
                    "/api/ping" => """{"app":"oracle","version":"3.7.0"}""",
                    "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""",
                    "/api/status" => Json(new { screen = new { active = screen }, reach = new { screens = new { }, running = new { } } }),
                    path => state,
                    _ => throw new Exception("Unexpected read " + route)
                });
                writes.Add(request.Method + " " + route + " " + (request.Content == null ? "" : await request.Content.ReadAsStringAsync(token)));
                return Reply((write ?? throw new Exception("Unexpected write"))(route));
            }));
        string Chat(object? queue = null, bool web = false) =>
            Json(new { id = chat, generating = true, tools = new { web }, queue = queue ?? Array.Empty<object>(), messages });
        object Item(string id, string content) => new { id, content, via = "pc" };

        using (var api = Client(Chat(), _ => Json(new { queue = new[] { Item("q1", "Next") } })))
        {
            Verify((await api.Queue(chat, "Next", null, default)).Single() == new WaitingMessage("q1", "Next", false) &&
                writes.Single() == $$"""POST {{path}}/queue {"content":"Next"}""", "one message waits once");
            await Reject<Notice>(() => api.Queue(chat, " ", null, default), "empty waiting message");
            await Reject<Notice>(() => api.Queue(chat, "password: hunter2secret9", null, default), "credential in a waiting message");
            Verify(writes.Count == 1, "refused before it leaves the app");
        }
        writes.Clear();
        using (var api = Client(Chat(web: true)))
            await Reject<Notice>(() => api.Queue(chat, "Next", null, default), "web access is not handed on");
        using (var api = Client(Chat(), screen: true))
            await Reject<Notice>(() => api.Queue(chat, "Next", null, default), "nothing waits during screen control");
        // Sent or changed on another device meanwhile: don't offer it as unsent text.
        var shown = new WaitingMessage("q1", "Next", false);
        foreach (var now in new[] { Chat(), Chat(new[] { Item("q1", "Changed") }) })
            using (var api = Client(now))
                await Reject<Notice>(() => api.TakeBack(chat, shown, default), "a stale waiting message");
        Verify(writes.Count == 0, "stale changes are read-only");
        using (var api = Client(Chat(new[] { Item("q1", "Next") }), _ => Json(new { queue = new[] { Item("q1", "Next") } })))
            await Reject<Notice>(() => api.TakeBack(chat, shown, default), "not confirmed");
        using (var api = Client(Chat(new[] { Item("q1", "Next") })))
            await Reject<Notice>(() => api.SendWaiting(chat, shown, default), "send now only after the reply");
        using (var api = Client(Chat(new[] { Item("../q1", "Next"), Item("q2", "token = abcdef123456") })))
            Verify((await api.Chat(chat, default)).Waiting.Single() is { Id: "q2", Text: "[Sensitive message hidden]" }, "unsafe rows");

        // Every photo of a message from a phone, and an honest note about one this app can't show.
        string Photo(char fill) => Privacy.ImagePrefix + "/9j/" + new string(fill, 40);
        using (var api = Client(Json(new { id = chat, messages = new object[] {
            new { id = "u1", role = "user", content = "Which one?", images = new[] { Photo('A'), "data:image/png;base64,AAAA", Photo('B'), Photo('C') } },
            new { id = "a1", role = "assistant", content = "The second." } } })))
        {
            var turn = (await api.Chat(chat, default)).Turns[0];
            Verify(turn.Image == Photo('A') && turn.MorePhotos.SequenceEqual([Photo('B'), Photo('C')]) &&
                turn.Text == "Which one?\n[Other photos omitted]", "every photo");
            var copy = ConversationTools.Branch(new Conversation { Turns = [turn with { Text = "Which one?" }] }, 0).Turns[0];
            Verify(copy.Image == Photo('A') && copy.MorePhotos.Length == 0 && copy.Text.EndsWith("[Other photos omitted]"), "a saved copy says what it leaves out");
        }

        // The last letters show although nothing follows them.
        var pipe = new System.IO.Pipelines.Pipe();
        async Task Event(object item) =>
            await pipe.Writer.WriteAsync(System.Text.Encoding.UTF8.GetBytes("data: " + Json(item) + "\n\n"));
        using (var api = new OracleChats(new OracleService(19483), new Fake((request, _) =>
        {
            Verify(request.RequestUri!.AbsolutePath == path + "/stream", "only the live text");
            var content = new StreamContent(pipe.Reader.AsStream());
            content.Headers.ContentType = new("text/event-stream");
            return Task.FromResult(new HttpResponseMessage { Content = content });
        })))
        {
            var last = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            var follower = new OracleChats.ReplyFollower(api, text => { if (text == "One, two, three.") last.TrySetResult(); });
            var pending = new OracleChat(chat, "Chat", "", [new Turn("assistant", "", Partial: true) { InProgress = true }], false, false, true, "")
                { PendingMessageId = "a1" };
            var waiting = follower.Wait(pending, default);
            await Event(new { type = "snapshot", messageId = "a1", message = new { id = "a1", role = "assistant", content = "One,", pending = true } });
            await Event(new { type = "delta", messageId = "a1", content = " two," });
            await Event(new { type = "delta", messageId = "a1", content = " three." });
            await last.Task.WaitAsync(TimeSpan.FromSeconds(2));
            Verify(!waiting.IsCompleted, "the reply itself goes on");
            await Event(new { type = "done", messageId = "a1" });
            await waiting.WaitAsync(TimeSpan.FromSeconds(2));
        }

        // The service's own explanation reaches the person. Anything unreadable gets the general one.
        foreach (var (error, status) in new[] { ("The Mac mini ran out of memory for this model.", "The Mac mini ran out of memory for this model."),
            ("Bad\nlines", "Oracle couldn’t finish this reply. Check the selected service model.") })
            using (var api = Client(Json(new { id = chat, messages = new object[] { messages[0], new { id = "a1", role = "assistant", content = "", error } } })))
                Verify((await api.Chat(chat, default)).Status == status, "why a reply failed");
    }
}
