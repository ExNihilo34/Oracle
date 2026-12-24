using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Win32.SafeHandles;

namespace OracleWindows;

/// <summary>Manage only the llama.cpp process created for this chat session.</summary>
internal sealed class LocalServer : IDisposable
{
    readonly Lock lifecycle = new();
    Process? child;
    SafeFileHandle? guard;
    long launch;
    public bool CrashCleanupEnabled { get { lock (lifecycle) return guard is { IsClosed: false, IsInvalid: false } && Running; } }
    public bool Running { get { lock (lifecycle) return child is { HasExited: false }; } }
    public long? MemoryBytes
    {
        get
        {
            lock (lifecycle)
            {
                try
                {
                    if (child == null || child.HasExited) return null;
                    child.Refresh(); return child.WorkingSet64;
                }
                catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception) { return null; }
            }
        }
    }
    public int Port { get; private set; }
    static string LocalPath(string path, string suffix)
    {
        const string invalid = "Select a trusted llama-server.exe and GGUF files stored locally on this PC.";
        if (!Path.IsPathFullyQualified(path) || path.StartsWith('\\') || path.StartsWith('/') ||
            path.AsSpan(2).Contains(':') || Privacy.Secret(path) || !path.EndsWith(suffix, StringComparison.OrdinalIgnoreCase))
            throw new Notice(invalid);
        var full = Path.GetFullPath(path);
        var root = Path.GetPathRoot(full)!;
        if (new DriveInfo(root).DriveType == DriveType.Network) throw new Notice(invalid);
        var part = root;
        foreach (var segment in full[root.Length..].Split(Path.DirectorySeparatorChar))
        {
            part = Path.Combine(part, segment);
            if ((File.GetAttributes(part) & (FileAttributes.ReparsePoint | FileAttributes.Offline)) != 0) throw new Notice(invalid);
        }
        if (!File.Exists(full)) throw new Notice(invalid);
        return full;
    }
    static readonly HashSet<string> EnvironmentNames = new(StringComparer.OrdinalIgnoreCase){
        "SystemRoot","WINDIR","SystemDrive","PATH","TEMP","TMP","HOME","USERPROFILE","LOCALAPPDATA",
        "LANG","LC_ALL","CUDA_PATH","CUDA_VISIBLE_DEVICES","NUMBER_OF_PROCESSORS","PROCESSOR_ARCHITECTURE"
    };
    static void CheckNames(string program, string gguf, string? projector)
    {
        if (!string.Equals(Path.GetFileName(program), "llama-server.exe", StringComparison.OrdinalIgnoreCase))
            throw new Notice("Choose llama-server.exe from a trusted llama.cpp installation.");
        if (string.Equals(projector, gguf, StringComparison.OrdinalIgnoreCase))
            throw new Notice("Choose a separate vision projector for this model.");
    }
    // A replacement can be checked before unloading the running model. Startup
    // always repeats the checks on disk and uses the newly resolved paths.
    internal static Task ValidateFilesAsync(string program, string model, string? projector, CancellationToken token) =>
        CheckedFilesAsync(program, model, projector, token);

    static Task<(string Program, string Model, string? Projector)> CheckedFilesAsync(
        string program, string model, string? projector, CancellationToken token) => Task.Run(() =>
    {
        try
        {
            token.ThrowIfCancellationRequested();
            var exe = LocalPath(program, ".exe");
            token.ThrowIfCancellationRequested();
            var weights = LocalPath(model, ".gguf");
            token.ThrowIfCancellationRequested();
            var image = projector == null ? null : LocalPath(projector, ".gguf");
            CheckNames(exe, weights, image);
            EngineWeights.Require(weights, image, token);
            token.ThrowIfCancellationRequested();
            return (exe, weights, image);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            throw new Notice("A selected file is missing or unreadable. Check your engine, model and optional vision file.");
        }
    }, token);

    static ProcessStartInfo HiddenStart(string program)
    {
        var launch = new ProcessStartInfo(program)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            WorkingDirectory = Path.GetDirectoryName(program)!,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true
        };
        foreach (var key in launch.Environment.Keys.ToArray())
            if (!EnvironmentNames.Contains(key)) launch.Environment.Remove(key);
        return launch;
    }

    internal static ProcessStartInfo Command(string program, string gguf, int port, string? projector = null,
        SpeedMode mode = SpeedMode.Standard, int contextSize = 8192, bool supportsFit = false)
    {
        ArgumentOutOfRangeException.ThrowIfLessThan(port, 1024);
        ArgumentOutOfRangeException.ThrowIfGreaterThan(port, 65535);
        CheckNames(program, gguf, projector);
        var profile = SpeedProfiles.Arguments(mode, Environment.ProcessorCount);
        if (contextSize is not (0 or 8192 or 16384 or 32768 or 65536)) throw new Notice("Choose a supported context size.");
        var launch = HiddenStart(program);
        // Automatic asks a compatible engine to fit available memory. Retain
        // the old known-good 8K request when that flag is not available.
        bool auto = contextSize == 0 && supportsFit;
        foreach (var arg in new[]{"--host","127.0.0.1","--port",port.ToString(),"--offline","--no-webui",
            "--log-disable","--parallel","1", auto ? "--fit-ctx" : "--ctx-size",
            (contextSize == 0 ? 8192 : contextSize).ToString(System.Globalization.CultureInfo.InvariantCulture),
            "--model",gguf,"--alias","oracle-local"})
            launch.ArgumentList.Add(arg);
        if (projector == null) launch.ArgumentList.Add("--no-mmproj");
        else
        {
            launch.ArgumentList.Add("--mmproj");
            launch.ArgumentList.Add(projector);
            // Keep the vision encoder off the 8 GB GPU so the text model has more room.
            launch.ArgumentList.Add("--no-mmproj-offload");
        }
        foreach (string arg in profile) launch.ArgumentList.Add(arg);
        return launch;
    }

    // Probe only the validated executable selected for this launch, never
    // candidates found during a library scan. Do not log executable output.
    static async Task<bool> SupportsFit(string program, CancellationToken token)
    {
        var info = HiddenStart(program);
        info.ArgumentList.Add("--help");
        using var cutoff = CancellationTokenSource.CreateLinkedTokenSource(token);
        cutoff.CancelAfter(TimeSpan.FromSeconds(5));
        using var job = EngineWindows.CreateGuard();
        using var probe = Process.Start(info);
        if (probe == null) return false;
        try
        {
            if (job != null) EngineWindows.AssignProcessToJobObject(job, probe.SafeHandle);
            probe.StandardInput.Close();
            _ = DiscardOutput(probe.StandardError.BaseStream);
            var data = new char[128 * 1024];
            int length = await probe.StandardOutput.ReadBlockAsync(data.AsMemory(), cutoff.Token).ConfigureAwait(false);
            if (length == data.Length) return false;
            await probe.WaitForExitAsync(cutoff.Token).ConfigureAwait(false);
            return probe.ExitCode == 0 && data.AsSpan(0, length).Contains("--fit-ctx", StringComparison.Ordinal);
        }
        catch (OperationCanceledException) when (!token.IsCancellationRequested) { return false; }
        catch (IOException) { return false; }
        finally
        {
            try { if (!probe.HasExited) probe.Kill(); }
            catch (InvalidOperationException) { }
        }
    }

    [DllImport("iphlpapi.dll", ExactSpelling = true)]
    static extern uint GetExtendedTcpTable([Out] byte[] table, ref int bytes, bool sorted, int family, int kind, uint reserved);

    // Only an exact IPv4 loopback listener owned by this child counts. An ephemeral
    // port number alone can be reused by another process after an engine crash.
    static bool Listening(int pid, int port)
    {
        const int AF_INET = 2, TCP_TABLE_OWNER_PID_LISTENER = 3, InsufficientBuffer = 122;
        int bytes = 8192;
        for (int attempt = 0; attempt < 3 && bytes is >= 4 and <= 4_194_304; attempt++)
        {
            var table = new byte[bytes];
            var status = GetExtendedTcpTable(table, ref bytes, false, AF_INET, TCP_TABLE_OWNER_PID_LISTENER, 0);
            if (status == InsufficientBuffer) continue;
            if (status != 0) return false;
            // MIB_TCPTABLE_OWNER_PID starts with a count, followed by six DWORDs per row.
            var words = MemoryMarshal.Cast<byte, int>(table.AsSpan());
            int count = words[0];
            if (count < 0 || count > (words.Length - 1) / 6) return false;
            int networkPort = (ushort)IPAddress.HostToNetworkOrder((short)port);
            bool found = false;
            for (int i = 1; i <= count * 6; i += 6)
            {
                if ((ushort)words[i + 2] != networkPort) continue;
                if (words[i + 1] == 0) return false;
                if (words[i + 1] != 0x0100007F) continue;
                if (words[i + 5] != pid) return false;
                found = true;
            }
            return found;
        }
        return false;
    }
    public bool OwnsEndpoint()
    {
        lock (lifecycle) return child is { HasExited: false } process && Listening(process.Id, Port) && !process.HasExited;
    }
    sealed class SessionHandler(LocalServer owner, Process process, int port)
        : DelegatingHandler(new HttpClientHandler { UseCookies = false, UseProxy = false, AllowAutoRedirect = false })
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            // Approved HTTPS searches use the same Gateway and no inference payload.
            if (request.RequestUri is { IsLoopback: true } target)
            {
                lock (owner.lifecycle)
                {
                    if (target.Host != "127.0.0.1" || target.Port != port || owner.child != process || !owner.OwnsEndpoint())
                        throw new Notice("The selected local model is no longer running. Load it again.");
                }
            }
            else if (request.Method != HttpMethod.Get || request.Content != null ||
                request.RequestUri is not { Scheme: "https", Host: "www.bing.com", IsDefaultPort: true, AbsolutePath: "/search", UserInfo: "" })
                throw new Notice("Only approved public search terms can leave the local session.");
            return base.SendAsync(request, token);
        }
    }
    static async Task DiscardOutput(Stream pipe)
    {
        try { await pipe.CopyToAsync(Stream.Null).ConfigureAwait(false); }
        catch (Exception ex) when (ex is IOException or ObjectDisposedException) { }
        finally { pipe.Dispose(); }
    }
    public async Task<Gateway> Start(string program, string model, CancellationToken token, string? projector = null,
        SpeedMode mode = SpeedMode.Standard, int contextSize = 0)
    {
        token.ThrowIfCancellationRequested();
        SpeedProfiles.RequireConcrete(mode);
        long request;
        lock (lifecycle)
        {
            if (Running) throw new Notice("Unload your current GGUF before loading another.");
            request = ++launch;
        }
        // A removable disk or a multi-part model can be slow. Keep the UI responsive
        // and invalidate this request if the window closes during preflight.
        var (command, gguf, vision) = await CheckedFilesAsync(program, model, projector, token).ConfigureAwait(false);
        bool autoFit = contextSize == 0 && await SupportsFit(command, token).ConfigureAwait(false);
        Process process;
        int port;
        lock (lifecycle)
        {
            if (request != launch) throw new OperationCanceledException(token);
            guard?.Dispose(); guard = null;
            child?.Dispose(); child = null; Port = 0;
            using (var listener = new TcpListener(IPAddress.Loopback, 0))
            {
                listener.Start();
                port = ((IPEndPoint)listener.LocalEndpoint).Port;
            }
            // A host job may forbid nesting. Keep independent process cleanup as
            // the fallback. An unsuccessful launch never holds an empty job open.
            var job = EngineWindows.CreateGuard();
            try
            {
                token.ThrowIfCancellationRequested();
                process = Process.Start(Command(command, gguf, port, vision, mode, contextSize, autoFit)) ?? throw new Notice("Could not launch llama.cpp.");
                child = process; Port = port;
                if (job != null && EngineWindows.AssignProcessToJobObject(job, process.SafeHandle))
                {
                    guard = job;
                    job = null;
                }
            }
            catch
            {
                Dispose();
                throw;
            }
            finally { job?.Dispose(); }
        }
        Gateway? api = null;
        try
        {
            process.StandardInput.Close();
            _ = DiscardOutput(process.StandardOutput.BaseStream);
            _ = DiscardOutput(process.StandardError.BaseStream);
            using var loading = CancellationTokenSource.CreateLinkedTokenSource(token);
            loading.CancelAfter(TimeSpan.FromMinutes(4));
            using var probe = new HttpClient(new SessionHandler(this, process, port))
            {
                Timeout = TimeSpan.FromSeconds(2),
                MaxResponseContentBufferSize = 4096
            };
            var health = new Uri($"http://127.0.0.1:{port}/health");
            api = new Gateway(port, false, new SessionHandler(this, process, port));
            while (Active(process) && !loading.IsCancellationRequested)
            {
                try
                {
                    using var json = JsonDocument.Parse(await probe.GetByteArrayAsync(health, loading.Token));
                    if (json.RootElement.TryGetProperty("status", out var state) && state.ValueEquals("ok"))
                    {
                        var choices = await api.Models(loading.Token);
                        loading.Token.ThrowIfCancellationRequested();
                        if (choices.Any(m => m.Id == "oracle-local") && Active(process) && OwnsEndpoint())
                        {
                            api.LoadedContext = contextSize == 0 ? 8192 : contextSize;
                            if (autoFit) await api.ReadFittedContext(loading.Token).ConfigureAwait(false);
                            loading.Token.ThrowIfCancellationRequested();
                            return api;
                        }
                    }
                }
                catch (Exception ex) when (ex is HttpRequestException or Notice or OperationCanceledException or JsonException) { }
                await Task.Delay(350, loading.Token);
            }
            loading.Token.ThrowIfCancellationRequested();
            throw new Notice("llama-server closed. Check the executable, free memory and GGUF compatibility.");
        }
        catch (Exception ex)
        {
            api?.Dispose();
            lock (lifecycle) if (child == process) Dispose();
            if (ex is OperationCanceledException && !token.IsCancellationRequested)
                throw new Notice("Loading took over four minutes. Check available memory or try a smaller model.");
            throw;
        }
    }
    bool Active(Process process)
    {
        lock (lifecycle) return child == process && !process.HasExited;
    }
    public void Dispose()
    {
        lock (lifecycle)
        {
            launch++;
            var job = guard;
            guard = null;
            if (child == null) { job?.Dispose(); return; }
            try
            {
                // Keep the crash guard alive until the ordinary shutdown is requested.
                // Closing it first races Kill() while Windows tears down the CUDA context.
                if (!child.HasExited) child.Kill();
            }
            catch (Exception failure) when (failure is InvalidOperationException or System.ComponentModel.Win32Exception)
            {
                if (job == null && !child.HasExited) throw new Notice("Windows could not stop this local model.");
            }
            finally { job?.Dispose(); }
            if (!child.WaitForExit(4000)) throw new Notice("The engine is still stopping. Try again shortly.");
            child.Dispose(); child = null; Port = 0;
        }
    }
}
