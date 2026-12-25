using System.ComponentModel;
using System.Diagnostics;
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

// Exercise the real WPF send/retry/stop handlers and storage with an in-memory
// transport. No Window.Show, user profile, engine process or listening socket.
internal static class ConversationChecks
{
    const string ModelId = "oracle-local";
    const string Prompt = "Which fruit is yellow?";
    const string Answer = "A ripe banana is yellow.";
    const string Draft = "An unsent edit kept in the composer.";
    const string Progress = "Streaming a partial answer for an interrupted conversation. More text would normally follow here.";
    static readonly TimeSpan Limit = TimeSpan.FromSeconds(8);
    static int checks;
    static void Check(bool ok, string name)
    {
        if (!ok) throw new Exception("Conversation lifecycle failed: " + name);
        checks++;
    }
    static void Blocked(Action action, string name)
    {
        try { action(); } catch (Notice) { checks++; return; }
        throw new Exception("Missing temporary chat guard: " + name);
    }
    static string Event(string content, string? finish) => "data: " + JsonSerializer.Serialize(
        new { model = ModelId, choices = new[] { new { index = 0, delta = new { content }, finish_reason = finish } } }) + "\r\n\r\n";

    // Supply one real event, then block on the HTTP body's cancellation token.
    sealed class HeldReply() : MemoryStream(Encoding.UTF8.GetBytes(Event(Progress, null)))
    {
        internal readonly TaskCompletionSource Waiting = new(TaskCreationOptions.RunContinuationsAsynchronously);
        internal readonly TaskCompletionSource Cancelled = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken token = default)
        {
            if (Position < Length) return await base.ReadAsync(buffer, token).ConfigureAwait(false);
            Waiting.TrySetResult();
            try { await Task.Delay(Timeout.Infinite, token).ConfigureAwait(false); }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { Cancelled.TrySetResult(); throw; }
            return 0;
        }
    }
    sealed class FakeServer : HttpMessageHandler
    {
        internal bool Available = true, Fail, Disposed;
        internal int Gets, Posts;
        internal string? Violation;
        internal string Text = Answer, Finish = "stop";
        internal string[] LastMessages = [];
        internal HeldReply? Stream;
        protected override void Dispose(bool disposing) { Disposed = true; base.Dispose(disposing); }
        HttpResponseMessage FailClosed(string reason)
        {
            Violation = reason;
            return new(HttpStatusCode.Forbidden);
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (request.RequestUri is not { Scheme: "http", Host: "127.0.0.1", Port: 8080 } url ||
                url.Query != "" || request.Headers.Authorization != null) return FailClosed("nonlocal request or credentials");
            if (request.Method == HttpMethod.Get && url.AbsolutePath == "/v1/models" && request.Content == null)
            {
                Gets++;
                return new(HttpStatusCode.OK)
                {
                    Content = new StringContent(
                    Available ? """{"data":[{"id":"oracle-local","name":"Fixture"}]}""" : """{"data":[{"id":"other"}]}""",
                    Encoding.UTF8, "application/json")
                };
            }
            if (request.Method != HttpMethod.Post || url.AbsolutePath != "/v1/chat/completions" || request.Content == null)
                return FailClosed("unexpected route");
            Posts++;
            using var json = JsonDocument.Parse(await request.Content.ReadAsByteArrayAsync(token).ConfigureAwait(false));
            var body = json.RootElement;
            if (!Available || body.GetProperty("model").GetString() != ModelId || body.TryGetProperty("oracle_helpers", out _))
                return FailClosed("unavailable or unapproved model");
            var messages = body.GetProperty("messages").EnumerateArray().ToArray();
            // Only the fixed words about what a direct chat can't do, first. Never search context.
            if (messages[0].GetProperty("role").GetString() != "system" || messages[0].GetProperty("content").GetString() != Gateway.NoTools ||
                messages.Count(m => m.GetProperty("role").GetString() == "system") != 1) return FailClosed("unexpected search context");
            LastMessages = messages.Skip(1).Select(m => m.GetProperty("content").GetString()!).ToArray();
            if (LastMessages.Contains(Draft)) return FailClosed("unsent draft in request");
            if (Fail) return new(HttpStatusCode.BadGateway);
            if (Stream != null)
            {
                var content = new StreamContent(Stream);
                content.Headers.ContentType = new MediaTypeHeaderValue("text/event-stream");
                return new(HttpStatusCode.OK) { Content = content };
            }
            var contentText = ": ping\r\n\r\ndata: {\"choices\":[{\"delta\":{\"reasoning_content\":\"omitted\"}}]}\n\n" +
                Event(Text, Finish) + "data: [DONE]\n\n";
            return new(HttpStatusCode.OK) { Content = new StringContent(contentText, Encoding.UTF8, "text/event-stream") };
        }
    }
    sealed class Fixture : IDisposable
    {
        const BindingFlags Hidden = BindingFlags.Instance | BindingFlags.NonPublic;
        internal readonly MainWindow Window;
        internal readonly Workspace Db;
        internal readonly FakeServer Server = new();
        readonly Gateway api;
        internal Fixture(string root)
        {
            Db = new Workspace(root);
            Window = new MainWindow(Db);
            api = new Gateway(8080, false, Server);
            Set("loaded", true);
            Set("options", new Options(SearchDefault: true, Model: ModelId));
            Call("ChangeApi", api);
            var saved = Db.History();
            Field<List<Conversation>>("history").AddRange(saved);
            Call("OpenConversation", saved.SingleOrDefault() ?? new Conversation());
            Window.Surface.Measure(new Size(1280, 820));
            Window.Surface.Arrange(new Rect(0, 0, 1280, 820));
            Window.Surface.UpdateLayout();
            Check(!Window.IsVisible && !Window.IsLoaded, "window stays offscreen");
        }
        T Field<T>(string name) => (T)typeof(MainWindow).GetField(name, Hidden)!.GetValue(Window)!;
        void Set(string name, object? value) => typeof(MainWindow).GetField(name, Hidden)!.SetValue(Window, value);
        internal object? Call(string name, params object?[] args) => typeof(MainWindow).GetMethod(name, Hidden)!.Invoke(Window, args);
        internal Conversation Chat => Field<Conversation>("current");
        internal async Task Refresh()
        {
            // Simulate an existing GGUF session only for the inventory pass. This
            // takes the handler-based /v1/models path without checking real ports.
            Set("session", new LocalModel("Fixture.gguf", 1024, null));
            try { await ((Task)Call("ReadModels")!).WaitAsync(Limit); }
            finally { Set("session", null); }
        }
        internal async Task Ask(bool retry = false)
        {
            Check(Window.Web.IsChecked == false, "no public search or review dialog");
            await Window.Ask(retry).WaitAsync(Limit);
            Check(Server.Violation == null && !Window.Draft.IsReadOnly && Window.Models.IsEnabled,
                "safe request and controls restored");
        }
        public void Dispose()
        {
            Field<CancellationTokenSource?>("operation")?.Cancel();
            api.Dispose();
            Field<LocalServer>("owned").Dispose();
        }
    }
    static bool HasPartialText(DependencyObject root)
    {
        if (root is TextBox box && box.Text.StartsWith("Streaming", StringComparison.Ordinal)) return true;
        for (int i = 0; i < VisualTreeHelper.GetChildrenCount(root); i++)
            if (HasPartialText(VisualTreeHelper.GetChild(root, i))) return true;
        return false;
    }
    static async Task Temporary(string path)
    {
        using var f = new Fixture(path);
        var w = f.Window;
        Check(w.Web.IsChecked == true && w.TempAction.IsEnabled, "saved chats start with normal search preferences");
        w.TempAction.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, w.TempAction));
        Check(f.Chat.Temporary && f.Chat.Search == false && w.Web.IsChecked == false, "temporary chat starts with web search off");
        w.Models.ItemsSource = new Model[] { new(ModelId, "Fixture"), new("alternate", "Other model") };
        w.Models.SelectedIndex = 1;
        Check(w.Models.SelectedItem is Model { Id: "alternate" } && !f.Db.Configured, "temporary selection never writes settings");
        w.TempAction.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, w.TempAction));
        Check(!f.Chat.Temporary && w.Models.SelectedItem is Model { Id: ModelId } && w.Web.IsChecked == true,
            "leaving temporary chat restores saved model and web preference");
        w.TempAction.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, w.TempAction));
        Check(f.Chat.Temporary && w.Web.IsChecked == false, "web stays off in a new temporary chat");
        await f.Refresh();
        Check(w.Models.SelectedItem is Model { Id: ModelId }, "temporary model ready");
        w.Draft.Text = Prompt;
        await f.Ask();
        Check(f.Chat.Turns.Count == 2 && f.Chat.Turns[1].Text == Answer && f.Server.LastMessages.SequenceEqual([Prompt]),
            "temporary message and streamed answer");
        w.Draft.Text = Draft;
        f.Server.Text = "A lemon can also be yellow.";
        await f.Ask(true);
        Check(f.Chat.Turns.Count == 2 && f.Chat.Turns[1].Text == f.Server.Text && w.Draft.Text == Draft &&
            f.Server.Posts == 2 && f.Server.LastMessages.SequenceEqual([Prompt]), "temporary retry replaces only the reply");
        var temp = f.Chat;
        Check(w.Pin.Visibility == Visibility.Collapsed && w.Rename.Visibility == Visibility.Collapsed, "no pin or rename in temporary chat");
        f.Call("PinChat", null, null);
        f.Call("ToggleArchive");
        f.Call("Branch", 0);
        Check(ReferenceEquals(f.Chat, temp) && !temp.Archived && !temp.Pinned, "temporary chat mutation guards");
        Blocked(() => f.Db.Save(temp), "save");
        Blocked(() => ConversationTools.Branch(temp, 0), "branch");
        // Test the export guard directly, never open the native file picker.
        Blocked(() => ConversationTools.Transcript(temp), "export");
        Check(w.History.Items.Count == 0 && f.Db.History().Count == 0 && !Directory.EnumerateFiles(path).Any(),
            "temporary messages, draft and model choice stay out of native storage");
    }
    static async Task Ordinary(string path)
    {
        Guid id;
        using (var f = new Fixture(path))
        {
            var w = f.Window;
            var server = f.Server;
            await f.Refresh();
            w.Web.IsChecked = false;
            int reads = server.Gets;
            w.Draft.Text = "authorization:";
            await f.Ask();
            Check(server.Gets == reads && server.Posts == 0 && f.Db.History().Count == 0, "sensitive marker blocked before storage and HTTP");
            w.Draft.Text = Prompt;
            await f.Ask();
            id = f.Chat.Id;
            Check(server.Posts == 1 && f.Chat.Search == false && f.Chat.Turns.Count == 2 &&
                f.Chat.Turns[1].Text == Answer && w.Draft.Text == "" && w.History.Items.Count == 1,
                "ordinary chat saved with search disabled and private reasoning excluded");
            string file = Path.Combine(path, id.ToString("N") + ".json");
            var before = File.ReadAllBytes(file);
            var original = f.Chat.Turns.ToArray();
            w.Draft.Text = Draft;
            server.Fail = true;
            await f.Ask(true);
            Check(server.Posts == 2 && server.LastMessages.SequenceEqual([Prompt]) && f.Chat.Turns.SequenceEqual(original) &&
                w.Draft.Text == Draft && File.ReadAllBytes(file).SequenceEqual(before), "failed retry preserves answer, draft and saved file");
            server.Fail = false;
            server.Available = false;
            reads = server.Gets;
            await f.Ask(true);
            Check(server.Gets > reads && server.Posts == 2 && f.Chat.Turns.SequenceEqual(original) && w.Draft.Text == Draft &&
                File.ReadAllBytes(file).SequenceEqual(before), "model disappearing at retry never forwards history to its replacement");
            await f.Refresh();
            Check(w.Models.SelectedItem == null && !w.Send.IsEnabled && w.Draft.Text == Draft, "refresh drops the missing model and preserves the draft");
            server.Available = true;
            await f.Refresh();
            Check(w.Models.SelectedItem is Model { Id: ModelId } && w.Send.IsEnabled, "exact model returns");
            w.Draft.Text = "What about lemons?";
            using var stream = new HeldReply();
            server.Stream = stream;
            Check(w.Web.IsChecked == false, "web opt-out preserved before streaming");
            var send = w.Ask(false);
            await stream.Waiting.Task.WaitAsync(Limit);
            var timer = Stopwatch.StartNew();
            while (!HasPartialText(w.Messages) && timer.Elapsed < Limit && !send.IsCompleted) await Task.Delay(15);
            Check(HasPartialText(w.Messages) && w.Send.IsEnabled && !w.Models.IsEnabled && !w.Draft.IsReadOnly &&
                !w.Plus.IsEnabled && !w.Web.IsEnabled && w.Working.Visibility == Visibility.Visible,
                "live answer leaves the next draft writable while locking attachments, search and model choice");
            w.Draft.Text = Draft;
            await w.Ask(false);
            Check(server.Posts == 3 && server.Violation == null && w.Draft.Text == Draft &&
                !File.ReadAllText(file).Contains(Draft), "draft typed during an answer is not queued, sent or persisted");
            w.Send.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, w.Send));
            await Task.WhenAll(send, stream.Cancelled.Task).WaitAsync(Limit);
            Check(server.Posts == 3 && f.Chat.Turns.Count == 4 && f.Chat.Turns[3] is { Partial: true, Role: "assistant" } stopped &&
                stopped.Text.Length > 0 && Progress.StartsWith(stopped.Text, StringComparison.Ordinal) &&
                !w.Draft.IsReadOnly && w.Models.IsEnabled && server.Violation == null,
                "Stop cancels the HTTP read and saves only the displayed partial reply");
            Check(w.Draft.Text == Draft && f.Chat.Draft == Draft && w.Working.Visibility == Visibility.Collapsed &&
                !File.ReadAllText(file).Contains(Draft), "stopping preserves the unsent draft only in memory");
            w.Draft.Clear();
            Check(w.Draft.Text.Length == 0 && f.Chat.Draft == "" && !f.Chat.Temporary, "no pending close confirmation");
            var closing = new CancelEventArgs();
            f.Call("ClosingApp", w, closing);
            Check(!closing.Cancel && server.Disposed, "clean close disposes the active gateway");
        }
        using (var reopened = new Fixture(path))
        {
            Check(reopened.Chat.Id == id && reopened.Chat is { Search: false, Draft: "", Temporary: false } &&
                reopened.Chat.Turns.Count == 4 && reopened.Chat.Turns[1].Text == Answer && reopened.Chat.Turns[3].Partial &&
                reopened.Window.Web.IsChecked == false && reopened.Window.History.Items.Count == 1 &&
                reopened.Server.Gets == 0 && reopened.Server.Posts == 0, "reopen saved chat without resending");
            await reopened.Refresh();
            reopened.Server.Finish = "length";
            reopened.Server.Text = "A short replacement";
            await reopened.Ask(true);
            Check(reopened.Chat.Turns.Count == 4 && reopened.Db.History().Single().Turns[^1] is { Partial: false, Truncated: true },
                "retry distinguishes reply limit from manual cancellation");
            reopened.Server.Available = false;
            int gets = reopened.Server.Gets, posts = reopened.Server.Posts;
            reopened.Window.Draft.Text = "Do not forward to another model.";
            await reopened.Ask();
            Check(reopened.Server.Gets > gets && reopened.Server.Posts == posts &&
                reopened.Chat.Turns.Count(t => t.Role == "assistant") == 2, "missing model blocks a new message before transmission");
        }
    }
    static async Task Exercise()
    {
        var root = Directory.CreateTempSubdirectory("oracle-conversation-checks-");
        try
        {
            await Temporary(root.FullName);
            await Ordinary(root.FullName);
            Console.WriteLine($"Passed {checks} in-memory WPF conversation checks, including live cancellation of a simulated stream.");
        }
        finally
        {
            foreach (var file in root.GetFiles()) file.Delete();
            root.Delete();
        }
    }
    internal static void Run()
    {
        if (Application.Current is not App { LayoutOnly: true }) throw new InvalidOperationException("Offscreen layout host required.");
        checks = 0;
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(); }
            catch (Exception ex) { failure = ex; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) System.Runtime.ExceptionServices.ExceptionDispatchInfo.Capture(failure).Throw();
    }
}
