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
    sealed class Fixture : HttpMessageHandler
    {
        internal readonly TaskCompletionSource Pending = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal int Created, Submitted, Reads;
        internal bool Reject;
        static HttpResponseMessage Json(object payload) => new(HttpStatusCode.OK) { Content = JsonContent.Create(payload) };
        static HttpResponseMessage Snapshot(bool sent, bool pending = false)
        {
            object[] messages = sent ?
                [new { id = "u1", role = "user", content = Question },
                 new { id = "a1", role = "assistant", content = pending ? "At the south" : Answer, pending }] : [];
            return Json(new { id = Chat, title = "Lighthouses", projectId = Project, messages,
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
                case "/api/status":
                    if (Reject) return new HttpResponseMessage(HttpStatusCode.Conflict);
                    return Json(new { model = new { id = "fixture" }, screen = new { active = false },
                        reach = new { screens = new { }, running = new { } } });
                case Path:
                    if (Submitted == 0) return Snapshot(false);
                    if (++Reads == 1) return Snapshot(true, true);
                    Pending.TrySetResult();
                    await Release.Task.WaitAsync(TimeSpan.FromSeconds(5), token);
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
            try { await Exercise(); }
            catch (Exception ex) { failure = ex; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw failure;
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
            Call("OpenConversation", new Conversation { ServiceId = "", Search = false });
            Check(chat.Turns.Count == 0, "shared content released when switching");
            Call("OpenShared", Chat);
            for (int i = 0; i < 100 && Current() != chat; i++) await Task.Delay(10);
            Check(Current() == chat && chat.Turns.Last().Text == Answer && w.Draft.Text == "Next question", "reopen from service");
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
