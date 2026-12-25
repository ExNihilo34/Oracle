using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

// Moves with the loudness of what the microphone hears, or of what Oracle says.
public sealed class VoiceMeter : FrameworkElement
{
    const int Bars = 12;
    readonly double[] levels = new double[Bars];
    internal void Add(double level)
    {
        Array.Copy(levels, 1, levels, 0, Bars - 1);
        levels[^1] = level;
        InvalidateVisual();
    }
    internal void Clear() { Array.Clear(levels); InvalidateVisual(); }
    protected override void OnRender(DrawingContext dc)
    {
        var brush = SystemParameters.HighContrast ? SystemColors.WindowTextBrush : (Brush)FindResource("Mint");
        for (int i = 0; i < Bars; i++)
        {
            double h = 3 + levels[i] * (ActualHeight - 3);
            dc.DrawRoundedRectangle(brush, null, new Rect((i + .5) * ActualWidth / Bars - 1.2, (ActualHeight - h) / 2, 2.4, h), 1.2, 1.2);
        }
    }
}

// Voice, one of the things every Oracle app keeps: speak instead of typing, talk with Oracle and
// hear it answer, and Read aloud (ChatMedia.cs). All of it runs on this PC. The conversation is in
// src/Talk.cs; here are the buttons, and the chat it takes place in.
public partial class MainWindow : ITalkChat
{
    sealed record Dictation(VoiceTurn Turn, IMicrophone Microphone, string Before, string After, Conversation Chat)
    {
        internal bool Finishing;
    }
    readonly VoiceService voice;
    // A test puts a recording in place of the microphone and hears what would be played.
    internal Func<bool, IMicrophone> NewMicrophone;
    internal ISound Sound;
    Dictation? dictation;
    Talk? talk;
    bool talkWeb, startingVoice;
    readonly DispatcherTimer voiceClock = new() { Interval = TimeSpan.FromMilliseconds(250) };
    readonly DispatcherTimer voiceInstall = new() { Interval = TimeSpan.FromSeconds(2) };
    VoiceStatus VoiceNow => connected && toolsState is { } state ? state.Voice : VoiceStatus.None;
    bool Writable => !current.Earlier && !current.Archived;

    // In a very narrow window the model’s name needs the place. Separate search is also in the
    // sidebar and the command palette, and a conversation can't begin during a reply anyway.
    void FitVoice(double width)
    {
        TalkButton.Visibility = VoiceStatus.Shown(VoiceNow.Talk) && Writable && UsingService && !current.Temporary &&
            !(Busy && width is > 0 and < 470) ? Visibility.Visible : Visibility.Collapsed;
        if (width <= 0) return;
        bool voice = MicButton.Visibility == Visibility.Visible;
        SeparateSearchLabel.Visibility = width >= (voice ? 900 : 657) ? Visibility.Visible : Visibility.Collapsed;
        if (voice && width < 470)
            SearchButton.Visibility = Visibility.Collapsed;
        else if (!Busy || UsingService) SearchButton.Visibility = Visibility.Visible;
    }

    void VoiceControls()
    {
        var now = VoiceNow;
        bool speaks = dictation != null || talk != null;
        MicButton.Visibility = VoiceStatus.Shown(now.Dictate) && Writable ? Visibility.Visible : Visibility.Collapsed;
        MicButton.IsEnabled = !speaks && !startingVoice && (!Busy || responding);
        TalkButton.IsEnabled = !speaks && !startingVoice && !Busy && !sharedPending;
        MicButton.ToolTip = now.Dictate == "wait" ? $"Getting voice typing ready… {now.Voice!.Progress:P0}" : "Speak instead of typing  ·  Ctrl+Shift+D";
        TalkButton.ToolTip = now.Talk == "wait" ? $"Getting voice conversations ready… {now.Progress:P0}" : "Talk with Oracle and hear it answer  ·  Ctrl+Shift+T";
        FitVoice(ComposerTools.ActualWidth);
        if (dictation != null) { Draft.IsReadOnly = true; Send.IsEnabled = !dictation.Finishing; }
        // Follows a download until it is done, whoever started it.
        voiceInstall.IsEnabled = !exiting && loaded && (now.Dictate == "wait" || now.ReadAloud == "wait") && Application.Current is not App { LayoutOnly: true };
        if (talk is { } conversation)
        {
            if (talkChatOf != current || !connected && !Busy) conversation.End(connected ? "" : "The connection to Oracle was lost.");
            else conversation.Refresh();
        }
    }

    void ShowVoice()
    {
        VoiceBar.Visibility = dictation != null || talk != null ? Visibility.Visible : Visibility.Collapsed;
        if (dictation is { } said)
        {
            VoiceTitle.Text = said.Finishing ? "Writing it down…" : $"Listening…   {VoiceRules.Clock(said.Turn.Seconds)}";
            VoiceHint.Text = !said.Finishing && !said.Turn.Answered && said.Turn.Seconds > 2.5 ? "Loading the voice model…"
                : "Your words appear in the message box. Nothing leaves this PC.";
            VoiceMain.Content = "Keep the text"; VoiceMain.Visibility = Visibility.Visible; VoiceMain.IsEnabled = !said.Finishing;
            VoiceMain.ToolTip = "Stop listening and keep the text  ·  Enter";
            VoiceMute.Visibility = Visibility.Collapsed;
            VoiceEnd.Content = "Cancel"; VoiceEnd.ToolTip = "Drop what was said  ·  Esc";
            AutomationProperties.SetName(VoiceEnd, "Cancel dictation");
        }
        else if (talk is { } now)
        {
            if (VoiceTitle.Text != now.Title) VoiceTitle.Text = now.Title;
            VoiceHint.Text = now.Hint;
            VoiceMain.Content = now.Action.Length > 0 ? now.Action : "Send now";
            VoiceMain.Visibility = now.Action.Length > 0 && !replyAsks ? Visibility.Visible : Visibility.Hidden;
            VoiceMain.IsEnabled = now.Now is not (Talk.Phase.Starting or Talk.Phase.Writing);
            VoiceMain.ToolTip = now.Push ? "Hold while you talk  ·  Space" : null;
            VoiceMute.Visibility = now.Push ? Visibility.Collapsed : Visibility.Visible;
            VoiceMute.IsChecked = now.Muted;
            VoiceMute.ToolTip = now.Muted ? "Turn the microphone back on" : "Turn the microphone off";
            AutomationProperties.SetName(VoiceMute, (string)VoiceMute.ToolTip);
            VoiceEnd.Content = "End"; VoiceEnd.ToolTip = "End the conversation  ·  Esc";
            AutomationProperties.SetName(VoiceEnd, "End conversation");
        }
        else VoiceMeter.Clear();
    }

    // What has to be there first: asks once before downloading, and says why it can't.
    async Task<bool> VoiceReady(string action, string what, string[] missing)
    {
        switch (action)
        {
            case "ready": return true;
            case "wait": SetStatus($"Oracle is still getting {what} ready… {VoiceNow.Progress:P0}"); return false;
            case "off": SetStatus("Voice is switched off in Oracle’s settings (Settings → Voice).", true); return false;
            case "unavailable":
                SetStatus((VoiceNow.Voice?.Message is { Length: > 0 } why ? why : VoiceNow.Speech?.Message) is { Length: > 0 } reason
                    ? reason : "Voice isn’t available on this PC.", true);
                return false;
        }
        if (!Sheet.Confirm(this, $"Set up {what}?", $"Oracle downloads {VoiceNow.Parts(missing)} to this PC once. " +
            "Your voice is understood, and Oracle’s voice made, on this PC. The sound never leaves it.", "Download")) return false;
        try
        {
            foreach (string part in missing) await voice.Install(part, lifetime.Token);
            if (exiting) return false;
            await RefreshVoice();
            SetStatus($"Getting {what} ready…");
        }
        catch (Exception e) when (e is Notice or OperationCanceledException or ObjectDisposedException)
        { if (!exiting) SetStatus(Friendly(e), true); }
        return false;
    }

    async Task RefreshVoice()
    {
        var before = VoiceNow;
        try
        {
            var now = await voice.Status(lifetime.Token);
            if (exiting || toolsState == null) return;
            toolsState = toolsState with { Voice = now };
            if (before.Dictate == "wait" && now.Dictate == "ready") SetStatus("Voice typing is ready. Choose the microphone and talk.");
            if (before.Talk == "wait" && now.Talk == "ready") SetStatus("Voice conversations are ready.");
            foreach (var part in new[] { now.Voice, now.Speech })
                if (part is { State: "failed", Message.Length: > 0 }) SetStatus(part.Message, true);
            Controls();
        }
        catch (Exception e) when (e is Notice or OperationCanceledException or ObjectDisposedException) { }
    }

    // ------------------------------------------------------------------ speak instead of typing

    async void Dictate(object? sender, RoutedEventArgs? e)
    {
        if (dictation != null) { await FinishDictation(false); return; }
        if (!loaded || exiting || OnPage || startingVoice || talk != null || !MicButton.IsEnabled || MicButton.Visibility != Visibility.Visible) return;
        if (!await VoiceReady(VoiceNow.Dictate, "voice typing", ["voice"]) || dictation != null || talk != null) return;
        StopSpeech();
        var turn = new VoiceTurn(voice);
        var microphone = NewMicrophone(false);
        int from = Draft.SelectionStart;
        var mine = new Dictation(turn, microphone, Draft.Text[..from], Draft.Text[(from + Draft.SelectionLength)..], current);
        turn.Changed = () => { if (dictation == mine) ShowSpoken(mine); };
        // The service ended it: what was understood stays in the box.
        turn.Failed = message => { if (dictation == mine) { CloseDictation(mine, true); SetStatus(message, true); } };
        startingVoice = true;
        try
        {
            microphone.Start(pcm =>
            {
                if (dictation != mine) return;
                turn.Push(pcm);
                VoiceMeter.Add(VoiceRules.Level(pcm));
            }, message => { if (dictation == mine) { SetStatus(message, true); _ = FinishDictation(false); } });
        }
        catch (Notice problem) { microphone.Dispose(); SetStatus(problem.Message, true); return; }
        finally { startingVoice = false; }
        dictation = mine;
        turn.Start();
        voiceClock.Start();
        SetStatus("Listening. Enter keeps the text, Esc cancels.");
        ShowVoice(); Controls();
        Draft.Focus();
    }

    void ShowSpoken(Dictation said)
    {
        if (current != said.Chat) return;
        var (text, caret) = VoiceRules.Compose(said.Before, said.After, said.Turn.Text);
        if (text.Length > Draft.MaxLength) text = text[..Draft.MaxLength];
        if (Draft.Text != text) Draft.Text = text;
        Draft.CaretIndex = Math.Min(caret, text.Length);
        ShowVoice();
    }

    async Task FinishDictation(bool send)
    {
        if (dictation is not { Finishing: false } said) return;
        said.Finishing = true;
        said.Microphone.Dispose();
        ShowVoice(); Controls();
        string? problem = await said.Turn.Finish();
        if (dictation != said) return;
        CloseDictation(said, true);
        if (exiting) return;
        if (problem != null) SetStatus(problem, true);
        else if (said.Turn.Text.Length == 0) SetStatus("Oracle didn’t catch that. Try again.", true);
        else
        {
            SetStatus("Check the text, then press Enter to send.");
            if (send && current == said.Chat) SendOrStop(null, null);
        }
    }

    void CancelDictation()
    {
        if (dictation is not { } said) return;
        said.Turn.Cancel();
        CloseDictation(said, false);
        SetStatus("Dictation cancelled. Your draft is as it was.");
    }

    void CloseDictation(Dictation said, bool keep)
    {
        said.Microphone.Dispose();
        dictation = null;
        voiceClock.Stop();
        if (exiting) return;
        if (current == said.Chat)
        {
            if (keep) ShowSpoken(said);
            else { Draft.Text = said.Before + said.After; Draft.CaretIndex = said.Before.Length; }
        }
        ShowVoice(); Controls();
        if (current == said.Chat && !OnPage) Draft.Focus();
    }

    // ------------------------------------------------------------------ talk with Oracle

    Conversation? talkChatOf;

    async void StartTalk(object? sender, RoutedEventArgs? e)
    {
        if (talk != null) { talk.End(); return; }
        if (!loaded || exiting || OnPage || startingVoice || dictation != null || !TalkButton.IsEnabled || TalkButton.Visibility != Visibility.Visible) return;
        var missing = VoiceNow.Missing;
        if (!await VoiceReady(VoiceNow.Talk, "voice conversations", missing)) return;
        if (((ITalkChat)this).Problem("") is { Length: > 0 } problem) { SetStatus(problem, true); return; }
        // Asked once for the whole conversation, not before every answer.
        bool web = Web.IsEnabled && Web.IsChecked == true;
        if (web && !Sheet.Confirm(this, "Allow web search in this conversation?",
            "Oracle may send search terms based on what you say to public search providers, until you end the conversation.", "Allow search")) return;
        startingVoice = true;
        try
        {
            var chat = current;
            var habits = (Push: false, Interrupt: true);
            try { habits = await voice.Habits(lifetime.Token); }
            catch (Exception error) when (error is Notice or OperationCanceledException) { }
            if (exiting || current != chat || OnPage || Busy || talk != null || dictation != null) return;
            StopSpeech();
            talkWeb = web; talkChatOf = chat;
            var next = new Talk(voice, NewMicrophone(true), Sound, this, habits.Push, habits.Interrupt);
            next.Changed = () => { if (talk == next) ShowVoice(); };
            next.LevelChanged = () => { if (talk == next) VoiceMeter.Add(next.Level); };
            next.Ended = why =>
            {
                if (talk != next) return;
                talk = null; talkChatOf = null; talkWeb = false;
                if (exiting) return;
                ShowVoice(); Controls();
                SetStatus(why.Length > 0 ? why : "Conversation ended. It stays in this chat.", why.Length > 0);
                if (!OnPage) Draft.Focus();
            };
            talk = next;
            ShowVoice(); Controls();
            SetStatus("Talk with Oracle. The sound of your voice stays on this PC. Esc ends the conversation.");
            next.Start();
            if (talk == next) VoiceMain.Focus();
        }
        finally { startingVoice = false; if (!exiting) Controls(); }
    }

    // Oracle waits for a yes or no in this chat. It stays true while the connection is being repaired.
    bool replyAsks;
    bool ITalkChat.Asking => replyAsks;
    bool ITalkChat.Replying => Busy || sharedPending || stopping;
    string ITalkChat.Problem(string text) =>
        !connected ? "Oracle is offline. Press F5 to reconnect."
        : toolsState?.Current is not { Usable: true } ? "Choose a model first."
        : Busy || sharedPending ? "The last reply is still stopping. Try again."
        : current.Waiting.Length > 0 ? "A message is waiting. Choose Send now or Remove first."
        : Privacy.Secret(text) ? "That sounded like a password or key, so it was not sent." : "";
    Task ITalkChat.Send(string text) => SendShared(false, text);
    async Task ITalkChat.Stop()
    {
        if (Busy) await StopOperationAsync();
        else if (sharedPending) await StopPendingAsync(true);
    }

    // The reply on the screen, also for a conversation.
    void HearReply(OracleChat snapshot)
    {
        if (talk == null || talkChatOf != current || current.Turns.LastOrDefault() is not { Role: "assistant" } reply) return;
        talk.Reply(reply.Text, !snapshot.Pending, reply.Reason);
    }

    void VoiceMainPressed(object sender, RoutedEventArgs e)
    {
        if (dictation != null) _ = FinishDictation(false);
        else talk?.Press();
    }
    void VoiceHold(object sender, MouseButtonEventArgs e) { if (talk is { Push: true }) talk.Hold(); }
    void VoiceRelease(object sender, RoutedEventArgs e) => talk?.Release();
    void VoiceKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key != Key.Space || talk is not { Push: true }) return;
        if (!e.IsRepeat) talk.Hold();
        e.Handled = true;
    }
    void VoiceKeyUp(object sender, KeyEventArgs e)
    {
        if (e.Key != Key.Space || talk is not { Push: true }) return;
        talk.Release();
        e.Handled = true;
    }
    void MuteVoice(object sender, RoutedEventArgs e) { talk?.Mute(); ShowVoice(); }
    void EndVoice(object? sender, RoutedEventArgs? e)
    {
        if (dictation != null) CancelDictation(); else talk?.End();
    }

    // The keys that mean something else while somebody speaks. true: handled.
    bool VoiceKey(Key key, ModifierKeys mods, bool repeat)
    {
        if (mods == (ModifierKeys.Control | ModifierKeys.Shift) && key is (Key.D or Key.T))
        {
            if (!repeat) { if (key == Key.D) Dictate(null, null); else StartTalk(null, null); }
            return true;
        }
        if (mods != ModifierKeys.None) return false;
        if (key == Key.Escape && (dictation != null || talk != null)) { if (!repeat) EndVoice(null, null); return true; }
        if (key == Key.Enter && dictation != null) { if (!repeat) _ = FinishDictation(false); return true; }
        return false;
    }

    void CloseVoice()
    {
        voiceClock.Stop(); voiceInstall.Stop();
        if (dictation is { } said) { said.Turn.Cancel(); said.Microphone.Dispose(); dictation = null; }
        talk?.End();
        reader.Stop();
    }
}

// Read aloud uses whatever the window plays sound with, so that a test can listen in.
sealed class Playing(MainWindow window) : ISound
{
    public Task Play(byte[] wav, Action<double> level, CancellationToken token) => window.Sound.Play(wav, level, token);
}
