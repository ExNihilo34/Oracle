namespace OracleWindows;

internal interface ISound
{
    // Plays a WAV to its end, or until the token stops it.
    Task Play(byte[] wav, Action<double> level, CancellationToken token);
}

// Says sentences in order in Oracle's own voice. The next two are fetched while one is playing, so
// there is no gap between them. Used from one thread.
internal sealed class SentenceSpeaker(IVoiceService api, ISound sound, Func<int, CancellationToken, Task>? pause = null)
{
    const int Ahead = 2;
    readonly Func<int, CancellationToken, Task> pause = pause ?? Task.Delay;
    readonly List<(string Text, string Language, Task<byte[]?>? Sound)> queue = [];
    CancellationTokenSource? stop;
    int next;
    bool ended;

    internal bool Speaking { get; private set; }
    // Something is playing or on its way.
    internal bool Pending => running;
    internal Action<bool>? Changed;
    // Everything given so far was said, or could not be said. Not after Stop.
    internal Action? Drained;
    internal Action<double>? Level;
    // Fatal: this voice can't say it at all, for example in this language.
    internal Action<string, bool>? Failed;

    internal void Say(string sentence, string language = "")
    {
        if (stop == null)
        {
            stop = new();
            queue.Clear(); next = 0; ended = false;
            queue.Add((sentence, language, null));
            _ = Run(stop);
            return;
        }
        queue.Add((sentence, language, null));
        Fetch(stop);
        if (!running) _ = Run(stop);
    }

    // No more sentences follow.
    internal void End() { ended = true; if (!running) Clear(); }

    internal void Stop()
    {
        var was = stop;
        Clear();
        was?.Cancel();
        Tell(false);
    }

    void Clear() { stop = null; queue.Clear(); next = 0; ended = false; running = false; }

    void Tell(bool speaking)
    {
        if (Speaking == speaking) return;
        Speaking = speaking;
        if (!speaking) Level?.Invoke(0);
        Changed?.Invoke(speaking);
    }

    void Fetch(CancellationTokenSource run)
    {
        for (int i = next; i < Math.Min(queue.Count, next + 1 + Ahead); i++)
            if (queue[i].Sound == null) queue[i] = queue[i] with { Sound = Get(queue[i].Text, queue[i].Language, run) };
    }

    async Task<byte[]?> Get(string text, string language, CancellationTokenSource run)
    {
        for (int attempt = 1; ; attempt++)
        {
            try { return await api.Say(text, language, run.Token); }
            catch (OperationCanceledException) { return null; }
            catch (ObjectDisposedException) { return null; }
            catch (Notice problem)
            {
                if (stop != run) return null;
                if (!problem.Transient || attempt == 3)
                {
                    Failed?.Invoke(problem.Message, !problem.Transient);
                    return null;
                }
                try { await pause(800, run.Token); } catch (OperationCanceledException) { return null; }
            }
        }
    }

    bool running;
    async Task Run(CancellationTokenSource run)
    {
        running = true;
        while (stop == run && next < queue.Count)
        {
            Fetch(run);
            var wav = await queue[next].Sound!;
            if (stop != run) return;
            if (wav != null)
            {
                Tell(true);
                try { await sound.Play(wav, level => { if (stop == run) Level?.Invoke(level); }, run.Token); }
                catch (OperationCanceledException) { return; }
                catch (Notice problem)
                {
                    if (stop != run) return;
                    Stop();
                    Failed?.Invoke(problem.Message, true);
                    return;
                }
                if (stop != run) return;
            }
            next++;
        }
        if (stop != run) return;
        running = false;
        if (ended) Clear();
        Tell(false);
        Drained?.Invoke();
    }
}
