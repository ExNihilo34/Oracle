using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Reflection;
using System.Text.Json;
using System.Windows;
using System.Windows.Threading;
using OracleWindows;

internal static class StopReviewChecks
{
    const string Id = "1234567890abcdef", Route = "/api/chats/" + Id;
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    static readonly TimeSpan Limit = TimeSpan.FromSeconds(5);
    static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException("Stop: " + message);
    }

    sealed class Service(string tool) : HttpMessageHandler
    {
        public bool Pending = true, Cleared, Refuse, Queued;
        public string Reply = "a1";
        public int Stops, Changes;
        public readonly TaskCompletionSource Clearing = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Continue = new(TaskCreationOptions.RunContinuationsAsynchronously);

        static HttpResponseMessage Json(object value) => new(HttpStatusCode.OK) { Content = JsonContent.Create(value) };
        HttpResponseMessage Chat() => Json(new
        {
            id = Id, title = "Stop checks", generating = Pending, queue = Queued ? new[] { "next" } : Array.Empty<string>(),
            tools = new { web = !Cleared && tool == "web", screen = !Cleared && tool == "screen" },
            messages = new object[]
            {
                new { id = "u1", role = "user", content = "Question" },
                new { id = Reply, role = "assistant", pending = Pending, content = "Saved portion", error = Pending ? "" : "Stopped" }
            }
        });

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            string path = request.RequestUri!.AbsolutePath;
            if (request.Method == HttpMethod.Get)
            {
                if (path == "/api/ping") return Json(new { app = "oracle", version = "3.6.3" });
                if (path == "/api/auth") return Json(new { authenticated = true, local = true, pairingRequired = false });
                if (path == Route) return Chat();
            }
            if (path == Route + "/stop" && request.Method == HttpMethod.Post)
            {
                Check(Pending && Stops++ == 0, "single current stop");
                Pending = false;
                return Json(new { ok = true });
            }
            Check(request.Method == HttpMethod.Patch && path == Route && !Pending && !Queued && Changes++ == 0,
                "permission change only after stop");
            using var data = JsonDocument.Parse(await request.Content!.ReadAsByteArrayAsync(token));
            var entry = data.RootElement.GetProperty("tools").EnumerateObject().Single();
            Check(entry.Name == tool && entry.Value.ValueKind == JsonValueKind.False, "only original permission disabled");
            Clearing.TrySetResult();
            await Continue.Task.WaitAsync(Limit, token);
            Cleared = !Refuse;
            return Chat();
        }
    }

    internal static void Run()
    {
        Check(Application.Current is App { LayoutOnly: true }, "offscreen application required");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try
            {
                await Reopened("screen");
                await Reopened("web");
                await Identity();
            }
            catch (Exception ex) { failure = ex; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw failure;
        Console.WriteLine("Passed reopened Stop, delayed permission release and reply identity checks.");
    }

    static async Task Reopened(string tool)
    {
        var root = Directory.CreateTempSubdirectory("oracle-stop-");
        using var fixture = new Service(tool);
        var window = new MainWindow(new Workspace(root.FullName), 19483, fixture);
        void Set(string name, object value) => typeof(MainWindow).GetField(name, Private)!.SetValue(window, value);
        object? Call(string name, params object[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(window, args);
        bool Detach() => (bool)typeof(MainWindow).GetProperty("CanDetachShared", Private)!.GetValue(window)!;
        try
        {
            Set("loaded", true);
            Set("connected", true);
            var chat = new Conversation { ServiceId = Id, Title = "Stop checks", Search = false };
            Call("OpenConversation", chat);
            Set("sharedPending", true);
            var pending = new OracleChat(Id, chat.Title, "", [], false, false, true, "") { PendingMessageId = "a1" };
            Call("ShowToolState", pending);
            Check(Detach(), "background completion allowed for an identified plain reply");
            Call("ShowToolState", pending with { Screen = tool == "screen", Web = tool == "web" });
            Check(!Detach(), "armed chat stays open until stopped");
            window.Draft.Text = "Preserve my next question";
            Call("ClearChatTools");
            Check(fixture.Changes == 0, "manual clear waits for completion");
            var stop = (Task<bool>)Call("StopPendingAsync", true)!;
            await fixture.Clearing.Task.WaitAsync(Limit);
            Check(!stop.IsCompleted && fixture.Stops == 1 && !Detach(), "close waits for server confirmation");
            Check(!await (Task<bool>)Call("StopPendingAsync", true)!, "duplicate stop blocked");
            fixture.Continue.TrySetResult();
            Check(await stop.WaitAsync(Limit) && fixture.Cleared && fixture.Changes == 1 &&
                window.Draft.Text == "Preserve my next question" && window.Send.IsEnabled &&
                chat.Turns.Last() is { Text: "Saved portion", Partial: true }, "saved result and draft after stop");
        }
        finally
        {
            fixture.Continue.TrySetResult();
            window.Draft.Clear();
            window.Close();
            root.Delete(true);
        }
    }

    static async Task Identity()
    {
        using var fixture = new Service("web");
        using var client = new OracleChats(new OracleService(19483), fixture);
        async Task Reject(Func<Task> action)
        {
            try { await action(); }
            catch (Notice) { return; }
            throw new Exception("Unsafe stop or permission change accepted.");
        }
        await Reject(() => client.StopOwned(Id, null, default));
        var pending = await client.Chat(Id, default);
        await Reject(() => client.StoppedReply(Id, "a1", pending, default));
        fixture.Pending = false;
        fixture.Reply = "a2";
        await Reject(() => client.StoppedReply(Id, "a1", pending, default));
        fixture.Reply = "a1";
        fixture.Queued = true;
        await Reject(() => client.StoppedReply(Id, "a1", pending, default));
        fixture.Queued = false;
        await Reject(() => client.StoppedReply(Id, "a1", pending with { Web = false, Screen = true }, default));
        await Reject(() => client.StoppedReply(Id, "a1", null, default));
        Check(fixture.Changes == 0 && fixture.Stops == 0, "unknown, changed and queued replies have no writes");
        fixture.Refuse = true;
        fixture.Continue.TrySetResult();
        await Reject(() => client.StoppedReply(Id, "a1", pending, default));
        Check(fixture.Changes == 1 && !fixture.Cleared, "unconfirmed release is never repeated");
    }
}
