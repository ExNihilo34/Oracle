using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Threading;

namespace OracleWindows;

// Sound through Windows itself (winmm), without another library. Nothing here writes a file.
static class Wave
{
    [StructLayout(LayoutKind.Sequential, Pack = 2)]
    internal struct Format
    {
        internal ushort Tag, Channels;
        internal uint Rate, BytesPerSecond;
        internal ushort Align, Bits, Extra;
        internal static Format Pcm(int rate, int channels = 1) => new()
        {
            Tag = 1, Channels = (ushort)channels, Rate = (uint)rate, Bits = 16,
            Align = (ushort)(2 * channels), BytesPerSecond = (uint)(rate * 2 * channels)
        };
    }
    [StructLayout(LayoutKind.Sequential)]
    internal struct Header
    {
        internal IntPtr Data;
        internal uint Length, Recorded;
        internal IntPtr User;
        internal uint Flags, Loops;
        internal IntPtr Next, Reserved;
    }
    internal const uint Mapper = uint.MaxValue, ByEvent = 0x50000, Done = 1, Begin = 4, Finish = 8;
    [DllImport("winmm.dll")] internal static extern uint waveOutOpen(out IntPtr handle, uint device, in Format format, IntPtr signal, IntPtr instance, uint flags);
    [DllImport("winmm.dll")] internal static extern uint waveOutPrepareHeader(IntPtr handle, IntPtr header, uint size);
    [DllImport("winmm.dll")] internal static extern uint waveOutUnprepareHeader(IntPtr handle, IntPtr header, uint size);
    [DllImport("winmm.dll")] internal static extern uint waveOutWrite(IntPtr handle, IntPtr header, uint size);
    [DllImport("winmm.dll")] internal static extern uint waveOutReset(IntPtr handle);
    [DllImport("winmm.dll")] internal static extern uint waveOutClose(IntPtr handle);
    [DllImport("winmm.dll")] internal static extern uint waveInGetNumDevs();
    [DllImport("winmm.dll")] internal static extern uint waveInOpen(out IntPtr handle, uint device, in Format format, IntPtr signal, IntPtr instance, uint flags);
    [DllImport("winmm.dll")] internal static extern uint waveInPrepareHeader(IntPtr handle, IntPtr header, uint size);
    [DllImport("winmm.dll")] internal static extern uint waveInUnprepareHeader(IntPtr handle, IntPtr header, uint size);
    [DllImport("winmm.dll")] internal static extern uint waveInAddBuffer(IntPtr handle, IntPtr header, uint size);
    [DllImport("winmm.dll")] internal static extern uint waveInStart(IntPtr handle);
    [DllImport("winmm.dll")] internal static extern uint waveInReset(IntPtr handle);
    [DllImport("winmm.dll")] internal static extern uint waveInClose(IntPtr handle);
    internal static readonly uint HeaderSize = (uint)Marshal.SizeOf<Header>();

    internal static string MicrophoneProblem(uint code) => waveInGetNumDevs() == 0 || code is 2 or 6
        ? "No microphone was found. Plug one in or check your sound settings, then try again."
        : code == 4 ? "The microphone is in use by another program. Close it, then try again."
        : "Oracle can’t use the microphone. Allow desktop apps in Windows Settings → Privacy & security → Microphone, then try again.";

    // One block of memory for the header and its samples.
    internal static IntPtr Block(int bytes, uint flags = 0, uint loops = 0)
    {
        var block = Marshal.AllocHGlobal((int)HeaderSize + bytes);
        Marshal.StructureToPtr(new Header { Data = block + (int)HeaderSize, Length = (uint)bytes, Flags = flags, Loops = loops }, block, false);
        return block;
    }

    // The samples of a WAV and their format. Only what Oracle's voice sends: 16-bit PCM.
    internal static (Format Format, int Start, int Length) Read(byte[] wav)
    {
        static bool Is(ReadOnlySpan<byte> at, ReadOnlySpan<byte> name) => at.Length >= 4 && at[..4].SequenceEqual(name);
        if (wav.Length < 44 || !Is(wav, "RIFF"u8) || !Is(wav.AsSpan(8), "WAVE"u8)) throw new InvalidDataException();
        Format? format = null;
        for (long at = 12; at + 8 <= wav.Length;)
        {
            var chunk = wav.AsSpan((int)at);
            uint size = BitConverter.ToUInt32(chunk[4..]);
            if (Is(chunk, "fmt "u8) && size >= 16 && chunk.Length >= 24)
            {
                int channels = BitConverter.ToUInt16(chunk[10..]), rate = (int)BitConverter.ToUInt32(chunk[12..]);
                if (BitConverter.ToUInt16(chunk[8..]) is not (1 or 0xFFFE) || BitConverter.ToUInt16(chunk[22..]) != 16 ||
                    channels is < 1 or > 2 || rate is < 8000 or > 48000) throw new InvalidDataException();
                format = Format.Pcm(rate, channels);
            }
            else if (Is(chunk, "data"u8) && format is { } known)
            {
                // A stream may leave the size open. Never read past the end.
                int length = (int)Math.Min(size, wav.Length - at - 8);
                return (known, (int)at + 8, length - length % known.Align);
            }
            at += 8L + size + size % 2;
        }
        throw new InvalidDataException();
    }
}

internal sealed class WaveSound(Dispatcher window) : ISound
{
    public Task Play(byte[] wav, Action<double> level, CancellationToken token) =>
        Task.Factory.StartNew(() => PlayNow(wav, level, token), token, TaskCreationOptions.LongRunning, TaskScheduler.Default);

    void PlayNow(byte[] wav, Action<double> level, CancellationToken token)
    {
        Wave.Format format; int start, length;
        try { (format, start, length) = Wave.Read(wav); }
        catch (InvalidDataException) { throw new Notice("Oracle’s voice sent something this PC can’t play."); }
        if (length == 0) return;
        using var signal = new AutoResetEvent(false);
        if (Wave.waveOutOpen(out var speaker, Wave.Mapper, format, signal.SafeWaitHandle.DangerousGetHandle(), 0, Wave.ByEvent) != 0)
            throw new Notice("No loudspeaker or headphones could be used. Check your sound settings.");
        var block = Wave.Block(length);
        try
        {
            Marshal.Copy(wav, start, block + (int)Wave.HeaderSize, length);
            if (Wave.waveOutPrepareHeader(speaker, block, Wave.HeaderSize) != 0 || Wave.waveOutWrite(speaker, block, Wave.HeaderSize) != 0)
                throw new Notice("The sound could not be played. Check your sound settings.");
            var clock = Stopwatch.StartNew();
            double seconds = length / (double)format.BytesPerSecond;
            int step = (int)(format.BytesPerSecond / 20) / format.Align * format.Align;
            while ((Marshal.PtrToStructure<Wave.Header>(block).Flags & Wave.Done) == 0)
            {
                token.ThrowIfCancellationRequested();
                // A device that was unplugged may never report the end.
                if (clock.Elapsed.TotalSeconds > seconds + 5) break;
                int at = (int)Math.Min(length - 1, clock.Elapsed.TotalSeconds * format.BytesPerSecond) / format.Align * format.Align;
                double loud = VoiceRules.Level(wav.AsSpan(start + at, Math.Min(step, length - at)));
                window.BeginInvoke(level, loud);
                signal.WaitOne(50);
            }
        }
        finally
        {
            Wave.waveOutReset(speaker);
            Wave.waveOutUnprepareHeader(speaker, block, Wave.HeaderSize);
            Wave.waveOutClose(speaker);
            Marshal.FreeHGlobal(block);
        }
    }
}

// The microphone as 16 kHz mono 16-bit samples. Prefers the part of Windows that calls use, which
// takes the loudspeakers' sound out again, and falls back to plain recording.
internal sealed class WindowsMicrophone(Dispatcher window, bool cancelEcho) : IMicrophone
{
    volatile bool stopping;
    Thread? thread;
    Action<byte[]>? heard;
    Action<string>? failed;
    public bool CancelsEcho { get; private set; }

    public void Start(Action<byte[]> heard, Action<string> failed)
    {
        this.heard = heard; this.failed = failed;
        // Not disposed here: a slow device may still report after this gave up on it.
        var ready = new ManualResetEventSlim();
        string? problem = null;
        thread = new Thread(() => Record(message => { problem = message; ready.Set(); })) { IsBackground = true, Name = "Oracle microphone" };
        thread.Start();
        if (!ready.Wait(TimeSpan.FromSeconds(6))) problem = "The microphone did not start. Check your sound settings, then try again.";
        if (problem == null) return;
        Dispose();
        throw new Notice(problem);
    }

    public void Dispose()
    {
        stopping = true;
        if (thread is { } was && was != Thread.CurrentThread) was.Join(1500);
    }

    void Give(byte[] pcm)
    {
        if (!stopping) window.BeginInvoke(() => { if (!stopping) heard!(pcm); });
    }

    void Record(Action<string?> started)
    {
        bool running = false;
        void Started() { running = true; started(null); }
        try
        {
            if (cancelEcho && EchoCanceller.Open() is { } canceller)
                using (canceller)
                {
                    CancelsEcho = true;
                    Started();
                    if (canceller.Run(Give, () => stopping)) return;
                    // It stopped by itself, for example because the headphones were unplugged.
                    CancelsEcho = false;
                }
            Plain(Started);
        }
        catch (Exception problem)
        {
            // On its own thread nothing else would catch this, and the whole app would close.
            string message = problem is Notice ? problem.Message : Wave.MicrophoneProblem(0);
            if (!running) started(message);
            else if (!stopping) window.BeginInvoke(() => { if (!stopping) failed!(message); });
        }
    }

    void Plain(Action started)
    {
        const int Pieces = 6, Bytes = VoiceRules.Rate / 20 * 2;
        using var signal = new AutoResetEvent(false);
        uint code = Wave.waveInOpen(out var microphone, Wave.Mapper, Wave.Format.Pcm(VoiceRules.Rate),
            signal.SafeWaitHandle.DangerousGetHandle(), 0, Wave.ByEvent);
        if (code != 0) throw new Notice(Wave.MicrophoneProblem(code));
        var blocks = new IntPtr[Pieces];
        try
        {
            for (int i = 0; i < Pieces; i++)
            {
                blocks[i] = Wave.Block(Bytes);
                Check(Wave.waveInPrepareHeader(microphone, blocks[i], Wave.HeaderSize));
                Check(Wave.waveInAddBuffer(microphone, blocks[i], Wave.HeaderSize));
            }
            Check(Wave.waveInStart(microphone));
            started();
            var last = Stopwatch.StartNew();
            for (int next = 0; !stopping;)
            {
                signal.WaitOne(100);
                while (!stopping && Marshal.PtrToStructure<Wave.Header>(blocks[next]) is var header && (header.Flags & Wave.Done) != 0)
                {
                    var pcm = new byte[Math.Min(header.Recorded, Bytes)];
                    Marshal.Copy(header.Data, pcm, 0, pcm.Length);
                    Check(Wave.waveInAddBuffer(microphone, blocks[next], Wave.HeaderSize));
                    Give(pcm);
                    last.Restart();
                    next = (next + 1) % Pieces;
                }
                if (last.Elapsed.TotalSeconds > 4) throw new Notice("The microphone stopped. Check that it is still connected, then try again.");
            }
        }
        finally
        {
            Wave.waveInReset(microphone);
            foreach (var block in blocks)
                if (block != 0) { Wave.waveInUnprepareHeader(microphone, block, Wave.HeaderSize); Marshal.FreeHGlobal(block); }
            Wave.waveInClose(microphone);
        }
        static void Check(uint code) { if (code != 0) throw new Notice(Wave.MicrophoneProblem(code)); }
    }
}
