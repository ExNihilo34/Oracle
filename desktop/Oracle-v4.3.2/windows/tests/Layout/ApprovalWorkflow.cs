using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Reflection;
using System.Text.Json;
using System.Windows;
using System.Windows.Threading;
using OracleWindows;

internal static class ApprovalWorkflow
{
    const string Chat = "abcde123456789ab", Route = "/api/chats/" + Chat, Ask = "0011223344556677";
    const string Question = "Check two plus two with Python.", Draft = "Can you explain the result?";
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    static readonly TimeSpan Timeout = TimeSpan.FromSeconds(8);

    static void Check(bool ok, string stage)
    {
        if (!ok) throw new InvalidOperationException("Tool approval failed at " + stage);
    }

    // No inner handler, real tool execution or window input. The answer and the reply
    // are held separately so repeated clicks race an in-flight decision deterministically.
    sealed class Fixture(bool allow) : HttpMessageHandler
    {
        internal readonly TaskCompletionSource Polled = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource AnswerStarted = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource ReleaseAnswer = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource ReleaseReply = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal int Submitted, Answers, Reads, HoldPing, Stops, FailPing;
        internal readonly TaskCompletionSource BeforeDecision = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource StopStarted = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource ReleaseStop = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal string Final => allow ? "The answer is four." : "I skipped the calculation.";
        static HttpResponseMessage Json(object value) => new(HttpStatusCode.OK) { Content = JsonContent.Create(value) };

        HttpResponseMessage Snapshot(bool pending)
        {
            var messages = new List<object>();
            if (Submitted > 0)
            {
                messages.Add(new { id = "u1", role = "user", content = Question });
                messages.Add(new
                {
                    id = "a1", role = "assistant", pending, content = pending ? "I can check that." : Final,
                    steps = pending ? new object[] { new
                    {
                        id = "s1", kind = "code", status = "waiting", tool = "run_python", askId = Ask,
                        ask = "Run this program on the PC?", askOnce = true, detail = "print(2+2)", code = "print(2+2)"
                    } } : Array.Empty<object>()
                });
            }
            return Json(new { id = Chat, title = "Simple arithmetic", generating = pending, messages,
                tools = new { web = false, screen = false } });
        }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            Check(uri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483" && uri.Query.Length == 0,
                "isolated fixture origin");
            if (request.Method == HttpMethod.Get) switch (uri.AbsolutePath)
            {
                case "/api/ping":
                    if (Interlocked.Exchange(ref FailPing, 0) == 1) throw new HttpRequestException("Offline");
                    if (Interlocked.Exchange(ref HoldPing, 0) == 1)
                    {
                        BeforeDecision.TrySetResult();
                        await Task.Delay(Timeout, token);
                        throw new Exception("Stop missed the approval check.");
                    }
                    return Json(new { app = "oracle", version = "3.6.0" });
                case "/api/auth": return Json(new { authenticated = true, local = true, pairingRequired = false });
                case "/api/projects": return Json(Array.Empty<object>());
                case "/api/chats": return Json(new[] { new { id = Chat, title = "Simple arithmetic" } });
                case "/api/models": return Json(new { current = "fixture", models = new[] { new
                    { id = "fixture", name = "Fixture", source = "folder", state = "loaded", usable = true,
                        vision = true, tools = true, contextMax = 32768, pooled = false } } });
                case "/api/web/status": return Json(new { enabled = false });
                case "/api/status": return Json(new { model = new { id = "fixture", state = "loaded", contextSize = 32768 },
                    screen = new { active = false, enabled = false, @checked = false, available = "" },
                    reach = new { screens = new { }, running = new { } } });
                case Route:
                    if (Submitted == 0) return Snapshot(false);
                    if (Answers == 0)
                    {
                        if (Interlocked.Increment(ref Reads) >= 2) Polled.TrySetResult();
                        return Snapshot(true);
                    }
                    await ReleaseReply.Task.WaitAsync(Timeout, token);
                    return Snapshot(false);
            }
            Check(request.Method == HttpMethod.Post, "unexpected write");
            using var doc = JsonDocument.Parse(await request.Content!.ReadAsByteArrayAsync(token));
            var body = doc.RootElement;
            if (uri.AbsolutePath == Route + "/send")
            {
                Check(Interlocked.Increment(ref Submitted) == 1 && body.GetProperty("content").GetString() == Question,
                    "one original submission");
                return Json(new { message = new { id = "u1", role = "user" }, assistantId = "a1" });
            }
            if (uri.AbsolutePath == Route + "/stop")
            {
                Interlocked.Increment(ref Stops);
                StopStarted.TrySetResult();
                await ReleaseStop.Task.WaitAsync(Timeout, token);
                return Json(new { ok = true });
            }
            Check(Interlocked.Increment(ref Answers) == 1 && uri.AbsolutePath == Route + "/steps/s1/answer" &&
                body.EnumerateObject().Count() == 2 && body.GetProperty("askId").GetString() == Ask &&
                body.GetProperty("answer").GetString() == (allow ? "allow" : "deny"), "one exact decision");
            AnswerStarted.TrySetResult();
            await ReleaseAnswer.Task.WaitAsync(Timeout, token);
            return Json(new { ok = true });
        }
    }

    internal static void Run(string? output)
    {
        Check(Application.Current is App { LayoutOnly: true }, "offscreen application required");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try
            {
                await Exercise(true, output);
                await Exercise(false, null);
                await Reopen();
                await Exercise(true, null, stop: true);
            }
            catch (Exception error) { failure = error; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw failure;
    }

    static void Draw(MainWindow w, int width, int height, string? output)
    {
        var surface = (FrameworkElement)w.Content;
        surface.Measure(new Size(width, height));
        surface.Arrange(new Rect(0, 0, width, height));
        surface.UpdateLayout();
        var review = w.ReviewRequest;
        var p = review.TranslatePoint(new Point(), surface);
        Check(!w.IsVisible && !w.IsLoaded && w.ApprovalBar.Visibility == Visibility.Visible &&
            review.Visibility == Visibility.Visible && review.IsEnabled && review.ActualWidth >= 35 && review.ActualHeight >= 12 &&
            p.X >= 0 && p.Y >= 0 && p.X + review.ActualWidth <= width + 1 && p.Y + review.ActualHeight <= height + 1,
            "review action fits offscreen layout at width " + width);
        Layout.Save(surface, width, height, "approval-inline", output);
    }

    static async Task Reopen()
    {
        var directory = Directory.CreateTempSubdirectory("oracle-reopen-approval-");
        using var http = new Fixture(false) { Submitted = 1 };
        try
        {
            var w = new MainWindow(new Workspace(directory.FullName), 19483, http);
            void Set(string name, object value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            void Call(string name, params object[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(w, args);
            Set("loaded", true);
            Set("connected", true);
            Set("summaries", new OracleChatSummary[] { new(Chat, "Simple arithmetic", "", DateTimeOffset.UtcNow, false, "") });
            Call("IndexChats");
            Call("OpenShared", Chat);
            for (int i = 0; i < 150 && w.PendingApproval == null; i++) await Task.Delay(20);
            var prompt = w.PendingApproval ?? throw new Exception("Waiting step missing from reopened chat.");
            w.Draft.Text = Draft;
            Check(!w.Send.IsEnabled && w.ReviewRequest.IsEnabled && http.Answers == 0, "reopened chat cannot send over a tool request");
            http.ReleaseAnswer.TrySetResult();
            await w.DecideApproval(prompt, false).WaitAsync(Timeout);
            http.ReleaseReply.TrySetResult();
            for (int i = 0; i < 250 && w.PendingApproval != null; i++) await Task.Delay(20);
            Check(http.Submitted == 1 && http.Answers == 1 && w.PendingApproval == null &&
                w.ApprovalBar.Visibility == Visibility.Collapsed && w.Draft.Text == Draft && w.Send.IsEnabled,
                "reopened chat receives final answer and keeps next draft");
            w.Draft.Clear();
            w.Close();
            Console.WriteLine("Reopened tool question resolved without replay or draft loss.");
        }
        finally { directory.Delete(); }
    }

    static async Task Exercise(bool allow, string? output, bool stop = false)
    {
        var directory = Directory.CreateTempSubdirectory("oracle-approval-");
        using var http = new Fixture(allow);
        try
        {
            var w = new MainWindow(new Workspace(directory.FullName), 19483, http);
            void Set(string name, object value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            CancellationTokenSource? Operation() =>
                (CancellationTokenSource?)typeof(MainWindow).GetField("operation", Private)!.GetValue(w);
            var model = new ServiceModel("fixture", "Fixture", "This PC", "loaded", true, true, 32768, 32768, true, false, "");
            Set("connected", true);
            Set("loaded", true);
            Set("toolsState", new ServiceToolsState(model, [model], false, false, false, false, "", true, false));
            var chat = new Conversation { ServiceId = Chat, Title = "Simple arithmetic", Search = false };
            typeof(MainWindow).GetMethod("OpenConversation", Private)!.Invoke(w, [chat]);
            Check(w.PendingApproval == null && w.ApprovalBar.Visibility != Visibility.Visible, "initially hidden");
            w.Draft.Text = Question;
            var send = w.Ask(false);
            await Task.WhenAny(http.Polled.Task, send).WaitAsync(Timeout);
            var active = Operation();
            var expected = w.PendingApproval ?? throw new Exception("No pending request on the second poll.");
            Check(!send.IsCompleted && active != null && http.Answers == 0 && expected is
                { ChatId: Chat, MessageId: "a1", StepId: "s1", AskId: Ask, CanAllow: true }, "waiting for explicit review");
            Check(w.Draft.Text == "" && !w.Draft.IsReadOnly, "next draft available");
            w.Draft.Text = Draft;
            Draw(w, 1280, 820, output);
            Draw(w, 488, 610, output);
            await w.DecideApproval(expected with { AskId = "1122334455667788" }, allow).WaitAsync(Timeout);
            Check(http.Answers == 0 && w.PendingApproval == expected, "stale dialog cannot answer a different request");

            if (stop)
            {
                http.HoldPing = 1;
                var interrupted = w.DecideApproval(expected, true);
                await http.BeforeDecision.Task.WaitAsync(Timeout);
                typeof(MainWindow).GetMethod("StopOperation", Private)!.Invoke(w, null);
                await http.StopStarted.Task.WaitAsync(Timeout);
                await interrupted.WaitAsync(TimeSpan.FromSeconds(2));
                Check(http.Answers == 0 && http.Stops == 1 && w.PendingApproval == null &&
                    w.ApprovalBar.Visibility == Visibility.Collapsed, "stop cancels approval before the stop response");
                http.ReleaseStop.TrySetResult();
                await send.WaitAsync(Timeout);
                Check(http.Answers == 0 && http.Stops == 1 && w.Draft.Text == Draft, "no permission after stop");
                w.Draft.Clear();
                w.Close();
                Console.WriteLine("Stop interrupted a delayed permission check before any approval was sent.");
                return;
            }
            if (!allow)
            {
                http.FailPing = 1;
                await w.DecideApproval(expected, true).WaitAsync(Timeout);
                Check(http.Answers == 0, "no decision after a failed identity check");
                for (int i = 0; i < 150 && w.PendingApproval == null; i++) await Task.Delay(20);
                Check(w.PendingApproval == expected && w.ReviewRequest.IsEnabled && http.Answers == 0,
                    "failed identity check permits a new review only after another read");
            }
            var decision = w.DecideApproval(expected, allow);
            await Task.WhenAny(http.AnswerStarted.Task, decision).WaitAsync(Timeout);
            Check(http.AnswerStarted.Task.IsCompleted && !decision.IsCompleted, "answer held in flight");
            var duplicate = w.DecideApproval(expected, !allow);
            http.ReleaseAnswer.TrySetResult();
            await Task.WhenAll(decision, duplicate).WaitAsync(Timeout);
            Check(http.Answers == 1 && !send.IsCompleted && Operation() == active && !active!.IsCancellationRequested &&
                w.Send.IsEnabled && w.Draft.Text == Draft && !w.Draft.IsReadOnly, "one decision preserves the active send and draft");

            http.ReleaseReply.TrySetResult();
            await send.WaitAsync(Timeout);
            Check(w.PendingApproval == null && w.ApprovalBar.Visibility != Visibility.Visible &&
                Operation() == null && chat.Turns.Count == 2 && !chat.Turns[^1].Partial &&
                chat.Turns[^1].Text == http.Final && w.Draft.Text == Draft, "completion clears the request only");
            await w.DecideApproval(expected, !allow).WaitAsync(Timeout);
            Check(http.Submitted == 1 && http.Answers == 1 && w.Draft.Text == Draft, "inactive request cannot be replayed");
            w.Draft.Clear();
            w.Close();
            Console.WriteLine("Inline tool approval passed. Allowed = " + allow);
        }
        finally
        {
            http.ReleaseAnswer.TrySetResult();
            http.ReleaseReply.TrySetResult();
            foreach (var file in directory.GetFiles()) file.Delete();
            directory.Delete();
        }
    }
}
