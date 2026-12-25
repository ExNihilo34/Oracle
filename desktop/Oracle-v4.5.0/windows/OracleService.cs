using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.NetworkInformation;
using System.Text.Json;

namespace OracleWindows;

// Service requests stay on this loopback origin. A ping identifies a compatible version only.
internal sealed class OracleService(int port)
{
    public const int DefaultPort = 8484;
    public int Port { get; } = port is >= 1024 and <= 65535 ? port : throw new ArgumentOutOfRangeException(nameof(port));
    public Uri Root => new($"http://127.0.0.1:{Port}/");
    public bool Local(string? url) => Uri.TryCreate(url, UriKind.Absolute, out var u) &&
        u.Scheme == "http" && u.Host == "127.0.0.1" && u.Port == Port && u.UserInfo.Length == 0;
    public static bool External(string? url) => url?.Length <= 8192 && Uri.TryCreate(url, UriKind.Absolute, out var u)
        && u.Scheme == "https" && !u.IsLoopback && u.UserInfo.Length == 0 && u.IsDefaultPort && u.HostNameType == UriHostNameType.Dns;
    internal static bool Authorized(JsonElement root) =>
        root.ValueKind == JsonValueKind.Object &&
        root.TryGetProperty("authenticated", out var authenticated) && authenticated.ValueKind == JsonValueKind.True &&
        root.TryGetProperty("local", out var local) && local.ValueKind == JsonValueKind.True &&
        root.TryGetProperty("pairingRequired", out var pairing) && pairing.ValueKind == JsonValueKind.False;

    internal static bool Compatible(JsonElement root) =>
        root.ValueKind == JsonValueKind.Object &&
        root.TryGetProperty("app", out var app) && app.ValueKind == JsonValueKind.String && app.GetString() == "oracle" &&
        root.TryGetProperty("version", out var ver) && ver.ValueKind == JsonValueKind.String &&
        ver.GetString() is string raw && raw.Length <= 32 && raw.All(c => char.IsAsciiDigit(c) || c == '.') &&
        Version.TryParse(raw, out var version) && version.Major == 3 && version.Minor >= 5 && version.Build >= 0;

    public static string? Identify(ReadOnlyMemory<byte> json)
    {
        if (json.Length > 4096) return null;
        try
        {
            using var doc = JsonDocument.Parse(json, new JsonDocumentOptions { MaxDepth = 5, AllowDuplicateProperties = false });
            return Compatible(doc.RootElement) ? doc.RootElement.GetProperty("version").GetString() : null;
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
    internal string? CompatibilityHint { get; private set; }
    internal static string? Incompatible(ReadOnlyMemory<byte> bytes)
    {
        if (bytes.Length > 4096) return null;
        try
        {
            using var doc = JsonDocument.Parse(bytes, new JsonDocumentOptions { MaxDepth = 5, AllowDuplicateProperties = false });
            var root = doc.RootElement;
            if (root.ValueKind == JsonValueKind.Object && root.TryGetProperty("app", out var app) &&
                app.ValueKind == JsonValueKind.String && app.ValueEquals("oracle") && !Compatible(root))
                return "This Oracle service version isn’t supported. Use a 3.x service from 3.5 onward, then press F5.";
        }
        catch (JsonException) { }
        return null;
    }
    public async Task<string?> Probe(CancellationToken token)
    {
        CompatibilityHint = null;
        if (token.IsCancellationRequested || Listening() == false) return null;
        try
        {
            var bytes = await Ping.GetByteArrayAsync(new Uri(Root, "api/ping"), token);
            var version = Identify(bytes);
            if (version == null) CompatibilityHint = Incompatible(bytes);
            return version;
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
