using System.IO;

namespace OracleWindows;

// Something said, from the first word to the last: a dictation into the message box, or one turn of
// a conversation. The sound goes to Oracle on this PC about once a second, and the text comes back
// while the person is still talking. Used from one thread; only Push may come from another.
internal sealed class VoiceTurn(IVoiceService api, Func<int, CancellationToken, Task>? pause = null)
{
    const int Most = 24 * VoiceRules.Rate * 2; // The service takes 25 seconds in one piece.
    internal const string Lost = "Voice typing lost the connection to Oracle. The text so far is kept.";
    readonly Func<int, CancellationToken, Task> pause = pause ?? Task.Delay;
    readonly Lock gate = new();
    readonly MemoryStream audio = new();
    readonly CancellationTokenSource dropped = new(), ending = new();
    (int Number, byte[] Audio, bool Final)? pending;
    string id = "";
    string? problem;
    int sent;
    long bytes;
    Task running = Task.CompletedTask;

    internal string Text { get; private set; } = "";
    internal string Language { get; private set; } = "";
    internal bool Answered { get; private set; }
    internal bool Over { get; private set; }
    internal double Seconds { get { lock (gate) return bytes / (2.0 * VoiceRules.Rate); } }
    internal Action? Changed;
    // The service ended it by itself. What was understood until then is in Text.
    internal Action<string>? Failed;

    internal void Push(byte[] pcm)
    {
        lock (gate)
        {
            if (Over || ending.IsCancellationRequested) return;
            audio.Write(pcm);
            bytes += pcm.Length;
        }
    }

    internal void Start() => running = Run();

    async Task Run()
    {
        try
        {
            // Not stopped half way: a dictation nobody knows about would stay open on the service.
            id = await api.Open(default);
            if (Over) { await api.Drop(id); return; }
            while (!ending.IsCancellationRequested)
            {
                try { await pause(900, ending.Token); } catch (OperationCanceledException) { break; }
                if (Over) return;
                await Send(false);
            }
        }
        catch (OperationCanceledException) when (Over) { }
        catch (Notice trouble) { End(trouble.Message); }
    }

    void End(string message)
    {
        if (Over) return;
        Over = true;
        problem = message;
        Failed?.Invoke(message);
    }

    // The person is done: sends the rest and waits for the whole text. Returns what went wrong, or null.
    internal async Task<string?> Finish()
    {
        ending.Cancel();
        await running;
        if (Over) return problem;
        try { problem = await Send(true); }
        catch (OperationCanceledException) when (Over) { }
        Over = true;
        if (problem != null) await api.Drop(id);
        return problem;
    }

    internal void Cancel()
    {
        if (Over) return;
        Over = true;
        ending.Cancel(); dropped.Cancel();
        if (id.Length > 0) _ = api.Drop(id);
    }

    async Task<string?> Send(bool final)
    {
        while (true)
        {
            if (pending == null)
            {
                lock (gate)
                {
                    var all = audio.ToArray();
                    if (all.Length == 0 && !final) return null;
                    var piece = all.Length <= Most ? all : all[..Most];
                    audio.SetLength(0);
                    audio.Write(all, piece.Length, all.Length - piece.Length);
                    pending = (++sent, piece, final && piece.Length == all.Length);
                }
            }
            var (number, sound, last) = pending!.Value;
            for (int attempt = 1; ; attempt++)
            {
                try
                {
                    // Sent again under the same number after a lost answer, so nothing is heard twice.
                    var heard = await api.Piece(id, number, sound, last, dropped.Token);
                    if (Over) return null;
                    pending = null;
                    Answered = true;
                    Text = VoiceRules.Spoken(heard.Text, heard.Partial);
                    if (heard.Language.Length > 0) Language = heard.Language;
                    Changed?.Invoke();
                    break;
                }
                catch (Notice trouble) when (trouble.Transient)
                {
                    if (!final) return null;
                    if (attempt == 3) return Lost;
                    await pause(700, dropped.Token);
                }
                catch (Notice trouble)
                {
                    if (final) return trouble.Message;
                    End(trouble.Message);
                    return null;
                }
            }
            if (last) return null;
            lock (gate) if (!final && audio.Length < Most) return null;
        }
    }
}
