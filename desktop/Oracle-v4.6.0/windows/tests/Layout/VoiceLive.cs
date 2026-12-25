using System.Diagnostics;
using System.Windows.Threading;
using OracleWindows;

// Started by hand on a PC where Oracle runs: its real voice says a sentence, the sound goes straight
// back in as if it had been spoken, and the text comes out. Nothing is played and no chat is made.
// With --devices also this PC's own devices: half a second of pure silence is played, and the
// microphone is opened for a second. Its sound is counted and thrown away, never kept or sent.
internal static class VoiceLive
{
    const string Sentence = "The lighthouse stands at the south end of the island.";

    internal static void Run(bool devices)
    {
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try
            {
                if (devices) await Devices(); else await RoundTrip();
            }
            catch (Exception ex) { failure = ex; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw new Exception("Live voice failed", failure);
    }

    static async Task RoundTrip()
    {
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(80));
        using var api = new VoiceService(new OracleService(OracleService.DefaultPort));
        var clock = Stopwatch.StartNew();
        await api.Warm(limit.Token);
        byte[]? wav = null;
        while (wav == null)
            try { wav = await api.Say(Sentence, "", limit.Token); }
            catch (Notice busy) when (busy.Transient) { await Task.Delay(700, limit.Token); }
        double first = clock.Elapsed.TotalSeconds;
        clock.Restart();
        await api.Say(Sentence, "", limit.Token);
        double warm = clock.Elapsed.TotalSeconds;
        var (format, start, length) = Wave.Read(wav);
        var spoken = To16k(wav.AsSpan(start, length), (int)format.Rate, format.Channels);
        var turn = new VoiceTurn(api);
        turn.Start();
        for (int at = 0; at < spoken.Length; at += 1600)
        {
            turn.Push(spoken.AsSpan(at, Math.Min(1600, spoken.Length - at)).ToArray());
            await Task.Delay(50, limit.Token);
        }
        string soon = turn.Text;
        clock.Restart();
        string? problem = await turn.Finish().WaitAsync(limit.Token);
        double after = clock.Elapsed.TotalSeconds;
        static string Plain(string text) => new([.. text.ToLowerInvariant().Where(c => char.IsLetter(c) || c == ' ')]);
        if (problem != null || Plain(turn.Text).Trim() != Plain(Sentence)) throw new Exception($"Heard \"{turn.Text}\" ({problem})");
        Console.WriteLine($"Real voice: {length / (double)format.BytesPerSecond:0.0} s of speech at {format.Rate} Hz in {first:0.0} s (then {warm:0.00} s). " +
            $"While talking: \"{soon}\". {after:0.00} s after the end: \"{turn.Text}\", language {turn.Language}.");
    }

    static byte[] To16k(ReadOnlySpan<byte> pcm, int rate, int channels)
    {
        int frames = pcm.Length / 2 / channels, count = (int)((long)frames * VoiceRules.Rate / rate);
        var made = new byte[count * 2];
        for (int i = 0; i < count; i++)
        {
            double at = i * (double)rate / VoiceRules.Rate;
            int left = Math.Min((int)at, frames - 1), right = Math.Min(left + 1, frames - 1);
            double a = BitConverter.ToInt16(pcm[(left * 2 * channels)..]), b = BitConverter.ToInt16(pcm[(right * 2 * channels)..]);
            BitConverter.TryWriteBytes(made.AsSpan(2 * i), (short)(a + (b - a) * (at - left)));
        }
        return made;
    }

    static async Task Devices()
    {
        var window = Dispatcher.CurrentDispatcher;
        var silence = new byte[44 + 24000];
        "RIFF"u8.CopyTo(silence); "WAVEfmt "u8.CopyTo(silence.AsSpan(8)); "data"u8.CopyTo(silence.AsSpan(36));
        BitConverter.TryWriteBytes(silence.AsSpan(4), 36 + 24000); BitConverter.TryWriteBytes(silence.AsSpan(16), 16);
        BitConverter.TryWriteBytes(silence.AsSpan(20), (short)1); BitConverter.TryWriteBytes(silence.AsSpan(22), (short)1);
        BitConverter.TryWriteBytes(silence.AsSpan(24), 24000); BitConverter.TryWriteBytes(silence.AsSpan(28), 48000);
        BitConverter.TryWriteBytes(silence.AsSpan(32), (short)2); BitConverter.TryWriteBytes(silence.AsSpan(34), (short)16);
        BitConverter.TryWriteBytes(silence.AsSpan(40), 24000);
        var clock = Stopwatch.StartNew();
        await new WaveSound(window).Play(silence, _ => { }, default);
        double played = clock.Elapsed.TotalSeconds;
        if (played is < .4 or > 3) throw new Exception($"Half a second of silence took {played:0.0} s");
        Console.WriteLine($"Playback works: {played:0.00} s for half a second of silence.");
        foreach (bool echo in new[] { true, false })
        {
            long bytes = 0;
            string? problem = null;
            using var microphone = new WindowsMicrophone(window, echo);
            clock.Restart();
            microphone.Start(pcm => bytes += pcm.Length, message => problem = message);
            double open = clock.Elapsed.TotalSeconds;
            await Task.Delay(1000);
            clock.Restart();
            microphone.Dispose();
            Console.WriteLine($"Microphone (echo cancelling {(microphone.CancelsEcho ? "on" : "off")}): open after {open:0.00} s, " +
                $"{bytes / 32000.0:0.00} s of sound counted and thrown away, closed in {clock.Elapsed.TotalSeconds:0.00} s{(problem == null ? "" : ", " + problem)}.");
            if (bytes == 0 || problem != null || echo && !microphone.CancelsEcho) throw new Exception("The microphone did not work as expected");
        }
    }
}
