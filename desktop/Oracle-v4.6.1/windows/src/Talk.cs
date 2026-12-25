namespace OracleWindows;

internal interface IMicrophone : IDisposable
{
    // 16 kHz mono 16-bit samples, several times a second, on the thread that started it.
    void Start(Action<byte[]> heard, Action<string> failed);
    // Oracle's own voice from the loudspeakers is taken out of what the microphone hears.
    bool CancelsEcho { get; }
}

// The chat a conversation takes place in.
internal interface ITalkChat
{
    // Why this can't be sent now, or "".
    string Problem(string text);
    bool Replying { get; }
    // Oracle waits for a yes or no. Talking must never answer it, stop it or let it run out.
    bool Asking { get; }
    // Sends it and calls Reply until the reply is finished or can't be followed any more.
    Task Send(string text);
    Task Stop();
}

// A voice conversation: talk with Oracle and hear it answer. The same steps as in the web app
// (ui/talk.js), the iPhone app (TalkController.swift) and the Android app (Talk.kt): a turn starts
// when the person starts talking or holds the button, a pause ends it, it is sent as a spoken
// message, and the reply is said sentence by sentence while it is still being written. Used from
// one thread.
internal sealed class Talk
{
    internal enum Phase { Off, Starting, Listening, Hearing, Writing, Thinking, Speaking, Paused }
    const double Before = 700, BeforeHold = 250, BeforeInterrupt = 500, AfterSpeech = 350, ShortHold = 350, LongestHold = 600;

    readonly IVoiceService api;
    readonly IMicrophone microphone;
    readonly ITalkChat chat;
    readonly Func<double> clock;
    readonly Func<int, CancellationToken, Task> pause;
    readonly SentenceSpeaker speaker;
    readonly TurnDetector detector = new(1300, 250, 120_000);
    readonly Queue<byte[]> recent = new();
    int recentBytes;
    VoiceTurn? turn;
    Answer? answer;
    string language = "";
    string? voiceless;
    double quietUntil, heldAt;
    int notes;

    sealed class Answer { internal int Said; internal bool Done, Sent, Returned; }

    internal Phase Now { get; private set; } = Phase.Off;
    internal bool Push { get; }
    internal bool Interrupts { get; }
    internal bool Holding { get; private set; }
    internal bool Muted { get; private set; }
    internal double Level { get; private set; }
    internal string Caption { get; private set; } = "";
    internal string Note { get; private set; } = "";
    internal bool Active => Now != Phase.Off;
    internal Action? Changed;
    internal Action? LevelChanged;
    // Why it ended, or "" when the person ended it.
    internal Action<string>? Ended;

    internal Talk(IVoiceService api, IMicrophone microphone, ISound sound, ITalkChat chat, bool push, bool interrupts,
        Func<double>? clock = null, Func<int, CancellationToken, Task>? pause = null)
    {
        this.api = api; this.microphone = microphone; this.chat = chat;
        this.clock = clock ?? (() => Environment.TickCount64);
        this.pause = pause ?? Task.Delay;
        Push = push; Interrupts = interrupts;
        speaker = new(api, sound, pause)
        {
            Changed = speaking => { if (speaking && Now == Phase.Thinking) Set(Phase.Speaking); },
            Drained = Drained,
            Level = level => { if (Now == Phase.Speaking) SetLevel(level); },
            Failed = (message, fatal) => { if (fatal) voiceless = language; Tell(message); }
        };
    }

    internal string Title => Now switch
    {
        Phase.Starting => "Starting…",
        Phase.Listening => Push ? "Hold to talk" : "Listening",
        Phase.Hearing => "Listening…",
        Phase.Writing => "Writing it down…",
        Phase.Thinking => chat.Asking ? "Oracle needs your answer" : "Thinking…",
        Phase.Speaking => "Speaking",
        Phase.Paused => "Paused",
        _ => ""
    };

    bool ByTalking => Interrupts && microphone.CancelsEcho;
    internal string Hint
    {
        get
        {
            if (Note.Length > 0) return Note;
            return Now switch
            {
                Phase.Listening => Push ? "Hold the button while you talk." : "Talk whenever you like. Pause when you’re done.",
                Phase.Hearing or Phase.Writing => Caption,
                Phase.Thinking when chat.Asking => "Review the request above. It waits as long as you need.",
                Phase.Thinking => Push ? "Hold the button to interrupt and talk." : "",
                Phase.Speaking => Push ? "Hold the button to interrupt and talk." : ByTalking ? "Talk or click to interrupt." : "Click the button to interrupt.",
                Phase.Paused => "The microphone is off.",
                _ => ""
            };
        }
    }

    internal string Action => Push ? "Hold to talk" : Now switch
    {
        Phase.Hearing => "Send now",
        Phase.Thinking => "Stop",
        Phase.Speaking => "Stop speaking",
        Phase.Paused => "Turn the microphone back on",
        _ => ""
    };

    internal void Start()
    {
        if (Active) return;
        Set(Phase.Starting);
        _ = Warm();
        try { microphone.Start(Heard, message => End(message)); }
        catch (Notice problem) { End(problem.Message); return; }
        if (Active) Listen();
    }

    // Wakes both models while the person takes a breath, so that the first answer isn't late.
    async Task Warm()
    {
        async Task Voice() { try { await api.Warm(default); } catch (Notice) { } }
        async Task Ears() { try { await api.Drop(await api.Open(default)); } catch (Notice) { } }
        await Task.WhenAll(Voice(), Ears());
    }

    // What was said stays in the chat.
    internal void End(string why = "")
    {
        if (!Active) return;
        Now = Phase.Off;
        turn?.Cancel(); turn = null; answer = null; notes++;
        speaker.Stop();
        microphone.Dispose();
        Level = 0; Caption = Note = ""; Holding = false;
        Changed?.Invoke();
        Ended?.Invoke(why);
    }

    internal void Press()
    {
        if (Push) return;
        switch (Now)
        {
            case Phase.Speaking or Phase.Thinking:
                if (chat.Asking) return;
                Interrupt();
                quietUntil = clock() + AfterSpeech;
                break;
            case Phase.Hearing: _ = EndTurn(); break;
            case Phase.Paused: Mute(); break;
        }
    }

    internal void Hold()
    {
        if (!Push || Holding || Now is Phase.Off or Phase.Starting or Phase.Writing || chat.Asking) return;
        Holding = true;
        heldAt = clock();
        if (Now is Phase.Speaking or Phase.Thinking) Interrupt();
        if (Muted) Mute();
        if (turn == null) BeginTurn(BeforeHold);
    }

    internal void Release()
    {
        if (!Holding) return;
        Holding = false;
        if (Now == Phase.Hearing) _ = EndTurn();
    }

    internal void Mute()
    {
        if (Now is Phase.Off or Phase.Starting) return;
        Muted = !Muted;
        SetLevel(0);
        if (Muted)
        {
            turn?.Cancel(); turn = null;
            recent.Clear(); recentBytes = 0;
            if (Now is Phase.Listening or Phase.Hearing) Set(Phase.Paused);
        }
        else
        {
            detector.Reset();
            if (Now == Phase.Paused) Set(Phase.Listening);
        }
        Changed?.Invoke();
    }

    void Heard(byte[] pcm)
    {
        if (Now is Phase.Off or Phase.Starting || Muted || pcm.Length == 0) return;
        double level = VoiceRules.Level(pcm);
        recent.Enqueue(pcm);
        recentBytes += pcm.Length;
        while (recent.Count > 1 && recentBytes - recent.Peek().Length >= Bytes(Before)) recentBytes -= recent.Dequeue().Length;
        turn?.Push(pcm);
        if (Now is Phase.Listening or Phase.Hearing) SetLevel(level);
        if (Push)
        {
            if (turn is { Seconds: >= LongestHold }) _ = EndTurn();
            return;
        }
        double now = clock();
        if (now < quietUntil || chat.Asking) return;
        bool over = Now is Phase.Speaking or Phase.Thinking;
        // Without echo cancelling the microphone hears Oracle too, so only the button interrupts it.
        if (over && (!Interrupts || Now == Phase.Speaking && !microphone.CancelsEcho)) return;
        if (!over && Now is not (Phase.Listening or Phase.Hearing)) return;
        switch (detector.Feed(level, now))
        {
            case TurnDetector.Event.Start:
                if (over) Interrupt();
                if (Now == Phase.Listening) BeginTurn(over ? BeforeInterrupt : Before);
                break;
            case TurnDetector.Event.End when Now == Phase.Hearing: _ = EndTurn(); break;
        }
    }

    static int Bytes(double milliseconds) => (int)(milliseconds * VoiceRules.Rate / 1000) * 2;

    // The sound from just before the start was noticed belongs to the turn: the first word is in it.
    void BeginTurn(double before)
    {
        var next = new VoiceTurn(api, pause);
        next.Changed = () =>
        {
            if (next != turn && Now != Phase.Writing) return;
            Caption = VoiceRules.Tail(next.Text);
            Changed?.Invoke();
        };
        next.Failed = message =>
        {
            if (next != turn) return;
            turn = null;
            Tell(message);
            Listen();
        };
        turn = next;
        var kept = recent.ToArray();
        int from = kept.Length;
        for (int have = 0; from > 0 && have < Bytes(before);) have += kept[--from].Length;
        foreach (var piece in kept[from..]) next.Push(piece);
        next.Start();
        Set(Phase.Hearing);
    }

    async Task EndTurn()
    {
        if (turn is not { } said) return;
        turn = null;
        if (Push && clock() - heldAt < ShortHold)
        {
            said.Cancel();
            Tell("Hold the button the whole time you talk.");
            Listen();
            return;
        }
        Set(Phase.Writing);
        string? problem = await said.Finish();
        if (Now != Phase.Writing) return;
        string text = said.Text.Trim();
        if (text.Length == 0)
        {
            Tell(problem ?? "Oracle didn’t catch that. Try again.");
            Listen();
            return;
        }
        if (said.Language.Length > 0) language = said.Language;
        await SendTurn(text);
    }

    async Task SendTurn(string text)
    {
        var mine = answer = new Answer();
        Set(Phase.Thinking);
        // A reply that was just interrupted needs a moment to stop.
        for (int i = 0; chat.Replying && i < 60; i++)
        {
            await pause(100, default);
            if (!Active || answer != mine) return;
        }
        if (chat.Problem(text) is { Length: > 0 } problem)
        {
            answer = null;
            Tell(problem);
            Listen();
            return;
        }
        mine.Sent = true;
        await chat.Send(text);
        mine.Returned = true;
        Abandon();
    }

    // The reply ended without a last word, for example because the connection was lost.
    void Abandon()
    {
        if (!Active || answer is not { Returned: true, Done: false } || chat.Replying) return;
        answer = null;
        speaker.End();
        if (!speaker.Pending) Listen();
    }

    // The reply so far. Called while it is being written, and once more when it is finished.
    internal void Reply(string text, bool finished, string problem = "")
    {
        if (!Active || answer is not { Done: false, Sent: true } mine) return;
        var sentences = VoiceRules.Sentences(text, finished);
        if (voiceless != null && voiceless == language) mine.Said = sentences.Count;
        while (mine.Said < sentences.Count) speaker.Say(sentences[mine.Said++], language);
        if (!finished) return;
        mine.Done = true;
        if (text.Trim().Length == 0) Tell(problem.Length > 0 ? problem : "There is no reply to read. Check the chat.");
        speaker.End();
        if (!speaker.Pending) AfterReply(mine);
    }

    // Something about the chat changed: it asks for a yes or no, or the reply can't be followed.
    internal void Refresh()
    {
        if (!Active) return;
        Abandon();
        Changed?.Invoke();
    }

    void Interrupt()
    {
        answer = null;
        if (Now is Phase.Speaking or Phase.Thinking) Set(Muted ? Phase.Paused : Phase.Listening);
        speaker.Stop();
        if (chat.Replying) _ = chat.Stop();
    }

    void Listen(bool afterSpeech = false)
    {
        if (!Active) return;
        detector.Reset();
        if (afterSpeech)
        {
            recent.Clear(); recentBytes = 0;
            quietUntil = clock() + AfterSpeech;
        }
        Set(Muted ? Phase.Paused : Phase.Listening);
    }

    void Drained()
    {
        if (!Active) return;
        if (answer is { Done: true } mine) AfterReply(mine);
        else if (answer == null && Now is Phase.Speaking or Phase.Thinking) Listen(true);
        else if (Now == Phase.Speaking) Set(Phase.Thinking);
    }

    void AfterReply(Answer done)
    {
        if (answer != done) return;
        answer = null;
        Listen(true);
    }

    void Set(Phase next)
    {
        if (Now == next) return;
        Now = next;
        detector.Strict = next is Phase.Speaking or Phase.Thinking;
        if (next is not (Phase.Hearing or Phase.Writing)) Caption = "";
        if (next is not (Phase.Listening or Phase.Hearing or Phase.Speaking)) Level = 0;
        Changed?.Invoke();
    }

    void SetLevel(double level) { Level = level; LevelChanged?.Invoke(); }

    async void Tell(string text)
    {
        int mine = ++notes;
        Note = text;
        Changed?.Invoke();
        if (text.Length == 0) return;
        await pause(4500, default);
        if (mine != notes || !Active) return;
        Note = "";
        Changed?.Invoke();
    }
}
