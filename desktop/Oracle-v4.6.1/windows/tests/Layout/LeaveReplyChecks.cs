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

// Another chat or page opens while a reply is written here, and the reply goes on. A chat that waits
// for an answer says so everywhere, and its request is only ever shown in the chat itself.
internal static class LeaveReplyChecks
{
    const string First = "aaeeff0011223344", Second = "bbeeff0011223344";
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    static void Check(bool ok, string stage)
    {
        if (!ok) throw new InvalidOperationException("Leaving a reply failed at " + stage);
    }

    sealed class Fixture : HttpMessageHandler
    {
        internal int Sent, Stopped;
        internal bool Done, Web;
        internal string Partial = "At the south";
        internal readonly List<string> Reads = [];
        static object Said(string id, string role, string content, bool pending = false) => new { id, role, content, pending };
        object Body(string id) => id == Second
            ? new { id, title = "Harbors", generating = false, messages = new[] { Said("b1", "user", "Any harbor?"), Said("b2", "assistant", "In the north.") }, tools = new { web = false, screen = false } }
            : new { id, title = "Lighthouses", generating = Sent > 0 && !Done, tools = new { web = Web, screen = false },
                messages = Sent == 0 ? [Said("a1", "user", "Hello"), Said("a2", "assistant", "Hello.")] : new[] { Said("a1", "user", "Hello"), Said("a2", "assistant", "Hello."),
                    Said("a3", "user", "Where is the lighthouse?"), Said("a4", "assistant", Done ? "At the south end." : Partial, !Done) } };
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            Check(uri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483", "isolated service origin");
            string path = uri.AbsolutePath;
            await Task.Yield();
            token.ThrowIfCancellationRequested();
            if (path.EndsWith("/stop")) Stopped++;
            object? body = path switch
            {
                "/api/ping" => new { app = "oracle", version = "3.9.0" },
                "/api/auth" => new { authenticated = true, local = true, pairingRequired = false },
                "/api/models" => new { current = "fixture", models = new[] { new { id = "fixture", name = "Fixture", source = "folder", state = "loaded", usable = true, vision = true, tools = true, contextMax = 32768 } } },
                "/api/web/status" => new { enabled = false },
                "/api/status" => new { model = new { id = "fixture", state = "loaded", contextSize = 32768 }, screen = new { active = false, enabled = false, @checked = false, available = "" }, reach = new { screens = new { }, running = new { } } },
                "/api/chats/" + First or "/api/chats/" + Second when request.Method == HttpMethod.Get => Read(path[11..]),
                "/api/chats/" + First + "/send" => Send(),
                _ => null
            };
            return body == null ? new HttpResponseMessage(HttpStatusCode.NotFound) : new(HttpStatusCode.OK) { Content = JsonContent.Create(body) };
        }
        object Read(string id) { lock (Reads) Reads.Add(id); return Body(id); }
        object Send() { Sent++; return new { message = new { id = "a3", role = "user" }, assistantId = "a4" }; }
    }

    internal static void Run(string output)
    {
        Check(Application.Current is App { LayoutOnly: true }, "offscreen application required");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(output); }
            catch (Exception error) { failure = error; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Throw(failure);
        Console.WriteLine("Another chat opens while a reply is written, and a chat that waits for an answer says so.");
    }

    static async Task Exercise(string output)
    {
        var directory = Directory.CreateTempSubdirectory("oracle-leave-");
        using var http = new Fixture();
        try
        {
            var w = new MainWindow(new Workspace(directory.FullName), 19483, http);
            void Set(string name, object? value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            T Get<T>(string name) => (T)typeof(MainWindow).GetField(name, Private)!.GetValue(w)!;
            T Now<T>(string name) => (T)typeof(MainWindow).GetProperty(name, Private)!.GetValue(w)!;
            object? Call(string name, params object?[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(w, args);
            Conversation Current() => Get<Conversation>("current");
            Conversation Row(string id) => Get<Dictionary<string, Conversation>>("shared")[id];
            void Press(Button button) => button.RaiseEvent(new RoutedEventArgs(System.Windows.Controls.Primitives.ButtonBase.ClickEvent));
            async Task Until(Func<bool> done, string stage)
            {
                for (int i = 0; i < 400 && !done(); i++) await Task.Delay(20);
                Check(done(), stage);
            }
            var clock = DateTimeOffset.UtcNow;
            void Listed(bool generating = false, bool asking = false, bool second = false) => Call("ApplyChatIndex", new[] {
                new OracleChatSummary(First, "Lighthouses", "", clock, false, "", generating, asking),
                new OracleChatSummary(Second, "Harbors", "", clock.AddMinutes(-5), false, "", second, second) }, true);
            var model = new ServiceModel("fixture", "Fixture", "This PC", "loaded", true, true, 32768, 32768, true, false, "");
            Set("connected", true); Set("loaded", true); Set("chatsAvailable", true); Set("projectsAvailable", true);
            Set("toolsState", new ServiceToolsState(model, [model], false, false, false, false, "", true, false));
            Listed();
            Call("OpenShared", First);
            await Until(() => Current().Turns.Count == 2 && !Now<bool>("Busy"), "open");

            async Task Write()
            {
                w.Draft.Text = "Where is the lighthouse?";
                _ = (Task)Call("SendShared", false, null)!;
                await Until(() => Now<bool>("CanLeaveReply"), "the reply begins");
            }
            await Write();
            Check(Now<bool>("Busy") && w.NewButton.IsEnabled && w.ServiceChoice.IsEnabled, "the ways out are open");
            w.Draft.Text = "And the harbor?";

            // The chat that is open already: nothing happens. Another one: it opens, and the reply goes on.
            Call("OpenRow", Current());
            Check(Now<bool>("Busy") && !Get<bool>("leaving"), "the same chat");
            Call("OpenRow", Row(Second));
            await Until(() => Current().ServiceId == Second && Current().Turns.Count == 2 && !Now<bool>("Busy"), "another chat");
            Check(http.Sent == 1 && http.Stopped == 0 && !Get<bool>("sendingShared") && !Get<bool>("sharedPending") && w.Draft.Text == "", "the reply was not stopped");
            Check(!w.Status.Text.Contains("Stop"), "no word of a stop: " + w.Status.Text);

            // Back again: the draft is there, and the reply is followed to its end.
            http.Partial = "At the south end";
            Call("OpenRow", Row(First));
            await Until(() => Current().ServiceId == First && Get<bool>("sharedPending") && Current().Turns.Count == 4, "back to the reply");
            Check(w.Draft.Text == "And the harbor?", "the draft was kept");
            http.Done = true;
            await Until(() => !Get<bool>("sharedPending") && Current().Turns[^1] is { Partial: false, Text: "At the south end." }, "its end");

            // A page, a new chat.
            http.Done = false; http.Sent = 0; w.Draft.Clear();
            await Write();
            w.Navigate("projects");
            await Until(() => w.Pages.Content is ProjectPage, "a page");
            Check(http.Stopped == 0 && Current().ServiceId == First, "the chat stays behind the page");
            Call("Back");
            http.Done = true;
            await Until(() => !Get<bool>("sharedPending") && Current().Turns[^1].Text == "At the south end.", "read on after the page");
            http.Done = false; http.Sent = 0;
            await Write();
            Call("NewChat", null, null);
            await Until(() => Current().ServiceId == "" && !Now<bool>("Busy"), "a new chat");
            Check(http.Stopped == 0 && w.Draft.Text == "", "a new chat is empty");
            http.Done = true;

            // Web access ends with its reply: this window has to stay until then, and says so.
            Call("OpenShared", First);
            await Until(() => Current().ServiceId == First && !Now<bool>("Busy") && !Get<bool>("sharedPending"), "open again");
            http.Done = false; http.Sent = 0; http.Web = true;
            w.Draft.Text = "Where is the lighthouse?";
            _ = (Task)Call("SendShared", false, null)!;
            await Until(() => Get<bool>("sendingShared") && Get<bool>("sharedToolActive"), "a reply with web access");
            Call("OpenRow", Row(Second));
            await Task.Delay(100);
            Check(Current().ServiceId == First && Now<bool>("Busy") && w.Status.Text.Contains("may use the web"), "it stays: " + w.Status.Text);
            http.Web = false; http.Done = true;
            await Until(() => !Now<bool>("Busy"), "it ends");

            // A question in another chat: a notice, the list and the line above it.
            Call("OpenShared", Second);
            await Until(() => Current().ServiceId == Second && !Now<bool>("Busy"), "the other chat");
            Check(w.AskingBar.Visibility == Visibility.Collapsed, "nothing waits");
            Listed(generating: true, asking: true);
            Check(w.AskingBar.Visibility == Visibility.Visible && w.AskingText.Text == "“Lighthouses” needs your answer" && Row(First).Asking && !Row(Second).Asking, "a notice");
            Check(w.ActiveReplies.Visibility == Visibility.Visible && w.ActiveReplyLabel.Text == "1 reply needs your answer", "the line above the list");
            var surface = (FrameworkElement)w.Content;
            foreach (int width in new[] { 1200, 640, 430 })
            {
                surface.Measure(new Size(width, 760)); surface.Arrange(new Rect(0, 0, width, 760)); surface.UpdateLayout();
                Layout.Save(surface, width, 760, "asking", output);
                Check(w.AskingBar.ActualWidth <= width - 28 + 1 && w.AskingOpen.ActualHeight >= 34 && w.AskingText.ActualWidth > 60, "a window of " + width);
            }

            // Later: only this question is put off. The next one of the same chat is told again.
            Press(w.AskingLater);
            Check(w.AskingBar.Visibility == Visibility.Collapsed && w.ActiveReplyLabel.Text.Contains("needs your answer"), "later");
            Listed(generating: true, asking: true);
            Check(w.AskingBar.Visibility == Visibility.Collapsed, "still later");
            Listed(generating: true);
            Check(!Row(First).Asking && w.ActiveReplyLabel.Text == "1 reply in progress", "answered elsewhere");
            Listed(generating: true, asking: true);
            Check(w.AskingBar.Visibility == Visibility.Visible, "the next question");

            // It opens the chat. There the request itself is shown, so the notice goes; over a page it comes back.
            http.Done = true;
            Press(w.AskingOpen);
            await Until(() => Current().ServiceId == First && !Now<bool>("Busy"), "it opens the chat");
            Listed(generating: true, asking: true);
            Check(w.AskingBar.Visibility == Visibility.Collapsed, "not in its own chat");
            w.Navigate("projects");
            Check(w.AskingBar.Visibility == Visibility.Visible, "over a page");
            Call("Back");
            Listed(generating: true, asking: true, second: true);
            Check(w.AskingText.Text == "“Harbors” needs your answer" && w.ActiveReplyLabel.Text == "2 replies need your answer", "two chats");
            w.Draft.Clear();
            w.Close();
        }
        finally { directory.Delete(true); }
    }
}
