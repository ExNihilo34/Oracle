using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;
using OracleWindows;

internal static class DirectFixLayout
{
    static void Check(bool ok, string detail)
    {
        if (!ok) throw new Exception("Direct reply workflow failed: " + detail);
    }
    static string Event(string piece) => "data: " +
        JsonSerializer.Serialize(new { choices = new[] { new { delta = new { content = piece } } } }) + "\n\n";

    sealed class ThinkingStream() : MemoryStream(Encoding.UTF8.GetBytes(
        "data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"private thought\"}}]}\n\n"))
    {
        internal readonly TaskCompletionSource Release = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            if (Position < Length) return await base.ReadAsync(buffer, token).ConfigureAwait(false);
            await Release.Task.WaitAsync(token);
            return 0;
        }
    }
    sealed class Fixture : HttpMessageHandler
    {
        internal int Posts;
        internal readonly ThinkingStream Thinking = new();
        internal readonly string Partial = new('z', 200);
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage req, CancellationToken token)
        {
            if (req.RequestUri!.AbsolutePath == "/v1/models")
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
                { Content = new StringContent("""{"data":[{"id":"fixture"}]}""", Encoding.UTF8, "application/json") });
            Check(req.Method == HttpMethod.Post && req.RequestUri!.AbsolutePath == "/v1/chat/completions", "only local fixture requests");
            Stream stream = ++Posts switch
            {
                1 => new MemoryStream(Encoding.UTF8.GetBytes(Event(Partial))),
                2 => Thinking,
                3 => new MemoryStream(Encoding.UTF8.GetBytes(Event("Replacement.") + "data: [DONE]\n\n")),
                _ => throw new Exception("Duplicate direct submission")
            };
            var content = new StreamContent(stream);
            content.Headers.ContentType = new MediaTypeHeaderValue("text/event-stream");
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = content });
        }
    }
    static bool HasText(DependencyObject view, string text)
    {
        if (view is TextBox box && box.Text.Contains(text) || view is TextBlock line && line.Text.Contains(text)) return true;
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(view); ++i)
            if (HasText(VisualTreeHelper.GetChild(view, i), text)) return true;
        return false;
    }
    static async Task Exercise()
    {
        var dir = Directory.CreateTempSubdirectory("oracle-direct-");
        try
        {
            const BindingFlags hidden = BindingFlags.NonPublic | BindingFlags.Instance;
            var db = new Workspace(dir.FullName);
            var window = new MainWindow(db);
            using var server = new Fixture();
            using var gateway = new Gateway(8080, false, server);
            using var child = (LocalServer)typeof(MainWindow).GetField("owned", hidden)!.GetValue(window)!;
            typeof(MainWindow).GetField("loaded", hidden)!.SetValue(window, true);
            typeof(MainWindow).GetMethod("ChangeApi", hidden)!.Invoke(window, [gateway]);
            window.Models.ItemsSource = new Model[] { new("fixture", "Test model") };
            window.Models.SelectedIndex = 0;
            var chat = new Conversation { Search = false };
            typeof(MainWindow).GetMethod("OpenConversation", hidden)!.Invoke(window, [chat]);
            window.Web.IsChecked = false;
            window.Draft.Text = "Please reply.";
            await window.Ask(false).WaitAsync(TimeSpan.FromSeconds(12));
            var saved = new Workspace(dir.FullName).History().Single().Turns.Last();
            Check(saved.Partial && saved.Text == server.Partial && saved.Reason.Length > 0 && saved.Reason != "Stopped.", "partial text and reason survive a fresh load");
            window.Draft.Text = "Keep my draft.";
            var retry = window.Ask(true);
            try
            {
                for (int i = 0; i < 100 && !retry.IsCompleted && !HasText(window.Messages, "Thinking…"); i++) await Task.Delay(30);
                Check(HasText(window.Messages, "Thinking…") && !HasText(window.Messages, "private thought"), "elapsed thinking only");
                Check(chat.Turns.Last().Text == saved.Text && db.History().Single().Turns.Last().Text == server.Partial, "retry keeps prior answer while waiting");
            }
            finally { server.Thinking.Release.TrySetResult(); }
            await retry.WaitAsync(TimeSpan.FromSeconds(12));
            Check(chat.Turns.Last().Text == server.Partial && window.Draft.Text == "Keep my draft.", "retry without text preserves answer and draft");
            await window.Ask(true).WaitAsync(TimeSpan.FromSeconds(12));
            Check(server.Posts == 3 && db.History().Single().Turns is [_, { Text: "Replacement.", Partial: false }], "successful retry replaces the earlier partial once");
            Check(!window.IsLoaded && !window.IsVisible, "offscreen only");
        }
        finally
        {
            foreach (var file in dir.GetFiles()) file.Delete();
            dir.Delete();
        }
    }

    internal static void Run()
    {
        Check(Application.Current is App { LayoutOnly: true }, "isolated host");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(); }
            catch (Exception e) { failure = e; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(failure).Throw();
        Console.WriteLine("Direct disconnect saving, retry, draft retention and private thinking passed.");
    }
}
