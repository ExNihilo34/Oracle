using System.Net;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using OracleWindows;

// Voice typing, Read aloud and voice conversations without a microphone, a loudspeaker or a window.
// The rules have the same vectors as tests/web/talkstate.test.mjs and voicestate.test.mjs.
static partial class Tests
{
    static VoiceStatus Voices(string? voice, string? speech, string features = "\"voice\",\"talk\"")
    {
        using var doc = JsonDocument.Parse($"{{\"features\":[{features}]{(voice == null ? "" : ",\"voice\":" + voice)}{(speech == null ? "" : ",\"speech\":" + speech)}}}");
        return VoiceStatus.Read(doc.RootElement);
    }
    static string Part(string state, bool enabled = true, string more = "") => $"{{\"enabled\":{(enabled ? "true" : "false")},\"state\":\"{state}\"{more}}}";

    static void VoiceRuleTests()
    {
        string ready = Part("ready");
        Verify(Voices(ready, ready) is { Talk: "ready", Dictate: "ready", ReadAloud: "ready" }, "voice is offered when both parts are ready");
        Verify(Voices(ready, Part("missing")).Talk == "setup" && Voices(Part("failed"), ready).Talk == "setup", "a missing part is offered as a download");
        Verify(Voices(Part("installing"), Part("missing")).Talk == "wait", "a running download is waited for");
        Verify(Voices(ready, Part("ready", false)).Talk == "off" && Voices(Part("ready", false), ready).Dictate == "off", "voice can be switched off");
        Verify(Voices(ready, Part("unavailable")).Talk == "unavailable" && Voices(ready, ready, "\"voice\"").Talk == "unavailable" &&
            Voices(ready, ready, "\"tools\"").Dictate == "unavailable" && Voices(null, null) is { Talk: "unavailable", ReadAloud: "unavailable" } &&
            Voices(ready, null).Dictate == "ready", "an older service shows no voice buttons it can't serve");
        var both = Voices(Part("missing", more: ",\"downloadMB\":1227"), Part("missing", more: ",\"downloadMB\":334"));
        Verify(both.Missing.SequenceEqual(["voice", "speech"]) && both.Parts(both.Missing) == "voice typing (about 1.2 GB) and Oracle’s voice (about 334 MB)", "the size of the download");
        Verify(Voices(Part("installing", more: ",\"progress\":0.5"), Part("installing", more: ",\"progress\":1")).Progress == .75 &&
            Voices(Part("installing", more: ",\"progress\":7,\"downloadMB\":-3"), ready).Voice is { Progress: 1, Megabytes: 0 }, "download progress");

        List<string> S(string text, bool done) => VoiceRules.Sentences(text, done);
        void Same(List<string> found, string what, params string[] wanted) => Verify(found.SequenceEqual(wanted), what + ": " + string.Join(" | ", found));
        Verify(VoiceRules.WithoutCode("Run this:\n```js\nx()\n```\nDone.") == ("Run this:\n\n\nDone.", false) &&
            VoiceRules.WithoutCode("Run this:\n```js\nx(") == ("Run this:\n", true), "code is left out");
        Same(S("Run this:\n```js\nx();\n```\nThat is all.", true), "code is not read out", "Run this:", "That is all.");
        Same(S("First. Then:\n```\nlet a = 1. b", false), "an open block holds back", "First.", "Then:");
        Same(S("First. Then:\n```\nlet a = 1. b", true), "an open block at the end", "First.", "Then:");
        const string reply = "Hello there! I’m Oracle. Dr. Smith said 3.5 is fine, e.g. for tests. Is that right? Yes…  Done";
        var whole = S(reply, true);
        Same(whole, "sentences", "Hello there!", "I’m Oracle.", "Dr. Smith said 3.5 is fine, e.g. for tests.", "Is that right?", "Yes…", "Done");
        List<string> seen = [];
        for (int n = 1; n <= reply.Length; n++)
        {
            var now = S(reply[..n], false);
            Verify(now.Take(seen.Count).SequenceEqual(seen), "sentences only grow while a reply is written");
            seen = now;
        }
        Verify(seen.SequenceEqual(whole.SkipLast(1)), "the last sentence waits for the end");
        Same(S("“Quoted.” Next one.", true), "quotes", "“Quoted.”", "Next one.");
        Same(S("## Plan\n1. Buy milk\n2. Call Sam\n- one more\n|---|---|\nThat’s it", true), "lists", "## Plan", "1. Buy milk", "2. Call Sam", "- one more", "That’s it");
        Same(S("Step 3. Then go.", true), "a number at the end", "Step 3.", "Then go.");
        string endless = string.Concat(Enumerable.Repeat("word, ", 80)) + "end";
        var cut = S(endless, true);
        Verify(cut.Count >= 2 && cut.All(p => p.Length <= 370) && string.Join(' ', cut) == endless, "an endless sentence is cut");
        Same(S(new string('x', 1000), true), "a word without an end", new string('x', 360), new string('x', 360), new string('x', 280));

        var turns = new TurnDetector(1000, 200);
        double t = 0;
        List<(TurnDetector.Event What, double At)> Feed(TurnDetector d, double level, int ms)
        {
            var events = new List<(TurnDetector.Event, double)>();
            for (int k = 0; k < ms; k += 50) if (d.Feed(level, t += 50) is var e && e != TurnDetector.Event.None) events.Add((e, t));
            return events;
        }
        Verify(Feed(turns, .1, 2000).Count == 0 && Feed(turns, .7, 100).Count == 0 && Feed(turns, .1, 300).Count == 0, "a quiet room and a click start nothing");
        Verify(Feed(turns, .7, 400) is [(TurnDetector.Event.Start, _)] && Feed(turns, .1, 600).Count == 0 && Feed(turns, .65, 500).Count == 0, "a pause inside a turn");
        Verify(Feed(turns, .1, 1200) is [(TurnDetector.Event.End, _)] && !turns.Talking, "silence ends the turn");
        var noisy = new TurnDetector();
        Feed(noisy, .3, 10000);
        Verify(noisy.Threshold > .4 && Feed(noisy, .36, 1000).Count == 0, "a fan is not a person");
        var strict = new TurnDetector { Strict = true };
        Verify(Feed(strict, .5, 1000).Count == 0 && Feed(strict, .8, 500) is [(TurnDetector.Event.Start, _)], "strict while Oracle speaks");
        Verify(Feed(new TurnDetector(longest: 1000), .8, 1200).Select(e => e.What).SequenceEqual([TurnDetector.Event.Start, TurnDetector.Event.End]), "a turn that never pauses ends");

        Verify(VoiceRules.Compose("", "", "Hello.") == ("Hello.", 6) && VoiceRules.Compose("Dear Sam,", "Bye", "see you") == ("Dear Sam, see you Bye", 18) &&
            VoiceRules.Compose("I say", ", then go", "this") == ("I say this, then go", 10) && VoiceRules.Compose("a ", " b", "") == ("a  b", 2), "spoken words go where the cursor was");
        Verify(VoiceRules.Spoken(" One. ", " two ") == "One. two" && VoiceRules.Spoken("", "x") == "x" && VoiceRules.Spoken("x", null) == "x", "fixed text and guess");
        Verify(VoiceRules.Clock(67.9) == "1:07" && VoiceRules.Tail(string.Concat(Enumerable.Repeat("word ", 60))) is { Length: <= 140 } tail && tail.StartsWith("…word"), "clock and caption");
        Verify(VoiceRules.Level(new byte[3200]) == 0 && VoiceRules.Level(Tone(100, 8000)) is > .8 and <= 1 && VoiceRules.Level(Tone(100, 300)) is > .3 and < .7, "loudness");
    }

    static byte[] Tone(int ms, short strength)
    {
        var pcm = new byte[ms * 32];
        for (int i = 0; i < pcm.Length / 2; i++)
        {
            short v = (short)(i / 20 % 2 == 0 ? strength : -strength);
            pcm[2 * i] = (byte)v; pcm[2 * i + 1] = (byte)(v >> 8);
        }
        return pcm;
    }

    // Everything runs on one thread, as in the window, and time passes only when a test says so.
    sealed class Stage : SynchronizationContext
    {
        readonly Queue<(SendOrPostCallback, object?)> work = new();
        readonly List<(double At, TaskCompletionSource Done)> waiting = [];
        internal double Now { get; private set; } = 1000;
        public override void Post(SendOrPostCallback d, object? state) { lock (work) work.Enqueue((d, state)); }
        internal static void Run(Action<Stage> test)
        {
            var before = Current;
            var stage = new Stage();
            SetSynchronizationContext(stage);
            try { test(stage); } finally { SetSynchronizationContext(before); }
        }
        internal Task Pause(int ms, CancellationToken token)
        {
            var done = new TaskCompletionSource();
            if (token.IsCancellationRequested) return Task.FromCanceled(token);
            token.Register(() => done.TrySetCanceled(token));
            waiting.Add((Now + ms, done));
            return done.Task;
        }
        internal void Settle()
        {
            for (int quiet = 0; quiet < 3;)
            {
                (SendOrPostCallback, object?) next = default;
                lock (work) if (work.Count > 0) next = work.Dequeue();
                if (next.Item1 == null) { quiet++; Thread.Yield(); continue; }
                quiet = 0;
                next.Item1(next.Item2);
            }
        }
        internal void Pass(int ms, Action? each = null)
        {
            for (int k = 0; k < ms; k += 50)
            {
                Now += 50;
                each?.Invoke();
                foreach (var item in waiting.Where(w => w.At <= Now).ToArray()) { waiting.Remove(item); item.Done.TrySetResult(); }
                Settle();
            }
        }
    }

    sealed class FakeVoice : IVoiceService
    {
        internal readonly List<(string Id, int Number, int Bytes, bool Final)> Pieces = [];
        internal readonly List<string> Said = [], Dropped = [];
        internal readonly Queue<Exception> Trouble = new(), SpeechTrouble = new();
        internal string Hears = "Hello Oracle.";
        internal string HearsLanguage = "en";
        internal int Opened, Warmed;
        internal TaskCompletionSource? Gate;
        public Task<string> Open(CancellationToken token) => Task.FromResult("d" + ++Opened);
        public async Task<Heard> Piece(string id, int number, byte[] audio, bool final, CancellationToken token)
        {
            await Task.Yield();
            Pieces.Add((id, number, audio.Length, final));
            if (Trouble.TryDequeue(out var trouble)) throw trouble;
            return final ? new(id, Hears, "", 1, HearsLanguage) : new(id, "", Hears.Length > 5 ? Hears[..5] : Hears, 1, "");
        }
        public Task Drop(string id) { Dropped.Add(id); return Task.CompletedTask; }
        public Task Warm(CancellationToken token) { Warmed++; return Task.CompletedTask; }
        public async Task<byte[]> Say(string sentence, string language, CancellationToken token)
        {
            Said.Add(sentence);
            if (Gate != null) await Gate.Task.WaitAsync(token); else await Task.Yield();
            if (SpeechTrouble.TryDequeue(out var trouble)) throw trouble;
            return Encoding.UTF8.GetBytes(sentence);
        }
    }
    sealed class FakeSound : ISound
    {
        internal readonly List<string> Played = [];
        internal TaskCompletionSource? Now;
        internal int Stopped;
        public async Task Play(byte[] wav, Action<double> level, CancellationToken token)
        {
            Played.Add(Encoding.UTF8.GetString(wav));
            var mine = Now = new();
            level(.6);
            try { await mine.Task.WaitAsync(token); }
            catch (OperationCanceledException) { Stopped++; throw; }
            finally { if (Now == mine) Now = null; }
        }
        internal void Finish() => Now?.TrySetResult();
    }
    sealed class FakeMicrophone(bool cancels) : IMicrophone
    {
        internal Action<byte[]>? Heard;
        internal Action<string>? Broken;
        internal bool Closed;
        internal string? Refuses;
        public bool CancelsEcho => cancels;
        public void Start(Action<byte[]> heard, Action<string> failed)
        {
            if (Refuses != null) throw new Notice(Refuses);
            Heard = heard; Broken = failed;
        }
        public void Dispose() => Closed = true;
    }
    sealed class FakeChat : ITalkChat
    {
        internal readonly List<string> Sent = [];
        internal int Stops;
        internal string Trouble = "";
        internal TaskCompletionSource? Running;
        public bool Asking { get; set; }
        public bool Replying => Running != null;
        public string Problem(string text) => Trouble;
        public async Task Send(string text)
        {
            Sent.Add(text);
            Running = new();
            await Running.Task;
            Running = null;
        }
        public Task Stop() { Stops++; Running?.TrySetResult(); return Task.CompletedTask; }
    }

    static void VoiceTurnTests()
    {
        Stage.Run(stage =>
        {
            var api = new FakeVoice();
            var turn = new VoiceTurn(api, stage.Pause);
            turn.Push(Tone(300, 5000));
            turn.Start();
            stage.Pass(1000, () => turn.Push(Tone(50, 5000)));
            Verify(api.Pieces is [("d1", 1, _, false)] && turn.Text == "Hello" && turn.Answered, "text comes while the person still talks");
            api.Trouble.Enqueue(new Notice("away", true));
            stage.Pass(900, () => turn.Push(Tone(50, 5000)));
            stage.Pass(900, () => turn.Push(Tone(50, 5000)));
            Verify(api.Pieces[1].Number == 2 && api.Pieces[2].Number == 2 && api.Pieces[1].Bytes == api.Pieces[2].Bytes, "a lost answer sends the same piece under the same number");
            var end = turn.Finish();
            stage.Pass(100);
            Verify(end is { IsCompletedSuccessfully: true, Result: null } && turn.Text == "Hello Oracle." && turn.Language == "en" && api.Pieces[^1].Final, "the last piece brings the whole text");
            Verify(api.Pieces.Select(p => p.Number).Distinct().SequenceEqual(Enumerable.Range(1, api.Pieces[^1].Number)), "no piece is left out");
            Verify(api.Pieces.DistinctBy(p => p.Number).Sum(p => p.Bytes) == (int)(turn.Seconds * 32000), "every sound is sent once");
            int before = api.Pieces.Count;
            turn.Push(Tone(100, 5000)); stage.Pass(2000);
            Verify(api.Pieces.Count == before && api.Dropped.Count == 0, "nothing is sent after the end");
        });
        Stage.Run(stage =>
        {
            var api = new FakeVoice();
            var turn = new VoiceTurn(api, stage.Pause);
            turn.Push(new byte[60 * 32000]);
            turn.Start();
            var end = turn.Finish();
            stage.Pass(100);
            Verify(end.IsCompletedSuccessfully && api.Pieces.Select(p => p.Bytes).SequenceEqual([768000, 768000, 384000]) &&
                api.Pieces.Select(p => p.Final).SequenceEqual([false, false, true]), "a long wait is sent in pieces the service takes");
        });
        Stage.Run(stage =>
        {
            var api = new FakeVoice();
            var turn = new VoiceTurn(api, stage.Pause);
            string? failed = null;
            turn.Failed = m => failed = m;
            turn.Start();
            stage.Pass(1000, () => turn.Push(Tone(50, 5000)));
            api.Trouble.Enqueue(new Notice("Too long."));
            stage.Pass(1000, () => turn.Push(Tone(50, 5000)));
            Verify(failed == "Too long." && turn.Over && turn.Text == "Hello", "the service ends it and the text stays");
            var end = turn.Finish(); stage.Settle();
            Verify(end.Result == "Too long.", "the reason is kept");
            var lost = new VoiceTurn(api, stage.Pause);
            lost.Start(); lost.Push(Tone(100, 5000));
            for (int i = 0; i < 3; i++) api.Trouble.Enqueue(new Notice("away", true));
            end = lost.Finish(); stage.Pass(2000);
            Verify(end.IsCompletedSuccessfully && end.Result == VoiceTurn.Lost && api.Dropped.SequenceEqual(["d2"]), "a lost connection is said after three tries");
            var dropped = new VoiceTurn(api, stage.Pause);
            dropped.Start(); dropped.Push(Tone(100, 5000)); stage.Settle();
            int pieces = api.Pieces.Count;
            dropped.Cancel(); stage.Pass(2000);
            Verify(api.Pieces.Count == pieces && api.Dropped.Contains("d3"), "a cancelled dictation is dropped and nothing more is sent");
        });
    }

    static void SpeakerTests()
    {
        Stage.Run(stage =>
        {
            var api = new FakeVoice(); var sound = new FakeSound();
            var speaker = new SentenceSpeaker(api, sound, stage.Pause);
            int drained = 0;
            speaker.Drained = () => drained++;
            foreach (string s in new[] { "One.", "Two.", "Three.", "Four." }) speaker.Say(s);
            speaker.End();
            stage.Settle();
            Verify(sound.Played.SequenceEqual(["One."]) && api.Said.SequenceEqual(["One.", "Two.", "Three."]) && speaker.Speaking, "two sentences are fetched ahead");
            api.SpeechTrouble.Enqueue(new Notice("starting", true));
            sound.Finish(); stage.Settle();
            Verify(sound.Played[^1] == "Two." && api.Said.Count == 4, "the next one follows without a gap");
            stage.Pass(900);
            Verify(api.Said.Count(s => s == "Four.") == 2, "a helper that starts again is asked again");
            for (int i = 0; i < 3; i++) { sound.Finish(); stage.Settle(); }
            Verify(sound.Played.SequenceEqual(["One.", "Two.", "Three.", "Four."]) && drained == 1 && !speaker.Speaking && !speaker.Pending, "all of it, in order, once");
            speaker.Say("Again."); speaker.Say("Never."); stage.Settle();
            speaker.Stop(); stage.Settle();
            Verify(sound.Stopped == 1 && sound.Played[^1] == "Again." && drained == 1 && !speaker.Speaking, "Stop is at once");
            (string, bool)? failed = null;
            speaker.Failed = (m, fatal) => failed = (m, fatal);
            api.SpeechTrouble.Enqueue(new Notice("No voice for that language."));
            speaker.Say("Hm."); speaker.End(); stage.Settle();
            Verify(failed == ("No voice for that language.", true) && drained == 2 && !speaker.Pending, "what can't be said is explained and ends");
        });
    }

    static void TalkTests()
    {
        void Conversation(Action<Stage, FakeVoice, FakeMicrophone, FakeSound, FakeChat, Talk> test, bool push = false, bool interrupts = true, bool cancels = true) =>
            Stage.Run(stage =>
            {
                var api = new FakeVoice(); var microphone = new FakeMicrophone(cancels); var sound = new FakeSound(); var chat = new FakeChat();
                var talk = new Talk(api, microphone, sound, chat, push, interrupts, () => stage.Now, stage.Pause);
                talk.Start();
                stage.Settle();
                Verify(talk.Now == Talk.Phase.Listening && api.Warmed == 1 && api.Dropped.SequenceEqual(["d1"]), "both models wake up while the person takes a breath");
                test(stage, api, microphone, sound, chat, talk);
                talk.End();
                Verify(microphone.Closed && !talk.Active, "the microphone is closed at the end");
            });
        void Speak(Stage stage, FakeMicrophone microphone, int ms = 1000) => stage.Pass(ms, () => microphone.Heard!(Tone(50, 6000)));
        void Quiet(Stage stage, FakeMicrophone microphone, int ms) => stage.Pass(ms, () => microphone.Heard!(new byte[1600]));

        Conversation((stage, api, microphone, sound, chat, talk) =>
        {
            Quiet(stage, microphone, 3000);
            Verify(api.Pieces.Count == 0 && talk.Now == Talk.Phase.Listening, "silence is never sent");
            Speak(stage, microphone, 1500);
            Verify(talk.Now == Talk.Phase.Hearing && talk.Hint == "Hello" && api.Pieces[0].Bytes >= 1600 * 14, "the first word is in the turn, and the text shows");
            Quiet(stage, microphone, 1000);
            Verify(talk.Now == Talk.Phase.Hearing && chat.Sent.Count == 0, "a short pause doesn't end the turn");
            Quiet(stage, microphone, 500);
            Verify(chat.Sent.SequenceEqual(["Hello Oracle."]) && talk.Now == Talk.Phase.Thinking, "a pause sends what was said");
            talk.Reply("Hi! How", false); stage.Settle();
            Verify(sound.Played.SequenceEqual(["Hi!"]) && talk.Now == Talk.Phase.Speaking, "the answer is said while it is still being written");
            talk.Reply("Hi! How are you?", true);
            chat.Running!.TrySetResult(); stage.Settle();
            sound.Finish(); stage.Settle();
            Verify(sound.Played.SequenceEqual(["Hi!", "How are you?"]) && talk.Now == Talk.Phase.Speaking, "to the last sentence");
            sound.Finish(); stage.Settle();
            Verify(talk.Now == Talk.Phase.Listening, "then it listens again");
            Quiet(stage, microphone, 500); Speak(stage, microphone); Quiet(stage, microphone, 1500);
            Verify(chat.Sent.Count == 2, "and the conversation goes on");
            talk.Reply("A long story. It goes on. And on.", false); stage.Settle();
            Speak(stage, microphone, 500);
            Verify(sound.Stopped == 1 && chat.Stops == 1 && talk.Now == Talk.Phase.Hearing, "talking over Oracle stops it");
            talk.Reply("A long story. It goes on. And on. More.", true); stage.Settle();
            Verify(sound.Played.Count == 3, "what it still wrote is not said");
            Speak(stage, microphone); Quiet(stage, microphone, 1500);
            Verify(chat.Sent.Count == 3 && talk.Now == Talk.Phase.Thinking, "and the new question is sent");
        });

        // A yes or no is never given, stopped or run out by talking.
        Conversation((stage, api, microphone, sound, chat, talk) =>
        {
            Speak(stage, microphone); Quiet(stage, microphone, 1500);
            chat.Asking = true; talk.Refresh();
            Verify(talk.Title == "Oracle needs your answer" && talk.Hint.Contains("waits as long as you need"), "a request is announced");
            Speak(stage, microphone, 3000); Quiet(stage, microphone, 3000); talk.Press();
            for (int i = 0; i < 60; i++) Quiet(stage, microphone, 1000);
            Verify(chat.Stops == 0 && chat.Sent.Count == 1 && talk.Now == Talk.Phase.Thinking, "talking leaves the request alone");
            chat.Asking = false; talk.Refresh();
            talk.Reply("Done.", true); chat.Running!.TrySetResult(); stage.Settle(); sound.Finish(); stage.Settle();
            Verify(sound.Played.SequenceEqual(["Done."]) && talk.Now == Talk.Phase.Listening, "after the answer it goes on");
        });

        // Without echo cancelling the loudspeakers would interrupt Oracle, so only the button does.
        Conversation((stage, api, microphone, sound, chat, talk) =>
        {
            Speak(stage, microphone); Quiet(stage, microphone, 1500);
            talk.Reply("One. Two.", false); stage.Settle();
            Speak(stage, microphone, 2000);
            Verify(talk.Now == Talk.Phase.Speaking && sound.Stopped == 0 && talk.Hint.StartsWith("Click"), "Oracle does not interrupt itself");
            talk.Press(); stage.Settle();
            Verify(talk.Now == Talk.Phase.Listening && sound.Stopped == 1 && chat.Stops == 1, "the button interrupts");
        }, cancels: false);

        Conversation((stage, api, microphone, sound, chat, talk) =>
        {
            Speak(stage, microphone, 2000);
            Verify(talk.Now == Talk.Phase.Listening && api.Pieces.Count == 0 && talk.Title == "Hold to talk", "held: nothing starts by itself");
            talk.Hold(); Speak(stage, microphone, 200); talk.Release(); stage.Settle();
            Verify(chat.Sent.Count == 0 && talk.Note.StartsWith("Hold"), "a short press is explained");
            talk.Hold(); Speak(stage, microphone); Quiet(stage, microphone, 3000);
            Verify(talk.Now == Talk.Phase.Hearing, "a pause doesn't end a held turn");
            talk.Release(); stage.Settle();
            Verify(chat.Sent.Count == 1, "letting go sends it");
        }, push: true);

        Conversation((stage, api, microphone, sound, chat, talk) =>
        {
            talk.Mute();
            Speak(stage, microphone, 2000);
            Verify(talk is { Now: Talk.Phase.Paused, Muted: true } && api.Pieces.Count == 0, "muted means nothing is heard");
            talk.Press();
            Verify(talk is { Now: Talk.Phase.Listening, Muted: false }, "and back on");
            api.Hears = " ";
            Speak(stage, microphone); Quiet(stage, microphone, 1500);
            Verify(chat.Sent.Count == 0 && talk.Now == Talk.Phase.Listening && talk.Note.Contains("didn’t catch"), "nothing understood, nothing sent");
            stage.Pass(5000);
            Verify(talk.Note == "", "the note goes away");
            api.Hears = "Hello."; chat.Trouble = "Choose a model first.";
            Speak(stage, microphone); Quiet(stage, microphone, 1500);
            Verify(chat.Sent.Count == 0 && talk.Note == "Choose a model first." && talk.Now == Talk.Phase.Listening, "why it can't be sent");
            chat.Trouble = "";
            Speak(stage, microphone); Quiet(stage, microphone, 1500);
            talk.Reply("Half a sen", false);
            chat.Running!.TrySetResult(); stage.Settle();
            Verify(talk.Now == Talk.Phase.Listening, "a reply that broke off doesn't leave it waiting for ever");
            Quiet(stage, microphone, 500); Speak(stage, microphone); Quiet(stage, microphone, 1500);
            talk.Reply("", true, "The model stopped."); chat.Running!.TrySetResult(); stage.Settle();
            Verify(talk.Now == Talk.Phase.Listening && talk.Note == "The model stopped.", "an empty reply is explained");
            string? ended = null;
            talk.Ended = why => ended = why;
            microphone.Broken!("The microphone stopped.");
            Verify(ended == "The microphone stopped." && !talk.Active, "a lost microphone ends it with a reason");
        });
        Stage.Run(stage =>
        {
            string? ended = null;
            var talk = new Talk(new FakeVoice(), new FakeMicrophone(true) { Refuses = "No microphone was found." }, new FakeSound(), new FakeChat(), false, true, () => stage.Now, stage.Pause)
            { Ended = why => ended = why };
            talk.Start(); stage.Settle();
            Verify(ended == "No microphone was found." && !talk.Active, "no microphone is said plainly");
        });
    }

    static async Task VoiceServiceTests()
    {
        var calls = new List<(string Method, string Path, JsonNode? Body)>();
        bool stranger = false;
        HttpResponseMessage? answer = null;
        using var api = new VoiceService(new OracleService(8484), new Fake(async (request, token) =>
        {
            string path = request.RequestUri!.AbsolutePath;
            Verify(request.RequestUri.Host == "127.0.0.1" && request.Headers.GetValues("Origin").Single() == "http://127.0.0.1:8484", "voice stays on this PC");
            var body = request.Content == null ? null : JsonNode.Parse(await request.Content.ReadAsStringAsync(token));
            calls.Add((request.Method.Method, path, body));
            if (path == "/api/ping") return Reply(stranger ? "{\"app\":\"other\",\"version\":\"3.8.1\"}" : "{\"app\":\"oracle\",\"version\":\"3.8.1\"}");
            if (path == "/api/auth") return Reply("{\"authenticated\":true,\"local\":true,\"pairingRequired\":false}");
            if (answer != null) return answer;
            if (path == "/api/settings") return Reply("{\"talkMode\":\"push\",\"talkInterrupt\":false}");
            if (path == "/api/speech") return new(HttpStatusCode.OK) { Content = new ByteArrayContent([1, 2, 3]) { Headers = { ContentType = new("audio/wav") } } };
            return Reply("{\"id\":\"abc123\",\"text\":\"Hi\",\"partial\":\"there\",\"seconds\":1.5,\"language\":\"en\"}");
        }));
        stranger = true;
        await Reject<Notice>(() => api.Open(default), "another program on the port hears nothing");
        Verify(calls.All(c => c.Method == "GET"), "nothing was sent to it");
        stranger = false; calls.Clear();
        Verify(await api.Open(default) == "abc123" && calls[^1] is ("POST", "/api/dictation", _), "a dictation opens");
        calls.Clear();
        var heard = await api.Piece("abc123", 3, [1, 2, 3, 4], true, default);
        Verify(heard is { Text: "Hi", Partial: "there", Language: "en" } && calls is [("POST", "/api/dictation/abc123/audio", { } sent)] &&
            sent["seq"]!.GetValue<int>() == 3 && sent["audio"]!.GetValue<string>() == "AQIDBA==" && sent["final"]!.GetValue<bool>(), "a piece of sound");
        await Reject<Notice>(() => api.Piece("../settings", 1, [], false, default), "a made up dictation");
        Verify((await api.Say("Hello.", "zh", default)).Length == 3 && calls[^1].Body!["language"]!.GetValue<string>() == "zh" && calls[^1].Body!["text"]!.GetValue<string>() == "Hello.", "a sentence becomes sound");
        await api.Say("Hello.", "", default);
        Verify(calls[^1].Body!["language"] == null, "no language, the chosen voice");
        Verify(await api.Habits(default) == (true, false), "how the person takes turns comes from Oracle's settings");
        async Task<Notice> Fails(HttpStatusCode code, string body)
        {
            answer = new(code) { Content = new StringContent(body, Encoding.UTF8, "application/json") };
            try { await api.Say("x", "", default); } catch (Notice notice) { return notice; }
            throw new Exception("Expected a refusal");
        }
        Verify(await Fails(HttpStatusCode.ServiceUnavailable, "{\"error\":\"The voice is starting.\"}") is { Transient: true, Message: "The voice is starting." }, "503 is tried again");
        Verify(await Fails(HttpStatusCode.Conflict, "{\"error\":\"The Greek voice is being fetched.\"}") is { Transient: false, Message: "The Greek voice is being fetched." }, "409 is explained");
        Verify(await Fails(HttpStatusCode.UnprocessableEntity, "<html>") is { Transient: false, Message.Length: > 10 }, "an answer that isn't Oracle's sentence is not shown");
        Verify(await Fails(HttpStatusCode.OK, "{\"id\":\"abc123\"}") is { Transient: false }, "only sound is played");
    }

    static async Task VoiceTests()
    {
        VoiceRuleTests();
        VoiceTurnTests();
        SpeakerTests();
        TalkTests();
        await VoiceServiceTests();
    }
}
