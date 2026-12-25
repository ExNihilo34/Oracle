using System.Diagnostics;
using System.Runtime.InteropServices;

namespace OracleWindows;

// Windows' own Voice Capture part (mfwmaaec.dll), which programs for calls use. It records the
// default microphone and takes out what the default loudspeakers play, so that a person can talk
// over Oracle and Oracle doesn't hear itself. Made and used on one background thread.
// https://learn.microsoft.com/windows/win32/medfound/voicecapturedmo
internal sealed class EchoCanceller : IDisposable
{
    static readonly Guid Part = new("745057c7-f353-4f2d-a7ee-58434477730e");
    static readonly Guid Keys = new("6f52c567-0360-4bd2-9617-ccbf1421c939");
    const int SystemMode = 2, CancelEcho = 0;
    const uint Incomplete = 0x01000000;

    readonly object source;
    readonly IMediaObject recorder;
    readonly SilentPlayback playback;
    readonly Samples samples = new(VoiceRules.Rate * 2);
    bool allocated;

    EchoCanceller(object source, SilentPlayback playback)
    {
        this.source = source; this.playback = playback;
        recorder = (IMediaObject)source;
    }

    // null: this PC can't do it, and the caller records without it.
    internal static EchoCanceller? Open()
    {
        object? source = null;
        SilentPlayback? playback = null;
        EchoCanceller? made = null;
        try
        {
            // It needs something to play all the time to compare with. Silence is enough.
            playback = new();
            source = Activator.CreateInstance(Type.GetTypeFromCLSID(Part, true)!)!;
            made = new(source, playback);
            made.Prepare();
            return made;
        }
        catch (Exception e) when (e is COMException or InvalidCastException or Notice or ArgumentException or
            UnauthorizedAccessException or NotImplementedException or TypeLoadException or System.IO.IOException)
        {
            if (made != null) made.Dispose();
            else
            {
                playback?.Dispose();
                if (source != null) Marshal.FinalReleaseComObject(source);
            }
            return null;
        }
    }

    void Prepare()
    {
        var mode = new PropertyKey { Set = Keys, Id = SystemMode };
        var value = new Value { Kind = 3, Number = CancelEcho };
        Check(((IPropertyStore)source).SetValue(ref mode, ref value));
        var format = Wave.Format.Pcm(VoiceRules.Rate);
        var memory = Marshal.AllocCoTaskMem(Marshal.SizeOf<Wave.Format>());
        try
        {
            Marshal.StructureToPtr(format, memory, false);
            var type = new MediaType
            {
                Major = new("73647561-0000-0010-8000-00aa00389b71"), Sub = new("00000001-0000-0010-8000-00aa00389b71"),
                FixedSize = 1, SampleSize = 2, Format = new("05589f81-c356-11ce-bf01-00aa0055595a"),
                FormatLength = (uint)Marshal.SizeOf<Wave.Format>(), FormatData = memory
            };
            Check(recorder.SetOutputType(0, ref type, 0));
        }
        finally { Marshal.FreeCoTaskMem(memory); }
        Check(recorder.AllocateStreamingResources());
        allocated = true;
        // The first sound shows whether it really works here.
        var wait = Stopwatch.StartNew();
        while (Take() is not { Length: > 0 })
        {
            if (wait.Elapsed.TotalSeconds > 2.5) throw new Notice("");
            Thread.Sleep(20);
        }
    }

    static void Check(int code) { if (code < 0) Marshal.ThrowExceptionForHR(code); }

    byte[] Take()
    {
        using var all = new System.IO.MemoryStream();
        uint more;
        do
        {
            samples.SetLength(0);
            var output = new OutputBuffer { Buffer = samples };
            int code = recorder.ProcessOutput(0, 1, ref output, out _);
            Check(code);
            all.Write(samples.Copy());
            more = code == 1 ? 0 : output.Status & Incomplete;
        }
        while (more != 0 && all.Length < VoiceRules.Rate * 4);
        return all.ToArray();
    }

    // true: told to stop. false: it broke off.
    internal bool Run(Action<byte[]> give, Func<bool> stop)
    {
        const int Piece = VoiceRules.Rate / 20 * 2;
        using var waiting = new System.IO.MemoryStream();
        var last = Stopwatch.StartNew();
        try
        {
            while (!stop())
            {
                var pcm = Take();
                if (pcm.Length > 0) { waiting.Write(pcm); last.Restart(); }
                else if (last.Elapsed.TotalSeconds > 4) return false;
                if (waiting.Length >= Piece) { give(waiting.ToArray()); waiting.SetLength(0); }
                Thread.Sleep(15);
            }
            return true;
        }
        catch (Exception e) when (e is COMException or InvalidCastException or ArgumentException or UnauthorizedAccessException) { return stop(); }
    }

    public void Dispose()
    {
        if (allocated) recorder.FreeStreamingResources();
        Marshal.FinalReleaseComObject(source);
        playback.Dispose();
    }

    // Plays nothing, over and over.
    sealed class SilentPlayback : IDisposable
    {
        readonly IntPtr speaker, block;
        internal SilentPlayback()
        {
            var format = Wave.Format.Pcm(48000);
            if (Wave.waveOutOpen(out speaker, Wave.Mapper, format, 0, 0, 0) != 0) throw new Notice("");
            int bytes = (int)format.BytesPerSecond / 2;
            block = Wave.Block(bytes, Wave.Begin | Wave.Finish, uint.MaxValue);
            Marshal.Copy(new byte[bytes], 0, block + (int)Wave.HeaderSize, bytes);
            if (Wave.waveOutPrepareHeader(speaker, block, Wave.HeaderSize) == 0 && Wave.waveOutWrite(speaker, block, Wave.HeaderSize) == 0) return;
            Dispose();
            throw new Notice("");
        }
        public void Dispose()
        {
            Wave.waveOutReset(speaker);
            Wave.waveOutUnprepareHeader(speaker, block, Wave.HeaderSize);
            Wave.waveOutClose(speaker);
            Marshal.FreeHGlobal(block);
        }
    }

    [ComImport, Guid("d8ad0f58-5494-4102-97c5-ec798e59bcf4"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMediaObject
    {
        [PreserveSig] int GetStreamCount(out uint inputs, out uint outputs);
        [PreserveSig] int GetInputStreamInfo(uint stream, out uint flags);
        [PreserveSig] int GetOutputStreamInfo(uint stream, out uint flags);
        [PreserveSig] int GetInputType(uint stream, uint index, IntPtr type);
        [PreserveSig] int GetOutputType(uint stream, uint index, IntPtr type);
        [PreserveSig] int SetInputType(uint stream, ref MediaType type, uint flags);
        [PreserveSig] int SetOutputType(uint stream, ref MediaType type, uint flags);
        [PreserveSig] int GetInputCurrentType(uint stream, IntPtr type);
        [PreserveSig] int GetOutputCurrentType(uint stream, IntPtr type);
        [PreserveSig] int GetInputSizeInfo(uint stream, out uint size, out uint lookahead, out uint alignment);
        [PreserveSig] int GetOutputSizeInfo(uint stream, out uint size, out uint alignment);
        [PreserveSig] int GetInputMaxLatency(uint stream, out long latency);
        [PreserveSig] int SetInputMaxLatency(uint stream, long latency);
        [PreserveSig] int Flush();
        [PreserveSig] int Discontinuity(uint stream);
        [PreserveSig] int AllocateStreamingResources();
        [PreserveSig] int FreeStreamingResources();
        [PreserveSig] int GetInputStatus(uint stream, out uint flags);
        [PreserveSig] int ProcessInput(uint stream, IMediaBuffer buffer, uint flags, long time, long length);
        [PreserveSig] int ProcessOutput(uint flags, uint count, ref OutputBuffer buffers, out uint status);
        [PreserveSig] int Lock(int locked);
    }

    [ComImport, Guid("59eff8b9-938c-4a26-82f2-95cb84cdc837"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IMediaBuffer
    {
        [PreserveSig] int SetLength(int length);
        [PreserveSig] int GetMaxLength(out int length);
        [PreserveSig] int GetBufferAndLength(IntPtr buffer, IntPtr length);
    }

    [ComImport, Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore
    {
        [PreserveSig] int GetCount(out uint count);
        [PreserveSig] int GetAt(uint index, out PropertyKey key);
        [PreserveSig] int GetValue(ref PropertyKey key, out Value value);
        [PreserveSig] int SetValue(ref PropertyKey key, ref Value value);
        [PreserveSig] int Commit();
    }

    [StructLayout(LayoutKind.Sequential)] struct PropertyKey { internal Guid Set; internal uint Id; }
    [StructLayout(LayoutKind.Explicit, Size = 24)] struct Value { [FieldOffset(0)] internal ushort Kind; [FieldOffset(8)] internal int Number; }
    [StructLayout(LayoutKind.Sequential)]
    struct MediaType
    {
        internal Guid Major, Sub;
        internal int FixedSize, Compressed;
        internal uint SampleSize;
        internal Guid Format;
        internal IntPtr Unknown;
        internal uint FormatLength;
        internal IntPtr FormatData;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct OutputBuffer
    {
        [MarshalAs(UnmanagedType.Interface)] internal IMediaBuffer Buffer;
        internal uint Status;
        internal long Time, Length;
    }

    sealed class Samples(int size) : IMediaBuffer
    {
        readonly byte[] data = GC.AllocateArray<byte>(size, pinned: true);
        int length;
        public int SetLength(int value)
        {
            if (value < 0 || value > data.Length) return unchecked((int)0x80070057);
            length = value;
            return 0;
        }
        public int GetMaxLength(out int value) { value = data.Length; return 0; }
        public int GetBufferAndLength(IntPtr buffer, IntPtr used)
        {
            if (buffer != 0) Marshal.WriteIntPtr(buffer, Marshal.UnsafeAddrOfPinnedArrayElement(data, 0));
            if (used != 0) Marshal.WriteInt32(used, length);
            return 0;
        }
        internal byte[] Copy() => data[..length];
    }
}
