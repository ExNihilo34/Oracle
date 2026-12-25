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
        internal static object Said(string id, string role, string content) => new { id, role, content };
        internal static object Asking() => new { id = "a3", role = "assistant", content = "I can check that.", pending = true, steps = new[] { new
        {
            id = "s1", kind = "code", status = "waiting", tool = "run_python", askId = Ask, ask = "Run this program on the PC?", askOnce = true, detail = "print(2+2)", code = "print(2+2)"
        } } };
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            Check(request.Method == HttpMethod.Get && uri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483", "only reads");
            if (uri.AbsolutePath == Route) Interlocked.Increment(ref Reads);
            object? body = uri.AbsolutePath switch
            {
                "/api/ping" => new { app = "oracle", version = "3.8.1" },
                "/api/auth" => new { authenticated = true, local = true, pairingRequired = false },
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
            try { await Exercise(); }
            catch (Exception error) { failure = error; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Throw(failure);
        Console.WriteLine("The open chat follows other devices and keeps the draft, the rows and the reading place.");
    }

    static async Task Exercise()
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
            w.Draft.Clear();
            w.Close();
        }
        finally { directory.Delete(true); }
    }
}
