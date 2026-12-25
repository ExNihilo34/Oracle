using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;
using OracleWindows;

// Opening a chat from another device does not resend it. Its local reader
// follows the same verified snapshot -> live preview -> snapshot sequence.
internal static class FollowFixWorkflow
{
    const string Id = "aa11223344556677", Route = "/api/chats/" + Id;
    const BindingFlags Private = BindingFlags.NonPublic | BindingFlags.Instance;
    static readonly TimeSpan Limit = TimeSpan.FromSeconds(8);
    static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException("Reopen stream: " + message);
    }

    sealed class ReadOnlyService : HttpMessageHandler
    {
        internal readonly TaskCompletionSource FirstPreview = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Continue = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource SecondPreview = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Finish = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal int Reads, Streams, Unexpected;
        static object Assistant(string content, bool pending) => new { role = "assistant", id = "a1", content, pending };
        static string Event(object data) => "data: " + JsonSerializer.Serialize(data) + "\n\n";

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            if (request.Method != HttpMethod.Get || request.Content != null || uri.Host != "127.0.0.1" || uri.Port != 19483 ||
                uri.PathAndQuery is not (Route or Route + "/stream"))
            {
                Unexpected++;
                throw new Exception("Reopening must not send, approve or alter a chat.");
            }
            if (uri.PathAndQuery == Route)
            {
                int read = ++Reads;
                if (read == 2)
                {
                    FirstPreview.TrySetResult();
                    await Continue.Task.WaitAsync(Limit, token);
                }
                else if (read == 3)
                {
                    SecondPreview.TrySetResult();
                    await Finish.Task.WaitAsync(Limit, token);
                }
                var text = read switch { 1 => "At", 2 => "At the", _ => "At the coast." };
                return new HttpResponseMessage(HttpStatusCode.OK)
                {
                    Content = JsonContent.Create(new
                    {
                        id = Id, title = "A trip", generating = read < 3,
                        messages = new object[] { new { id = "u1", role = "user", content = "Where?" }, Assistant(text, read < 3) }
                    })
                };
            }
            Check(++Streams == Reads && Streams <= 2, "stream follows the current read only");
            string before = Streams == 1 ? "At" : "At the";
            var events = Event(new { type = "snapshot", messageId = "a1", message = Assistant(before, true) }) +
                Event(new { type = "delta", messageId = "a1", content = Streams == 1 ? " the" : " coast" }) +
                (Streams == 1 ? Event(new { type = "step", messageId = "a1", step = new { status = "done" } }) :
                    Event(new { type = "done", messageId = "a1", message = Assistant("Unverified ending.", false) }));
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(events, Encoding.UTF8, "text/event-stream")
            };
        }
    }

    internal static void Run()
    {
        Check(Application.Current is App { LayoutOnly: true }, "isolated application required");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(); }
            catch (Exception ex) { failure = ex; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw new Exception("Reopened stream test failed", failure);
    }

    static async Task Exercise()
    {
        var directory = Directory.CreateTempSubdirectory("oracle-follow-");
        using var service = new ReadOnlyService();
        var w = new MainWindow(new Workspace(directory.FullName), 19483, service, allowStreamTest: true);
        try
        {
            void Set(string name, object value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
            void Call(string name, params object[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(w, args);
            Conversation Current() => (Conversation)typeof(MainWindow).GetField("current", Private)!.GetValue(w)!;
            Set("connected", true);
            Set("loaded", true);
            Set("summaries", new OracleChatSummary[] { new(Id, "A trip", "", DateTimeOffset.UtcNow, false, "", true) });
            Call("IndexChats");
            Call("OpenShared", Id);
            await service.FirstPreview.Task.WaitAsync(Limit);
            var row = (StackPanel)w.Messages.Children[^1];
            var text = (MainWindow.LiveReply)((StackPanel)row.Children[0]).Children[0];
            Check(service.Streams == 1 && text.Shown == "At the" && Current().Turns[^1].Text == text.Shown,
                "preview from a reopened conversation");
            w.Draft.Text = "My next question";
            service.Continue.TrySetResult();
            await service.SecondPreview.Task.WaitAsync(Limit);
            Check(service.Streams == 2 && w.Messages.Children[^1] == row && text.Shown == "At the coast" &&
                w.Draft.Text == "My next question" && w.Send.IsEnabled, "live continuation after a step, and the next message can wait its turn");
            service.Finish.TrySetResult();
            for (int n = 0; n < 200 && Current().Generating; n++) await Task.Delay(15);
            Check(!Current().Generating && Current().Turns[^1].Text == "At the coast." &&
                w.Draft.Text == "My next question" && w.Send.IsEnabled && service.Reads == 3 && service.Unexpected == 0,
                "authoritative ending without resubmission or draft loss");
            Console.WriteLine("Reopened reply streamed through a tool step without sending or replacing a draft.");
        }
        finally
        {
            service.Continue.TrySetResult();
            service.Finish.TrySetResult();
            w.Draft.Clear();
            w.Close();
            directory.Delete();
        }
    }
}
