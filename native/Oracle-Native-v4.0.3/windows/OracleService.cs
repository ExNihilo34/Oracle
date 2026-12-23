using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.NetworkInformation;
using System.Text.Json;

namespace OracleWindows;

// All browser and HTTP destinations are derived from the same loopback origin.
// A successful ping is feature detection, never permission to use a native bridge.
internal sealed class OracleService(int port)
{
    public const int DefaultPort = 8484;
    public int Port { get; } = port is >= 1024 and <= 65535 ? port : throw new ArgumentOutOfRangeException(nameof(port));
    public Uri Root => new($"http://127.0.0.1:{Port}/");
    public Uri Start => new(Root, "?w=app#/new");
    public bool Local(string? url) => Uri.TryCreate(url, UriKind.Absolute, out var u) &&
        u.Scheme == "http" && u.Host == "127.0.0.1" && u.Port == Port && u.UserInfo.Length == 0;
    public bool Page(string? url) => Local(url) && Uri.TryCreate(url, UriKind.Absolute, out var u) &&
        u.AbsolutePath is "/" or "/index.html" && u.Query is "" or "?w=app";
    // A gesture can ask for an empty panel only. No parameters, page data,
    // native objects, callback or response are shared across this boundary.
    internal bool ParallelRequest(string? source, string? target, bool userInitiated) =>
        userInitiated && Page(source) && target == new Uri(Root, "?w=parallel-search").AbsoluteUri;
    public bool Export(string? url)
    {
        if (string.IsNullOrEmpty(url)) return false;
        if (url.StartsWith("blob:", StringComparison.Ordinal))
            return Local(url[5..]) && Guid.TryParse(new Uri(url[5..]).AbsolutePath.Trim('/'), out _);
        if (!Local(url)) return false;
        var path = new Uri(url).AbsolutePath;
        return path.StartsWith("/api/", StringComparison.Ordinal) && path.EndsWith("/download", StringComparison.Ordinal);
    }
    public static bool External(string? url) => url?.Length <= 8192 && Uri.TryCreate(url, UriKind.Absolute, out var u)
        && u.Scheme == "https" && !u.IsLoopback && u.UserInfo.Length == 0 && u.IsDefaultPort && u.HostNameType == UriHostNameType.Dns;
    public static string? Section(string page) => page switch
    {
        "new" => "#/new",
        "projects" => "#/projects",
        "models" => "#/settings/models",
        "downloads" => "#/settings/models/download",
        "machines" => "#/settings/machines",
        "settings" => "#/settings/general",
        "council" => "#/settings/council",
        "voice" => "#/settings/voice",
        "tools" => "#/settings/tools",
        "devices" => "#/settings/iphone",
        "appearance" => "#/settings/appearance",
        "memory" => "#/settings/memory",
        "folders" => "#/settings/folders",
        "engine" => "#/settings/engine",
        _ => null
    };
    public static string? Identify(ReadOnlyMemory<byte> json)
    {
        if (json.Length > 4096) return null;
        try
        {
            using var doc = JsonDocument.Parse(json, new JsonDocumentOptions { MaxDepth = 5 });
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty("app", out var app)
                || app.ValueKind != JsonValueKind.String || app.GetString() != "oracle"
                || !root.TryGetProperty("version", out var ver) || ver.ValueKind != JsonValueKind.String) return null;
            string raw = ver.GetString() ?? "";
            if (raw.Length > 32 || raw.Any(c => !char.IsAsciiDigit(c) && c != '.')) return null;
            return Version.TryParse(raw, out var v) && v.Major == 3 && v.Minor >= 5 && v.Build >= 0 ? raw : null;
        }
        catch (Exception e) when (e is JsonException or InvalidOperationException) { return null; }
    }
    // Windows can spend several seconds declining a connection to an unused port.
    // An unavailable listener table is inconclusive. Still try HTTP, but never
    // take that uncertainty as permission to start a second service.
    internal bool? Listening()
    {
        try
        {
            return IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners()
                .Any(endpoint => endpoint.Port == Port && (endpoint.Address.Equals(IPAddress.Loopback)
                    || endpoint.Address.Equals(IPAddress.Any) || endpoint.Address.Equals(IPAddress.IPv6Any)));
        }
        catch (Exception error) when (error is System.ComponentModel.Win32Exception or PlatformNotSupportedException
            or UnauthorizedAccessException)
        { return null; }
    }
    // Reuse the loopback-only transport between checks without retaining
    // cookies or idle connections after the workspace has closed.
    static readonly HttpClient Ping = new(new SocketsHttpHandler
    {
        UseProxy = false,
        UseCookies = false,
        AllowAutoRedirect = false,
        PooledConnectionIdleTimeout = TimeSpan.FromSeconds(12),
        PooledConnectionLifetime = TimeSpan.FromMinutes(1)
    })
    { Timeout = TimeSpan.FromSeconds(2), MaxResponseContentBufferSize = 4096 };
    public async Task<string?> Probe(CancellationToken token)
    {
        if (token.IsCancellationRequested || Listening() == false) return null;
        try
        {
            return Identify(await Ping.GetByteArrayAsync(new Uri(Root, "api/ping"), token));
        }
        catch (Exception failure) when (failure is HttpRequestException or OperationCanceledException or IOException) { return null; }
    }
    public static string? Installed()
    {
        var local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        if (!Path.IsPathFullyQualified(local)) return null;
        string file = Path.Combine(local, "Programs", "Oracle", "Oracle.exe");
        try
        {
            if (!File.Exists(file) || File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint)) return null;
            var info = FileVersionInfo.GetVersionInfo(file);
            return info.ProductName == "Oracle" && info.ProductMajorPart == 3 && info.ProductMinorPart >= 5 ? file : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception) { return null; }
    }
    internal bool CanStart()
    {
        if (Port != DefaultPort || Listening() != false || Installed() == null) return false;
        // The installed process may still be loading, before it binds a socket.
        // Never stop, restart or take ownership of an existing process.
        try
        {
            var running = Process.GetProcessesByName("Oracle");
            try { return running.Length == 0; }
            finally { foreach (var process in running) process.Dispose(); }
        }
        catch (Exception e) when (e is InvalidOperationException or System.ComponentModel.Win32Exception) { return false; }
    }
    public void StartInstalled()
    {
        // Check again at the point of launch, even if the button was available.
        if (!CanStart() || Installed() is not string path) throw new InvalidOperationException("Check your local Oracle service first.");
        using var launched = Process.Start(new ProcessStartInfo(path, "--no-window")
        {
            UseShellExecute = false,
            WorkingDirectory = Path.GetDirectoryName(path)!
        }) ?? throw new InvalidOperationException("Windows could not start Oracle.");
    }
}
