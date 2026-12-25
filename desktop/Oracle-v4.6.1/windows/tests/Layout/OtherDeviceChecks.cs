using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Reflection;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using System.IO;
using OracleWindows;

// A phone writes, asks and answers in the chat that is open in the window. Nothing is sent from here.
internal static class OtherDeviceChecks
{
    const string Chat = "bbeeff0011223344", Route = "/api/chats/" + Chat, Ask = "0011223344556677";
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    static void Check(bool ok, string stage)
    {
        if (!ok) throw new InvalidOperationException("Other devices failed at " + stage);
    }

    sealed class Fixture : HttpMessageHandler
    {
        internal readonly List<object> Messages = [Said("u1", "user", "Where is the lighthouse?"), Said("a1", "assistant", "At the south end.")];
        internal int Reads;
        internal readonly List<string> Closed = [];
        internal bool Unclosable;
        object Reminder(string id, string message, string chat, bool late) => new { id, message, at = "2026-12-24T17:00:00Z", chatId = chat, chatTitle = chat == "" ? "" : "Lighthouses", state = "shown", seen = Closed.Contains(id), late };
        internal static object Said(string id, string role, string content) => new { id, role, content };
        internal static object Asking() => new { id = "a3", role = "assistant", content = "I can check that.", pending = true, steps = new[] { new
        {
            id = "s1", kind = "code", status = "waiting", tool = "run_python", askId = Ask, ask = "Run this program on the PC?", askOnce = true, detail = "print(2+2)", code = "print(2+2)"
        } } };
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            if (request.Method == HttpMethod.Post && uri.AbsolutePath.StartsWith("/api/reminders/") && uri.AbsolutePath.EndsWith("/seen"))
            {
                if (Unclosable) return Task.FromResult(new HttpResponseMessage(HttpStatusCode.ServiceUnavailable));
                Closed.Add(uri.AbsolutePath.Split('/')[3]);
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = JsonContent.Create(new { ok = true }) });
            }
            Check(request.Method == HttpMethod.Get && uri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483", "only reads");
            if (uri.AbsolutePath == Route) Interlocked.Increment(ref Reads);
            object? body = uri.AbsolutePath switch
            {
                "/api/ping" => new { app = "oracle", version = "3.8.1" },
                "/api/auth" => new { authenticated = true, local = true, pairingRequired = false },
                "/api/reminders" => new { enabled = true, version = 7, waiting = Array.Empty<object>(), shown = new[] { Reminder("c3", "Water the beans", "", false),
                    Reminder("c2", "Buy oil for the lamp", Chat, false), Reminder("c1", "Call the lighthouse keeper about the visit next week and ask whether the stairs are open again", Chat, true) } },
                Route => new { id = Chat, title = "Lighthouses", generating = JsonSerializer.Serialize(Messages[^1]).Contains("\"pending\":true"), messages = Messages.ToArray(), tools = new { web = false, screen = false } },
                _ => null
            };
            return Task.FromResult(body == null ? new HttpResponseMessage(HttpStatusCode.NotFound) : new(HttpStatusCode.OK) { Content = JsonContent.Create(body) });
        }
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
        Console.WriteLine("The open chat follows other devices and keeps the draft, the rows and the reading place.");
    }

    static async Task Exercise(string output)
    {
        var directory = Directory.CreateTempSubdirectory("oracle-other-device-");
        using var http = new Fixture();
        try
        {
            var w = new MainWindow(new Workspace(directory.FullName), 19483, http);
            void Set(string name, object? value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            T Get<T>(string name) => (T)typeof(MainWindow).GetField(name, Private)!.GetValue(w)!;
            object? Call(string name, params object?[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(w, args);
            Conversation Current() => Get<Conversation>("current");
            StackPanel[] Rows() => w.Messages.Children.OfType<StackPanel>().ToArray();
            var clock = DateTimeOffset.UtcNow;
            void Listed(bool generating = false) => Call("ApplyChatIndex", new[] { new OracleChatSummary(Chat, "Lighthouses", "", clock, false, "", generating) }, true);
            Task CatchUp() => (Task)Call("CatchUp")!;
            async Task News(bool generating = false)
            {
                clock += TimeSpan.FromSeconds(1);
                Listed(generating);
                await CatchUp();
            }
            async Task Until(Func<bool> done, string stage)
            {
                for (int i = 0; i < 300 && !done(); i++) await Task.Delay(20);
                Check(done(), stage);
            }
            var model = new ServiceModel("fixture", "Fixture", "This PC", "loaded", true, true, 32768, 32768, true, false, "");
            Set("connected", true); Set("loaded", true); Set("chatsAvailable", true); Set("projectsAvailable", true);
            Set("toolsState", new ServiceToolsState(model, [model], false, false, false, false, "", true, false));
            Listed();
            Call("OpenShared", Chat);
            await Until(() => Current().Turns.Count == 2, "open");
            w.Draft.Text = "Half a thought";
            var rows = Rows();

            // Nothing new: nothing is drawn again, and the chat is read once per change.
            int reads = http.Reads;
            await CatchUp();
            await CatchUp();
            Check(http.Reads == reads + 1 && Rows().SequenceEqual(rows), "nothing new");

            // The phone wrote and got its answer.
            http.Messages.AddRange([Fixture.Said("u2", "user", "And the harbor?"), Fixture.Said("a2", "assistant", "In the north.")]);
            await News();
            Check(Current().Turns.Count == 4 && Rows().Length == 4 && Rows().Take(2).SequenceEqual(rows) && w.Draft.Text == "Half a thought" &&
                w.Status.Text.Contains("another device"), "continued on the phone");
            Check(w.Send.IsEnabled, "the draft can be sent");

            // An answer was written again there.
            http.Messages[3] = Fixture.Said("a2", "assistant", "In the north, behind the church.");
            Call("SetStatus", "Saved in Oracle", false);
            await News();
            Check(w.Status.Text == "Saved in Oracle", "only added messages are announced");
            Check(Rows().Length == 4 && Rows().Take(2).SequenceEqual(rows) && Current().Turns[3].Text.EndsWith("church."), "an answer written again");

            // The phone asked for something that needs a yes: the question is here too, until the phone answers it.
            http.Messages.AddRange([Fixture.Said("u3", "user", "Check two plus two."), Fixture.Asking()]);
            await News(generating: true);
            await Until(() => w.PendingApproval != null, "the question from the phone");
            Check(w.ApprovalBar.Visibility == Visibility.Visible && w.Draft.Text == "Half a thought" && Get<bool>("sharedPending"), "the question can be answered here");
            int before = http.Reads;
            await CatchUp();
            Check(Get<bool>("sharedPending"), "a reply is followed once");
            http.Messages[^1] = Fixture.Said("a3", "assistant", "It is four.");
            await Until(() => !Get<bool>("sharedPending") && Current().Turns[^1] is { Partial: false, Text: "It is four." }, "the phone answered");
            Check(w.ApprovalBar.Visibility != Visibility.Visible && http.Reads > before && Rows().Length == 6 && Rows()[0] == rows[0] && w.Draft.Text == "Half a thought", "the end of the reply");

            // Behind another page nothing moves. Coming back shows the news.
            Call("ShowContent", new UserControl());
            http.Messages.RemoveRange(4, 2);
            int hidden = http.Reads;
            await News();
            Check(http.Reads == hidden && Current().Turns.Count == 6, "another page is in front");
            Call("Back");
            await Until(() => Current().Turns.Count == 4 && Rows().Length == 4, "messages deleted on the phone");

            // The place in a long text stays. Everything deleted: the start page.
            Set("follow", false);
            http.Messages.Add(Fixture.Said("u4", "user", "One more."));
            await News();
            Check(!Get<bool>("follow") && Rows().Length == 5, "the reading place is kept");
            http.Messages.Clear();
            http.Messages.Add(Fixture.Said("u9", "user", "A new start."));
            await News();
            Check(Rows().Length == 1 && Current().Turns.Count == 1, "an edited first message");
            // Reminders that came due: one at a time, over whatever is open, until each is closed.
            void Hear(int version, int unseen) => Call("Hear", new ServiceNews("", $"{version}|{unseen}", "", ""));
            void Press(Button button) => button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, button));
            Hear(7, 0);
            Check(w.ReminderBar.Visibility == Visibility.Collapsed && !Get<bool>("readingReminders"), "nothing is due");
            Hear(8, 3);
            await Until(() => w.ReminderBar.Visibility == Visibility.Visible, "a reminder is due");
            Check(w.ReminderText.Text.StartsWith("Call the lighthouse keeper") && w.ReminderDetail.Text.Contains("It was due ") && w.ReminderDetail.Text.Contains("2 more") &&
                w.ReminderDetail.Text.Contains("“Lighthouses”") && w.ReminderOpen.Visibility == Visibility.Collapsed, "the oldest first; its chat is open");
            foreach (var (width, height) in new[] { (1180, 760), (560, 700) })
            {
                var surface = (FrameworkElement)w.Content;
                surface.Measure(new Size(width, height)); surface.Arrange(new Rect(0, 0, width, height)); surface.UpdateLayout();
                var place = w.ReminderBar.TransformToAncestor(surface).TransformBounds(new Rect(w.ReminderBar.RenderSize));
                Check(place.Left >= 0 && place.Right <= width && place.Top > 40 && place.Bottom < height / 2 && w.ReminderDone.ActualWidth >= 60, "the notice fits at " + width);
                Layout.Save(surface, width, height, "reminder", output);
            }
            Press(w.ReminderDone);
            Check(w.ReminderText.Text == "Buy oil for the lamp" && w.ReminderDetail.Text.Contains("1 more"), "the next one");
            await Until(() => http.Closed.SequenceEqual(["c1"]), "closed on every device");
            Call("ShowContent", new UserControl());
            Hear(9, 2);
            await Until(() => w.ReminderOpen.Visibility == Visibility.Visible, "another page is in front");
            Set("operation", new CancellationTokenSource());
            Press(w.ReminderOpen);
            Check(w.ReminderText.Text == "Buy oil for the lamp" && http.Closed.Count == 1, "not while Oracle works here");
            Set("operation", null);
            Press(w.ReminderOpen);
            await Until(() => w.Pages.Content == null && http.Closed.Count == 2, "its chat opens");
            Check(w.ReminderText.Text == "Water the beans" && w.ReminderOpen.Visibility == Visibility.Collapsed && Current().ServiceId == Chat && w.Draft.Text == "Half a thought", "a reminder without a chat");
            http.Unclosable = true;
            Press(w.ReminderDone);
            Check(w.ReminderBar.Visibility == Visibility.Collapsed, "closed at once");
            await Until(() => Get<HashSet<string>>("closedReminders").Count == 2, "it couldn't be closed");
            Hear(10, 1);
            await Until(() => w.ReminderBar.Visibility == Visibility.Visible, "so it comes back");
            http.Closed.Add("c3"); // on the phone
            Hear(11, 0);
            await Until(() => w.ReminderBar.Visibility == Visibility.Collapsed, "closed on the phone");
            w.Draft.Clear();
            w.Close();
        }
        finally { directory.Delete(true); }
    }
}
