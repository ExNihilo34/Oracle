using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Json;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Threading;
using OracleWindows;

// Voice in the real window: the buttons, dictation into the message box, a whole spoken
// conversation and Read aloud. No microphone is opened and nothing is played: a recording made of
// numbers goes in, and what would be heard is written down. The owner asked that no version of
// Oracle loses its voice again; this test fails when one does.
internal static class VoiceWorkflow
{
    const string Chat = "bbeeff0011223344", Path = "/api/chats/" + Chat;
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;
    static void Check(bool ok, string stage)
    {
        if (!ok) throw new InvalidOperationException("Voice failed at " + stage);
    }

    sealed class Service : HttpMessageHandler
    {
        internal readonly List<string> Said = [], Sent = [], Dropped = [];
        internal readonly List<int> Pieces = [];
        internal string Hears = "What is the tide today?";
        internal int Opened, Installs, Stops;
        internal string Text = "";
        internal bool Pending, Asks, Spoken;
        // Another device's message: its reply starts the moment the one before it ends.
        internal string? Phone;
        internal bool PhonePending;
        internal string State = "ready";
        static HttpResponseMessage Json(object payload) => new(HttpStatusCode.OK) { Content = JsonContent.Create(payload) };
        internal static object Part(string state) => new { enabled = state != "off", state = state == "off" ? "ready" : state, progress = .4, downloadMB = 334, message = "" };
        internal object Status => new
        {
            features = new[] { "voice", "talk", "effort" }, voice = Part(State), speech = Part(State),
            model = new { id = "fixture", state = "loaded", contextSize = 32768 },
            screen = new { active = false, enabled = false, @checked = false, available = "" },
            reach = new { screens = new { }, running = new { } }
        };
        object Snapshot()
        {
            var messages = new List<object>();
            for (int i = 0; i < Sent.Count; i++)
            {
                bool last = i == Sent.Count - 1;
                messages.Add(new { id = "u" + i, role = "user", content = Sent[i] });
                messages.Add(new { id = "a" + i, role = "assistant", content = last ? Text : "Earlier.", pending = last && Pending,
                    steps = last && Asks ? new[] { new { kind = "code", status = "waiting" } } : null });
            }
            bool next = Phone != null && !Pending;
            if (next)
            {
                messages.Add(new { id = "u99", role = "user", content = "From the phone" });
                messages.Add(new { id = "a99", role = "assistant", content = Phone, pending = PhonePending });
            }
            return new { id = Chat, title = "Tides", projectId = "", generating = Pending || next && PhonePending, messages, tools = new { screen = false, web = false } };
        }
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var uri = request.RequestUri!;
            Check(uri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483" && uri.Query.Length == 0, "isolated service origin");
            using var doc = request.Content == null ? null : JsonDocument.Parse(await request.Content.ReadAsByteArrayAsync(token));
            string call = request.Method.Method + " " + uri.AbsolutePath;
            switch (call)
            {
                case "GET /api/ping": return Json(new { app = "oracle", version = "3.8.1" });
                case "GET /api/auth": return Json(new { authenticated = true, local = true, pairingRequired = false });
                case "GET /api/status": return Json(Status);
                case "GET /api/settings": return Json(new { talkMode = "hands-free", talkInterrupt = true });
                case "GET /api/web/status": return Json(new { enabled = true });
                case "GET /api/projects" or "GET /api/chats": return Json(Array.Empty<object>());
                case "GET /api/models":
                    return Json(new { current = "fixture", models = new[] { new { id = "fixture", name = "Fixture", source = "folder",
                        state = "loaded", usable = true, vision = true, tools = true, contextMax = 32768 } } });
                case "POST /api/voice/install" or "POST /api/speech/install": Installs++; State = "installing"; return Json(new { ok = true });
                case "POST /api/speech/warm": return Json(new { ok = true });
                case "POST /api/speech":
                    Said.Add(doc!.RootElement.GetProperty("text").GetString()!);
                    return new(HttpStatusCode.OK) { Content = new ByteArrayContent(Encoding.UTF8.GetBytes(Said[^1])) { Headers = { ContentType = new("audio/wav") } } };
                case "POST /api/dictation": return Json(new { id = "d" + ++Opened, text = "", partial = "", seconds = 0, language = "" });
                case "POST /api/chats": return Json(Snapshot());
                case "GET " + Path: return Json(Snapshot());
                case "GET " + Path + "/stream": await Task.Delay(40, token); return new(HttpStatusCode.NotFound);
                case "POST " + Path + "/send":
                    Sent.Add(doc!.RootElement.GetProperty("content").GetString()!);
                    Spoken = doc.RootElement.TryGetProperty("spoken", out var spoken) && spoken.GetBoolean();
                    Pending = true; Text = "";
                    return Json(new { message = new { id = "u" + (Sent.Count - 1), role = "user" }, assistantId = "a" + (Sent.Count - 1) });
                case "POST " + Path + "/stop": Stops++; Pending = false; return Json(new { ok = true });
            }
            if (call.StartsWith("DELETE /api/dictation/")) { Dropped.Add(uri.Segments[^1]); return Json(new { ok = true }); }
            if (call.StartsWith("POST /api/dictation/"))
            {
                var body = doc!.RootElement;
                Pieces.Add(Convert.FromBase64String(body.GetProperty("audio").GetString()!).Length);
                bool final = body.GetProperty("final").GetBoolean();
                return Json(new { id = uri.Segments[^2].Trim('/'), text = final ? Hears : "", partial = final ? "" : "What is", seconds = 1, language = "en" });
            }
            throw new InvalidOperationException("Unexpected request " + call);
        }
    }

    sealed class Microphone : IMicrophone
    {
        internal Action<byte[]>? Heard;
        internal bool Closed;
        public bool CancelsEcho => true;
        public void Start(Action<byte[]> heard, Action<string> failed) => Heard = heard;
        public void Dispose() => Closed = true;
        static readonly byte[] Loud = [.. Enumerable.Range(0, 800).SelectMany(i => BitConverter.GetBytes((short)(i / 20 % 2 == 0 ? 6000 : -6000)))];
        internal async Task Hear(bool talking, double seconds)
        {
            // The detector goes by the clock, so this takes as long as it says.
            for (var began = Environment.TickCount64; Environment.TickCount64 - began < seconds * 1000 && !Closed; await Task.Delay(25))
                Heard!(talking ? Loud : new byte[1600]);
        }
    }
    sealed class Sound : ISound
    {
        internal readonly List<string> Played = [];
        internal TaskCompletionSource? Hold;
        public async Task Play(byte[] wav, Action<double> level, CancellationToken token)
        {
            Played.Add(Encoding.UTF8.GetString(wav));
            level(.5);
            if (Hold != null) await Hold.Task.WaitAsync(token); else await Task.Delay(20, token);
        }
    }

    internal static void Run(string? output)
    {
        Check(Application.Current is App { LayoutOnly: true }, "offscreen application required");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(output); }
            catch (Exception ex) { failure = ex; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw new Exception("Voice in the window failed", failure);
        Console.WriteLine("Voice passed: buttons, dictation, a spoken conversation, a waiting request, Read aloud. No microphone or loudspeaker was used.");
    }

    static async Task Exercise(string? output)
    {
        var directory = Directory.CreateTempSubdirectory("oracle-voice-");
        using var http = new Service();
        var w = new MainWindow(new Workspace(directory.FullName), 19483, http);
        var sound = new Sound();
        var microphones = new List<Microphone>();
        w.Sound = sound;
        w.NewMicrophone = _ => { microphones.Add(new()); return microphones[^1]; };
        void Set(string name, object? value) => typeof(MainWindow).GetField(name, Private)!.SetValue(w, value);
        T Get<T>(string name) => (T)typeof(MainWindow).GetField(name, Private)!.GetValue(w)!;
        object? Call(string name, params object?[] args) => typeof(MainWindow).GetMethod(name, Private)!.Invoke(w, args);
        async Task Until(Func<bool> ready, string what)
        {
            for (int i = 0; i < 300 && !ready(); i++) await Task.Delay(20);
            Check(ready(), what);
        }
        void Draw(string name, int width, int height)
        {
            var visual = (FrameworkElement)w.Content;
            visual.Measure(new Size(width, height)); visual.Arrange(new Rect(0, 0, width, height)); visual.UpdateLayout();
            Check(!w.IsVisible, "offscreen");
            foreach (var c in new FrameworkElement[] { w.MicButton, w.TalkButton, w.Send, w.Plus, w.Web, w.ModelPicker, w.VoiceMain, w.VoiceEnd, w.VoiceMute })
            {
                if (!c.IsVisible && c.Visibility != Visibility.Visible || c is { ActualWidth: 0 } && w.VoiceBar.Visibility != Visibility.Visible) continue;
                var p = c.TranslatePoint(new Point(), visual);
                Check(c.ActualWidth >= 34 && p.X >= 0 && p.X + c.ActualWidth <= width + 1 && p.Y + c.ActualHeight <= height + 1, $"{c.Name} fits at {width}: {p} {c.RenderSize}");
            }
            var tools = new FrameworkElement[] { w.Plus, w.Web, w.PermissionButton, w.ModelPicker, w.SearchButton, w.MicButton, w.TalkButton, w.Working, w.Send }
                .Where(c => c.Visibility == Visibility.Visible).Select(c => new Rect(c.TranslatePoint(new Point(), visual), c.RenderSize)).ToArray();
            Layout.Save(visual, width, height, name, output);
            for (int i = 1; i < tools.Length; i++) Check(tools[i].Left >= tools[i - 1].Right - 1, $"the tools next to the message box overlap at {width}: {i}");
        }
        ServiceToolsState State(string state)
        {
            http.State = state;
            using var status = JsonDocument.Parse(JsonSerializer.Serialize(http.Status));
            var model = new ServiceModel("fixture", "Fixture", "This PC", "loaded", true, true, 32768, 32768, true, false, "");
            return new ServiceToolsState(model, [model], true, false, false, false, "", true, false) { Voice = VoiceStatus.Read(status.RootElement), Approvals = "auto" };
        }
        try
        {
            Set("connected", true); Set("loaded", true);
            foreach (var (state, shown) in new[] { ("off", false), ("unavailable", false), ("missing", true), ("installing", true), ("ready", true) })
            {
                Set("toolsState", State(state)); Call("Controls");
                if (state == "off") Call("OpenConversation", new Conversation { ServiceId = "", Search = false });
                Check(w.MicButton.Visibility == (shown ? Visibility.Visible : Visibility.Collapsed) && w.TalkButton.Visibility == w.MicButton.Visibility, "the buttons when voice is " + state);
            }
            Check(w.PaletteActions().Any(a => a.Title == "Speak instead of typing") && w.PaletteActions().Any(a => a.Title == "Talk with Oracle"), "voice in the command palette");
            foreach (int width in new[] { 478, 560, 700, 790, 900, 1280 }) Draw("voice-idle", width, 640);

            // Speak instead of typing: the words go where the cursor is.
            w.Draft.Text = "Please tell me: Thanks!";
            w.Draft.CaretIndex = 15;
            Check((bool)Call("VoiceKey", Key.D, ModifierKeys.Control | ModifierKeys.Shift, false)!, "the shortcut");
            await Until(() => microphones.Count == 1 && microphones[0].Heard != null, "the microphone opens");
            Check(w.VoiceBar.Visibility == Visibility.Visible && w.Draft.IsReadOnly && !w.TalkButton.IsEnabled, "dictation shows");
            await microphones[0].Hear(true, 1.3);
            await Until(() => w.Draft.Text == "Please tell me: What is Thanks!", "words appear while talking: " + w.Draft.Text);
            foreach (int width in new[] { 478, 1280 }) Draw("voice-dictation", width, 640);
            Check((bool)Call("VoiceKey", Key.Enter, ModifierKeys.None, false)! && microphones[0].Closed, "Enter closes the microphone at once");
            await Until(() => Get<object?>("dictation") == null, "the text is finished");
            Check(w.Draft.Text == "Please tell me: What is the tide today? Thanks!" && !w.Draft.IsReadOnly && http.Sent.Count == 0 &&
                w.VoiceBar.Visibility == Visibility.Collapsed, "the text waits in the box: " + w.Draft.Text);
            Call("Dictate", null, null);
            await Until(() => microphones.Count == 2 && Get<object?>("dictation") != null, "again");
            await microphones[1].Hear(true, 1.1);
            Check((bool)Call("VoiceKey", Key.Escape, ModifierKeys.None, false)! && microphones[1].Closed && w.Draft.Text == "Please tell me: What is the tide today? Thanks!",
                "Esc puts the draft back");
            await Until(() => http.Dropped.Contains("d2"), "a cancelled dictation is dropped");

            // Talk with Oracle: said, sent as a spoken message, answered aloud, and heard again.
            Call("StartTalk", null, null);
            await Until(() => Get<Talk?>("talk")?.Now == Talk.Phase.Listening, "the conversation listens");
            var talk = Get<Talk>("talk");
            var microphone = microphones[2];
            await microphone.Hear(true, .8);
            Check(talk.Now == Talk.Phase.Hearing && w.VoiceMain.Content is "Send now", "the turn starts by talking");
            await microphone.Hear(false, 1.6);
            await Until(() => http.Sent.Count == 1, "a pause sends it");
            Check(http.Sent[0] == "What is the tide today?" && http.Spoken && w.Draft.Text.StartsWith("Please tell me"), "sent as a spoken message, the draft stays");
            await Until(() => talk.Now == Talk.Phase.Thinking, "thinking");
            http.Asks = true; http.Text = "";
            Set("replyAsks", true); talk.Refresh(); Call("ShowVoice");
            Check(w.VoiceTitle.Text == "Oracle needs your answer" && w.VoiceMain.Visibility == Visibility.Hidden, "a request is announced: " + w.VoiceTitle.Text);
            Draw("voice-asking", 790, 640);
            await microphone.Hear(true, 1);
            Check(http.Stops == 0 && http.Sent.Count == 1, "talking doesn't touch the request");
            Set("replyAsks", false); http.Asks = false;
            sound.Hold = new();
            http.Text = "High tide is at noon. Low tide is at six.\n\n```\ncode\n```\nEnjoy.";
            http.Pending = false;
            await Until(() => talk.Now == Talk.Phase.Speaking, "the answer is spoken");
            foreach (int width in new[] { 478, 1280 }) Draw("voice-speaking", width, 640);
            sound.Hold.TrySetResult(); sound.Hold = null;
            await Until(() => talk.Now == Talk.Phase.Listening, "it listens again");
            Check(sound.Played.SequenceEqual(["High tide is at noon.", "Low tide is at six.", "Enjoy."]), "every sentence once, no code: " + string.Join(" | ", sound.Played));

            // A message from the phone waited. Its reply has started, still empty, when this one is complete.
            sound.Played.Clear();
            await Until(() => !Get<bool>("sharedPending") && Get<object?>("operation") == null, "ready for the next turn");
            await microphone.Hear(true, .8);
            await microphone.Hear(false, 1.6);
            await Until(() => http.Sent.Count == 2, "the next turn is sent");
            http.Phone = ""; http.PhonePending = true;
            http.Text = "The next low tide is tomorrow. Take your boots.";
            http.Pending = false;
            await Until(() => sound.Played.Count >= 2, "the whole answer is spoken, also when another reply has begun");
            await Until(() => talk.Now == Talk.Phase.Listening, "and it listens again after that");
            Check(sound.Played.SequenceEqual(["The next low tide is tomorrow.", "Take your boots."]), "the answer to what was said: " + string.Join(" | ", sound.Played));
            await Until(() => Get<bool>("sharedPending"), "the phone's reply is followed");
            http.Phone = "Hello, phone. This one is for you. Goodbye."; http.PhonePending = false;
            await Until(() => !Get<bool>("sharedPending"), "and shown to its end");
            Check(sound.Played.Count == 2, "but not read aloud here");
            Check((bool)Call("VoiceKey", Key.Escape, ModifierKeys.None, false)! && microphone.Closed && Get<Talk?>("talk") == null &&
                w.VoiceBar.Visibility == Visibility.Collapsed && w.TalkButton.IsEnabled, "Esc ends it and closes the microphone");

            // Read aloud, in Oracle's own voice.
            var buttons = new List<Button>();
            void Find(DependencyObject root)
            {
                foreach (object child in LogicalTreeHelper.GetChildren(root))
                {
                    if (child is Button b) buttons.Add(b);
                    if (child is DependencyObject next) Find(next);
                }
            }
            Find(w.Messages);
            var read = buttons.Last(b => b.Content is "Read aloud");
            sound.Played.Clear(); sound.Hold = new();
            read.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            await Until(() => sound.Played.Count == 1 && read.Content is "Stop reading", "Read aloud starts");
            read.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Check(read.Content is "Read aloud", "and stops");
            sound.Hold = null; sound.Played.Clear();
            read.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            await Until(() => read.Content is "Read aloud", "Read aloud ends by itself");
            Check(sound.Played.Count == 3, "the whole reply");

            // Another chat ends what was going on, and a settings page never listens in the background.
            Call("Dictate", null, null);
            await Until(() => Get<object?>("dictation") != null, "a last dictation");
            w.Draft.Text = "";
            Call("Navigate", "projects");
            Check(microphones[^1].Closed, "leaving the chat closes the microphone");
            await Until(() => Get<object?>("dictation") == null, "and ends it");
            Check(microphones.All(m => m.Closed), "no microphone stays open");
        }
        finally
        {
            Call("Back");
            w.Draft.Clear();
            w.Close();
            directory.Delete(true);
        }
    }
}
