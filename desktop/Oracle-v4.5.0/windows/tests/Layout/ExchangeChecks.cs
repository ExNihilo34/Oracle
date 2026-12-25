using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Reflection;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using OracleWindows;

internal static class ExchangeChecks
{
    const string Project = "aabbccdd00112233", Chat = "bbeeff0011223344", Path = "/api/chats/" + Chat;
    const string Question = "Where is the lighthouse?", Answer = "At the south end of the island.";
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    static void Check(bool ok, string stage)
    {
        if (!ok) throw new InvalidOperationException("Service exchange failed at " + stage);
    }

    // No inner transport. Hold the final snapshot until the UI has displayed a partial reply.
    sealed class Fixture(int prior = 0) : HttpMessageHandler
    {
        internal readonly TaskCompletionSource First = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Continue = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal int Created, Submitted, Reads, Streams;
        internal bool Reject, Rerouted;
        internal int RouteReads, Moves;
        internal string Membership = Project;
        static HttpResponseMessage Json(object payload) => new(HttpStatusCode.OK) { Content = JsonContent.Create(payload) };
        HttpResponseMessage Snapshot(bool sent, bool pending = false, string partial = "At the south")
        {
            var messages = new List<object>();
            for (int i = 0; i < prior; i++)
                messages.Add(new { id = "prior" + i, role = i % 2 == 0 ? "user" : "assistant", content = "Message " + i,
                    steps = i % 2 == 1 ? new[] { new { kind = "search", status = "done", ms = 430 } } : null });
            if (sent)
            {
                messages.Add(new { id = "u1", role = "user", content = Question });
                messages.Add(new { id = "a1", role = "assistant", content = pending ? partial : Answer, pending });
            }
            return Json(new { id = Chat, title = "Lighthouses", projectId = Membership, messages,
                tools = new { screen = false, web = false } });
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            Check(uri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483" && uri.Query.Length == 0,
                "isolated service origin");
            if (request.Method == HttpMethod.Get) switch (uri.AbsolutePath)
            {
                case "/api/ping": return Json(new { app = "oracle", version = "3.6.1" });
                case "/api/auth": return Json(new { authenticated = true, local = true, pairingRequired = false });
                case "/api/projects": return Json(new[] { new { id = Project, name = "Coast" } });
                case "/api/models":
                    RouteReads++;
                    return Json(new { current = "fixture", models = new[] { new { id = "fixture", name = "Fixture",
                        source = "folder", state = "loaded", usable = true, vision = true, tools = true,
                        contextMax = 32768, pooled = Rerouted } } });
                case "/api/web/status": return Json(new { enabled = false });
                case "/api/status":
                    if (Reject) return new HttpResponseMessage(HttpStatusCode.Conflict);
                    return Json(new { model = new { id = "fixture", state = "loaded", contextSize = 32768 },
                        screen = new { active = false, enabled = false, @checked = false, available = "" },
                        reach = new { screens = new { }, running = new { } } });
                case Path + "/stream":
                    Check(++Streams == Reads && Streams <= 2 && Submitted == 1, "one stream per verified read after acknowledgment");
                    var snapshot = JsonSerializer.Serialize(new { type = "snapshot", messageId = "a1",
                        message = new { id = "a1", role = "assistant", content = Streams == 1 ? "At the south" : "At the south end", pending = true } });
                    var delta = JsonSerializer.Serialize(new { type = "delta", messageId = "a1",
                        content = Streams == 1 ? " e" : " of", reasoning = "hidden" });
                    return new HttpResponseMessage(HttpStatusCode.OK)
                    {
                        Content = new StringContent($"data: {snapshot}\n\ndata: {delta}\n\n", System.Text.Encoding.UTF8, "text/event-stream")
                    };
                case Path:
                    if (Submitted == 0) return Snapshot(false);
                    if (++Reads == 1) return Snapshot(true, true);
                    if (prior > 0 && Reads == 2)
                    {
                        First.TrySetResult();
                        await Continue.Task.WaitAsync(TimeSpan.FromSeconds(5), token);
                        return Snapshot(true, true, "At the south end");
                    }
                    Pending.TrySetResult();
                    await Release.Task.WaitAsync(TimeSpan.FromSeconds(5), token);
                    return Snapshot(true);
            }
            if (request.Method == HttpMethod.Patch && uri.AbsolutePath == Path)
            {
                using var patch = JsonDocument.Parse(await request.Content!.ReadAsByteArrayAsync(token));
                var fields = patch.RootElement;
                string? next = fields.GetProperty("projectId").GetString();
                Check(fields.EnumerateObject().Count() == 1 && next == (Membership == Project ? "" : Project),
                    "only change membership");
                Membership = next!;
                Moves++;
                return Snapshot(true);
            }
            Check(request.Method == HttpMethod.Post, "unexpected service method");
            using var doc = JsonDocument.Parse(await request.Content!.ReadAsByteArrayAsync(token));
            var body = doc.RootElement;
            if (uri.AbsolutePath == "/api/chats")
            {
                var tools = body.GetProperty("tools");
                Check(body.GetProperty("projectId").GetString() == Project && !tools.GetProperty("web").GetBoolean()
                    && !tools.GetProperty("screen").GetBoolean() && ++Created == 1, "project scope and defaults");
                return Snapshot(false);
            }
            Check(uri.AbsolutePath == Path + "/send" && body.EnumerateObject().Count() == 1 &&
                body.GetProperty("content").GetString() == Question && ++Submitted == 1, "single message submission");
            return Json(new { message = new { id = "u1", role = "user" }, assistantId = "a1" });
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
                await Exercise();
                await LongConversation(cancel: false);
                await LongConversation(cancel: true);
                await LongConversation(cancel: false, stream: true);
            }
            catch (Exception ex) { failure = ex; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw failure;
    }

    static async Task LongConversation(bool cancel, bool stream = false)
    {
        const int prior = 128;
        var directory = Directory.CreateTempSubdirectory("oracle-long-exchange-");
        using var http = new Fixture(prior);
        try
        {
            var w = new MainWindow(new Workspace(directory.FullName), 19483, http, allowStreamTest: stream);
            void Set(string name, object value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            T Get<T>(string name) => (T)typeof(MainWindow).GetField(name, Private)!.GetValue(w)!;
            StackPanel[] Rows() => w.Messages.Children.OfType<StackPanel>().ToArray();
            var model = new ServiceModel("fixture", "Fixture", "This PC", "loaded", true, true, 32768, 32768, true, false, "");
            Set("connected", true);
            Set("loaded", true);
            Set("toolsState", new ServiceToolsState(model, [model], false, false, false, false, "", true, false));
            var chat = new Conversation { ServiceId = Chat, ProjectId = Project, Search = false };
            for (int i = 0; i < prior; i++) chat.Turns.Add(new Turn(i % 2 == 0 ? "user" : "assistant", "Message " + i));
            typeof(MainWindow).GetMethod("OpenConversation", Private)!.Invoke(w, [chat]);
            w.ShowMatch(1);
            var oldPage = Rows()[0];
            w.Draft.Text = Question;
            http.Reject = true;
            await w.Ask(false);
            Check(ReferenceEquals(oldPage, Rows()[0]) && w.Draft.Text == Question &&
                w.Messages.Children.OfType<Button>().Single().IsEnabled, "preflight failure retains old page and draft");
            http.Reject = false;
            http.Rerouted = true;
            await w.Ask(false);
            Check(http.RouteReads == 1 && http.Submitted == 0 && w.Draft.Text == Question,
                "changed destination blocked without losing draft");
            http.Rerouted = false;
            var send = w.Ask(false);
            await Task.WhenAny(send, http.First.Task).WaitAsync(TimeSpan.FromSeconds(8));
            var rows = Rows();
            Check(!send.IsCompleted && rows.Length == 60 && Get<int>("pageEnd") == int.MaxValue && Get<bool>("follow") &&
                !w.Messages.Children.OfType<Button>().Single().IsEnabled, "accepted message jumps from history to latest page");
            var live = (MainWindow.LiveReply)((StackPanel)rows[^1].Children[0]).Children[0];
            Check(live.Shown == (stream ? "At the south e" : "At the south") && rows[^1].Children.Count == 1,
                "live text before formatting");
            Check(http.Streams == (stream ? 1 : 0) && chat.Turns[^1].Text == live.Shown, "preview received without replay");
            Set("follow", false);
            w.Draft.Text = "Another message";
            http.Continue.TrySetResult();
            await Task.WhenAny(send, http.Pending.Task).WaitAsync(TimeSpan.FromSeconds(8));
            Check(http.Streams == (stream ? 2 : 0) && http.Submitted == 1, "dropped live connection resumes without a second submission");
            Check(!send.IsCompleted && Rows().SequenceEqual(rows) && live.Shown == (stream ? "At the south end of" : "At the south end") &&
                rows.Select((row, i) => ReferenceEquals(row.Tag, chat.Turns[prior + 2 - rows.Length + i])).All(same => same),
                "updates retain visible rows and action identities");
            if (cancel) Get<CancellationTokenSource>("operation").Cancel();
            else http.Release.TrySetResult();
            await send.WaitAsync(TimeSpan.FromSeconds(8));
            var final = Rows();
            Check(final.Length == 60 && final.Take(59).SequenceEqual(rows.Take(59)) &&
                !ReferenceEquals(final[^1], rows[^1]) && final[^1].Children.Count == 2 &&
                chat.Turns[^1].Partial == cancel && ReferenceEquals(final[^1].Tag, chat.Turns[^1]) &&
                !Get<bool>("follow") && w.Draft.Text == "Another message", "final or cancelled response preserves draft and reader");
            var earlier = w.Messages.Children.OfType<Button>().Single();
            Check(earlier.IsEnabled, "earlier-page navigation restored after reply");
            earlier.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, earlier));
            Check(ReferenceEquals(Rows()[^1].Tag, chat.Turns[prior + 1 - 60]), "previous page directly precedes newest");
            var newer = w.Messages.Children.OfType<Button>().Last();
            newer.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, newer));
            Check(ReferenceEquals(Rows()[^1].Tag, chat.Turns[^1]), "more recent page returns to newest");
            w.Draft.Clear();
            w.Close();
            Console.WriteLine("Long service reply retained visible rows, reader position, paging and draft. Cancelled = " + cancel);
        }
        finally
        {
            http.Continue.TrySetResult();
            http.Release.TrySetResult();
            directory.Delete();
        }
    }

    static async Task Exercise()
    {
        var directory = Directory.CreateTempSubdirectory("oracle-exchange-");
        using var http = new Fixture();
        try
        {
            var db = new Workspace(directory.FullName);
            var w = new MainWindow(db, 19483, http);
            void Set(string name, object value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            void Call(string name, params object[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(w, args);
            Conversation Current() => (Conversation)typeof(MainWindow).GetField("current", Private)!.GetValue(w)!;
            var model = new ServiceModel("fixture", "Fixture", "This PC", "loaded", true, true, 32768, 32768, true, false, "");
            Set("connected", true);
            Set("loaded", true);
            Set("toolsState", new ServiceToolsState(model, [model], false, false, false, false, "", true, false));
            Set("projectsAvailable", true); Set("chatsAvailable", true);
            Set("projects", new OracleProject[] { new(Project, "Coast", "", 0, 0, DateTimeOffset.Now, false) });
            Call("ShowProjects", Project);
            var start = (Button)typeof(ProjectPage).GetField("start", Private)!.GetValue(w.Pages.Content)!;
            start.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, start));
            var chat = Current();
            Check(chat.ServiceId == "" && chat.ProjectId == Project && chat.ProjectName == "Coast" &&
                !w.IsLoaded && !w.IsVisible && w.Pages.Content == null, "new project conversation");
            w.Draft.Text = Question;
            Check(w.Send.IsEnabled && w.Web.IsChecked != true, "composer ready");
            var send = w.Ask(false);
            await Task.WhenAny(send, http.Pending.Task).WaitAsync(TimeSpan.FromSeconds(8));
            Check(!send.IsCompleted && w.Draft.Text == "" && !w.Draft.IsReadOnly &&
                chat.Turns is [ { Text: Question }, { Partial: true, Text: "At the south" } ], "progress");
            w.Draft.Text = "Next question";
            http.Release.TrySetResult();
            await send.WaitAsync(TimeSpan.FromSeconds(5));
            Check(chat.ServiceId == Chat && chat.Turns is [ { Text: Question }, { Partial: false, Text: Answer } ] &&
                w.Draft.Text == "Next question", "answer with draft retained");
            Check(w.History.Items.Count == 0 && w.ThreadTitle.Text.StartsWith("Coast"), "new project reply stays in project");
            Call("OpenConversation", new Conversation { ServiceId = "", Search = false });
            Check(chat.Turns.Count == 0, "shared content released when switching");
            Call("OpenShared", Chat);
            for (int i = 0; i < 100 && Current() != chat; i++) await Task.Delay(10);
            Check(Current() == chat && chat.Turns.Last().Text == Answer && w.Draft.Text == "Next question", "reopen from service");
            Check(w.History.Items.Count == 0 && w.ThreadTitle.Text.StartsWith("Coast"), "reopening doesn't add to general");
            w.Scope.SelectedIndex = (int)HistoryScope.All;
            Check(w.History.Items.Count == 1 && w.History.Items[0] is HistoryRow { Active: true, Draft: true }, "active project draft in all chats");
            w.Scope.SelectedIndex = (int)HistoryScope.Chats;
            var savedAnswer = chat.Turns.Last();
            bool CanMove() => w.ChatCommands().Items.OfType<MenuItem>()
                .Any(item => item.Header as string == "Move to project…" && item.IsEnabled);
            Check(CanMove(), "move command in shared chat");
            await w.MoveConversation(chat, Project, "");
            Check(http.Moves == 1 && chat.ProjectId == "" && w.History.Items.Count == 1 &&
                chat.Turns.Last() == savedAnswer && w.Draft.Text == "Next question", "move to general with draft");
            await w.MoveConversation(chat, Project, "");
            Check(http.Moves == 1 && chat.ProjectId == "", "stale origin refuses move");
            http.Reject = true;
            await w.MoveConversation(chat, "", Project);
            Check(http.Moves == 1 && chat.ProjectId == "" && w.History.Items.Count == 1, "refusal preserves membership");
            http.Reject = false;
            await w.MoveConversation(chat, "", Project);
            Check(http.Moves == 2 && chat.ProjectId == Project && w.History.Items.Count == 0 &&
                w.ThreadTitle.Text.StartsWith("Coast") && ReferenceEquals(chat.Turns.Last(), savedAnswer) &&
                w.Draft.Text == "Next question", "move back into project without transcript replacement");
            http.Reject = true;
            await w.Ask(false);
            Check(w.Draft.Text == "Next question" && http.Created == 1 && http.Submitted == 1 &&
                http.Reads >= 3 && chat.Turns.Count == 2, "preflight rejection preserves draft without replay");
            bool refused = false;
            try { db.Save(chat); } catch (Notice) { refused = true; }
            Check(refused && !directory.EnumerateFileSystemInfos().Any(), "no local service transcript");
            w.Draft.Clear();
            w.Close();
            Console.WriteLine("Service project composer, progress, reply, drafts, reopening and storage isolation passed.");
        }
        finally
        {
            http.Release.TrySetResult();
            foreach (var file in directory.GetFiles()) file.Delete();
            directory.Delete();
        }
    }
}
