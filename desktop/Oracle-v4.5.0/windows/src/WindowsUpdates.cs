using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace OracleWindows;

internal sealed record WindowsAsset(string Name, int Size, string? Digest);
internal sealed record WindowsRelease(Version Version, WindowsAsset Package, WindowsAsset Checksums);
internal sealed record InstalledWindows(string Directory, string Version, Dictionary<string, string> Hashes)
{
    internal string Executable => Path.Combine(Directory, $"Oracle-Windows-v{Version}.exe");
}

// Windows updates are separate from service updates. Only consume stable Windows
// releases from the official repository. Never send service credentials to GitHub.
internal sealed class WindowsUpdates : IDisposable
{
    const string Repository = "ExNihilo34/Oracle", Tag = "oracle-windows-v";
    const string Index = $"https://api.github.com/repos/{Repository}/releases?per_page=20";
    const int MiB = 1024 * 1024, MaxArchive = 32 * MiB, MaxFiles = 96 * MiB, MaxSums = 128 * 1024;
    static readonly JsonDocumentOptions Json = new() { AllowDuplicateProperties = false, MaxDepth = 32 };
    readonly HttpClient http;
    EntityTagHeaderValue? etag;
    WindowsRelease? cached;

    internal WindowsUpdates() : this(new SocketsHttpHandler
    {
        UseCookies = false, AllowAutoRedirect = false, Credentials = null,
        ConnectTimeout = TimeSpan.FromSeconds(10), MaxResponseHeadersLength = 32
    }) { }

    internal WindowsUpdates(HttpMessageHandler transport)
    {
        http = new HttpClient(transport) { Timeout = Timeout.InfiniteTimeSpan };
        http.DefaultRequestHeaders.UserAgent.ParseAdd("Oracle-for-Windows/4");
    }

    public void Dispose() => http.Dispose();

    static string Folder(string version) => $"Oracle-Windows-v{version}";
    static string Archive(Version version) => Folder(version.ToString()) + "-x64.zip";
    static string AssetUrl(Version version, string name) =>
        $"https://github.com/{Repository}/releases/download/{Tag}{version}/{name}";

    static Notice Invalid() => new("Oracle could not verify this Windows release. Keep using your current version and check again later.");
    static Notice Changed() => new("The Oracle folder is incomplete, linked or changed. Extract a fresh copy from its verified Windows ZIP.");
    static bool Canonical(string? text, out Version version)
    {
        version = new();
        if (!Version.TryParse(text, out var v) || v.Build < 0 || v.Revision != -1 || v.ToString() != text) return false;
        version = v;
        return true;
    }

    static string? Text(JsonElement item, string key) =>
        item.TryGetProperty(key, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    static WindowsRelease? Parse(byte[] data)
    {
        using var document = JsonDocument.Parse(data, Json);
        JsonElement selected = default;
        Version? latest = null;
        foreach (var item in document.RootElement.EnumerateArray())
        {
            if (item.ValueKind != JsonValueKind.Object || Text(item, "tag_name") is not { } tag ||
                !tag.StartsWith(Tag, StringComparison.Ordinal) || !Canonical(tag[Tag.Length..], out var version) ||
                !item.TryGetProperty("prerelease", out var pre) || pre.ValueKind != JsonValueKind.False ||
                !item.TryGetProperty("draft", out var draft) || draft.ValueKind != JsonValueKind.False ||
                version <= latest) continue;
            selected = item;
            latest = version;
        }
        if (latest == null) return null;
        var assets = selected.GetProperty("assets").EnumerateArray();
        string zip = Archive(latest);
        WindowsAsset? Find(string name, int limit)
        {
            WindowsAsset? found = null;
            foreach (var asset in assets)
            {
                if (Text(asset, "name") != name) continue;
                if (found != null || Text(asset, "state") != "uploaded" ||
                    Text(asset, "browser_download_url") != AssetUrl(latest, name) ||
                    !asset.GetProperty("size").TryGetInt32(out int size) || size < 1 || size > limit)
                    throw Invalid();
                string? hash = null;
                if (asset.TryGetProperty("digest", out var digest) && digest.ValueKind != JsonValueKind.Null)
                {
                    if (digest.GetString() is not { Length: 71 } text ||
                        !text.StartsWith("sha256:", StringComparison.Ordinal) || !text[7..].All(Uri.IsHexDigit))
                        throw Invalid();
                    hash = text[7..].ToUpperInvariant();
                }
                found = new(name, size, hash);
            }
            return found;
        }
        return new(latest, Find(zip, MaxArchive) ?? throw Invalid(),
            Find(zip + ".sha256", MaxSums) ?? Find("SHA256SUMS.txt", MaxSums) ?? throw Invalid());
    }

    // GitHub sends a temporary download URL. Validate each hop before sending
    // the request. Never keep or display a redirect's signed query string.
    async Task<HttpResponseMessage> Open(string address, int offset, CancellationToken token)
    {
        var uri = new Uri(address);
        for (int hop = 0; hop < 5; hop++)
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, uri);
            if (address == Index)
            {
                request.Headers.Accept.ParseAdd("application/vnd.github+json");
                if (etag != null) request.Headers.IfNoneMatch.Add(etag);
            }
            if (offset > 0) request.Headers.Range = new RangeHeaderValue(offset, null);
            var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, token).ConfigureAwait(false);
            if (response.StatusCode is not (HttpStatusCode.Moved or HttpStatusCode.Redirect or HttpStatusCode.SeeOther
                or HttpStatusCode.TemporaryRedirect or HttpStatusCode.PermanentRedirect)) return response;
            using (response)
            {
                if (address == Index || response.Headers.Location is not { } location ||
                    !Uri.TryCreate(uri, location, out var next) || next.Scheme != Uri.UriSchemeHttps ||
                    !next.IsDefaultPort || next.UserInfo != "" || next.Fragment != "" ||
                    next.IdnHost is not ("release-assets.githubusercontent.com" or "objects.githubusercontent.com" or
                        "github-releases.githubusercontent.com")) throw Invalid();
                uri = next;
            }
        }
        throw Invalid();
    }

    internal async Task<WindowsRelease?> Check(Version running, CancellationToken token)
    {
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(token);
        limit.CancelAfter(TimeSpan.FromSeconds(30));
        try
        {
            using var response = await Open(Index, 0, limit.Token).ConfigureAwait(false);
            if (response.StatusCode != HttpStatusCode.NotModified || etag == null)
            {
                if (response.StatusCode == HttpStatusCode.NotFound)
                    throw new Notice("GitHub cannot show this repository publicly. Check the Windows release page manually.");
                if (response.StatusCode != HttpStatusCode.OK)
                    throw new Notice("GitHub is unavailable or limiting requests. Check for updates again later.");
                await response.Content.LoadIntoBufferAsync(4 * MiB, limit.Token).ConfigureAwait(false);
                cached = Parse(await response.Content.ReadAsByteArrayAsync(limit.Token).ConfigureAwait(false));
                etag = response.Headers.ETag;
            }
            return cached?.Version > running ? cached : null;
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
        catch (Exception e) when (e is HttpRequestException or IOException or OperationCanceledException)
        { throw new Notice("Could not reach GitHub. Check your internet connection and try again."); }
        catch (Exception e) when (e is JsonException or InvalidOperationException or FormatException or KeyNotFoundException)
        { throw Invalid(); }
    }

    async Task<byte[]> Download(Version version, WindowsAsset asset, CancellationToken token)
    {
        byte[] bytes = new byte[asset.Size];
        int offset = 0;
        // A dropped connection can resume once, within this attempt. No partial
        // archives persist on disk and a resumed file must pass the same hashes.
        for (int attempt = 0; attempt < 2 && offset < bytes.Length; attempt++)
        {
            using var response = await Open(AssetUrl(version, asset.Name), offset, token).ConfigureAwait(false);
            if (response.StatusCode == HttpStatusCode.OK) offset = 0;
            else if (response.StatusCode != HttpStatusCode.PartialContent || offset == 0 ||
                response.Content.Headers.ContentRange is not { Unit: "bytes" } range ||
                range.From != offset || range.To != bytes.Length - 1 || range.Length != bytes.Length) throw Invalid();
            if (response.Content.Headers.ContentLength is long size && size != bytes.Length - offset) throw Invalid();
            using var input = await response.Content.ReadAsStreamAsync(token).ConfigureAwait(false);
            try
            {
                while (offset < bytes.Length)
                {
                    int n = await input.ReadAsync(bytes.AsMemory(offset), token).ConfigureAwait(false);
                    if (n == 0) break;
                    offset += n;
                }
                if (offset == bytes.Length && await input.ReadAsync(new byte[1], token).ConfigureAwait(false) != 0)
                    throw Invalid();
            }
            catch (IOException) when (offset > 0 && offset < bytes.Length && attempt == 0) { }
        }
        if (offset != bytes.Length || asset.Digest != null && asset.Digest != Hash(bytes)) throw Invalid();
        return bytes;
    }

    static string Hash(byte[] data) => Convert.ToHexString(SHA256.HashData(data));

    static void MatchChecksum(byte[] checksums, string name, byte[] package)
    {
        var lines = Encoding.UTF8.GetString(checksums).TrimStart('\uFEFF').Split('\n');
        bool matched = false;
        foreach (string line in lines)
        {
            var parts = line.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length != 2 || (parts[1] != name && parts[1] != "*" + name)) continue;
            if (matched || !string.Equals(parts[0], Hash(package), StringComparison.OrdinalIgnoreCase)) throw Invalid();
            matched = true;
        }
        if (!matched) throw Invalid();
    }

    internal async Task<InstalledWindows> Install(WindowsRelease release, string current, Version running, CancellationToken token)
    {
        if (!ReferenceEquals(release, cached) || release.Version <= running) throw Invalid();
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(token);
        limit.CancelAfter(TimeSpan.FromMinutes(5));
        try
        {
            string version = running.ToString(3);
            var previous = await Task.Run(() => Snapshot(current, version), limit.Token).ConfigureAwait(false);
            var checksums = await Download(release.Version, release.Checksums, limit.Token).ConfigureAwait(false);
            var package = await Download(release.Version, release.Package, limit.Token).ConfigureAwait(false);
            MatchChecksum(checksums, release.Package.Name, package);
            return await Task.Run(() => Stage(package, previous, release.Version.ToString(), limit.Token),
                limit.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { throw; }
        catch (Exception e) when (e is HttpRequestException or OperationCanceledException)
        { throw new Notice("The download was interrupted. Check your connection and try again."); }
        catch (InvalidDataException) { throw Invalid(); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        { throw new Notice("Oracle could not install the update. Check your connection, free space and folder permissions."); }
    }

    static string[] Files(string version) =>
    [
        $"{Folder(version)}.exe", $"{Folder(version)}.dll", $"{Folder(version)}.deps.json",
        $"{Folder(version)}.runtimeconfig.json", "README.md", "assets/fonts/OFL-chakrapetch.txt",
        "assets/fonts/OFL-sharetechmono.txt"
    ];

    static void Plain(string path, bool directory)
    {
        if ((File.GetAttributes(path) & (FileAttributes.ReparsePoint | FileAttributes.Directory)) !=
            (directory ? FileAttributes.Directory : 0)) throw Changed();
    }

    static string Location(string dir, string version)
    {
        if (!Canonical(version, out _) || !Path.IsPathFullyQualified(dir)) throw Changed();
        var full = new DirectoryInfo(dir);
        if (full.Name != Folder(version) || full.Parent == null || full.FullName.StartsWith(@"\\", StringComparison.Ordinal))
            throw Changed();
        for (var node = full.Parent; node != null; node = node.Parent) Plain(node.FullName, true);
        return Path.TrimEndingDirectorySeparator(full.FullName);
    }

    // Match the seven files produced by Package.ps1. Also reject extra files
    // (including unlisted DLLs), empty entries, directory links and changed versions.
    static InstalledWindows Snapshot(string dir, string version)
    {
        string path = Location(dir, version);
        var names = Files(version).ToHashSet(StringComparer.Ordinal);
        var hashes = new Dictionary<string, string>(StringComparer.Ordinal);
        long remaining = MaxFiles;
        foreach (string folder in new[] { "", "assets", "assets/fonts" })
        {
            string root = Path.Combine(path, folder);
            Plain(root, true);
            foreach (var file in Directory.EnumerateFileSystemEntries(root))
            {
                string name = Path.GetRelativePath(path, file).Replace('\\', '/');
                if (name is "assets" or "assets/fonts") { Plain(file, true); continue; }
                if (!names.Remove(name)) throw Changed();
                Plain(file, false);
                using var stream = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read);
                if (stream.Length == 0 || (remaining -= stream.Length) < 0) throw Changed();
                if (Path.GetExtension(name) is ".exe" or ".dll" &&
                    FileVersionInfo.GetVersionInfo(file).ProductVersion?.Split('+')[0] != version) throw Changed();
                hashes.Add(name, Convert.ToHexString(SHA256.HashData(stream)));
            }
        }
        if (names.Count != 0) throw Changed();
        return new(path, version, hashes);
    }

    internal static void Verify(InstalledWindows expected)
    {
        try
        {
            var actual = Snapshot(expected.Directory, expected.Version);
            if (expected.Hashes.Count != actual.Hashes.Count || actual.Hashes.Any(file =>
                !expected.Hashes.TryGetValue(file.Key, out var hash) || hash != file.Value)) throw Changed();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException) { throw Changed(); }
    }

    // Store only version and fingerprints. Never obtain an executable path from
    // a writable receipt. A rollback can target only a verified older sibling.
    sealed record Receipt(string From, Dictionary<string, string> Hashes);
    static string ReceiptPath(string folder) => folder + ".previous.json";

    internal static InstalledWindows? Previous(string dir, Version running)
    {
        try
        {
            string path = Location(dir, running.ToString(3));
            Plain(path, true);
            string file = ReceiptPath(path);
            Plain(file, false);
            using var input = File.OpenRead(file);
            if (input.Length is < 1 or > 4096) return null;
            using var doc = JsonDocument.Parse(input, Json);
            var receipt = doc.RootElement.Deserialize<Receipt>();
            if (receipt?.Hashes == null || !Canonical(receipt.From, out var old) || old >= running) return null;
            string sibling = Path.Combine(Path.GetDirectoryName(path)!, Folder(receipt.From));
            var previous = new InstalledWindows(sibling, receipt.From, receipt.Hashes);
            Verify(previous);
            return previous;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException or JsonException or Notice)
        { return null; }
    }

    static InstalledWindows Stage(byte[] package, InstalledWindows previous, string version, CancellationToken token)
    {
        string root = Path.GetDirectoryName(previous.Directory)!;
        string prefix = Folder(version);
        string destination = Path.Combine(root, prefix);
        string temp = Path.Combine(root, ".Oracle-update-" + Guid.NewGuid().ToString("N"));
        string stage = Path.Combine(temp, prefix);
        var expected = Files(version).ToDictionary(name => prefix + "/" + name, StringComparer.Ordinal);
        using var archive = new ZipArchive(new MemoryStream(package, false), ZipArchiveMode.Read);
        if (archive.Entries.Count != expected.Count) throw Invalid();
        long budget = MaxFiles;
        foreach (var entry in archive.Entries)
        {
            int kind = (entry.ExternalAttributes >> 16) & 0xF000;
            if (kind is not (0 or 0x8000) || (entry.ExternalAttributes & (int)(FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0 ||
                !expected.ContainsKey(entry.FullName) || entry.Length < 1 || (budget -= entry.Length) < 0) throw Invalid();
        }

        if (Path.Exists(temp)) throw Changed();
        Directory.CreateDirectory(temp);
        try
        {
            Plain(temp, true);
            Directory.CreateDirectory(Path.Combine(stage, "assets", "fonts"));
            var hashes = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (var entry in archive.Entries)
            {
                token.ThrowIfCancellationRequested();
                // Use our own filenames, never a path taken from an archive.
                if (!expected.Remove(entry.FullName, out var relative)) throw Invalid();
                using var source = entry.Open();
                byte[] content = new byte[checked((int)entry.Length)];
                source.ReadExactly(content);
                if (source.ReadByte() != -1) throw Invalid();
                hashes.Add(relative, Hash(content));
                using var output = new FileStream(Path.Combine(stage, relative), FileMode.CreateNew, FileAccess.Write, FileShare.None);
                output.Write(content);
                output.Flush(true);
            }
            Verify(new(stage, version, hashes));
            Verify(previous);
            token.ThrowIfCancellationRequested();
            var next = new InstalledWindows(destination, version, hashes);
            if (Path.Exists(destination))
            {
                // Reinstall after going back is allowed only for an exact match.
                Verify(next);
                if (Previous(destination, Version.Parse(version))?.Directory != previous.Directory) throw Changed();
                return next;
            }
            string receipt = ReceiptPath(destination);
            string stagedReceipt = Path.Combine(temp, "previous.json");
            using (var output = new FileStream(stagedReceipt, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                JsonSerializer.Serialize(output, new Receipt(previous.Version, previous.Hashes));
                output.Flush(true);
            }
            File.Move(stagedReceipt, receipt);
            try { Directory.Move(stage, destination); }
            catch
            {
                File.Delete(receipt);
                throw;
            }
            Verify(next);
            return next;
        }
        finally
        {
            try { Directory.Delete(temp, true); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
        }
    }
}
