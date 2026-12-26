using System.IO;
using System.Text.RegularExpressions;

namespace OracleWindows;

internal sealed record LocalModel(string Path, long Bytes, string? Projector)
{
    public long ProjectorBytes { get; init; }
    public int PartCount { get; init; } = 1;
    public string MemoryAdvice(bool useVision) => MemoryAdvice(useVision, EngineWindows.AvailableRam());
    internal string MemoryAdvice(bool useVision, long? available)
    {
        const double gib = 1073741824d;
        var total = Bytes + (useVision ? ProjectorBytes : 0);
        var size = $"{total / gib:0.0} GiB on disk" + (PartCount > 1 ? $" across {PartCount} model parts" : "");
        if (available is not long ram) return size + ". Leave extra memory for chat and Windows.";
        var hint = total >= ram ? "RAM may be tight. Try a smaller model or close other apps." : "Chat also uses memory. GPU use varies.";
        return $"{size} · {ram / gib:0.0} GiB RAM available. {hint}";
    }
    public string Label
    {
        get
        {
            var stem = System.IO.Path.GetFileNameWithoutExtension(Path);
            return stem.Replace("gemma-", "Gemma ", StringComparison.OrdinalIgnoreCase)
                       .Replace("-it-", " · ").Replace("-UD-", " · UD ").Replace('-', ' ');
        }
    }
    public override string ToString() => $"{Label}   ·   {Bytes / 1073741824d:0.0} GiB";
}

internal sealed record ModelLibrary(string? Engine, IReadOnlyList<LocalModel> Files)
{
    public bool Truncated { get; init; }
    public int LinkedFolders { get; init; }
    const int MaxFolders = 512, MaxEntries = 8192, MaxWeights = 1024, MaxModels = 256;
    internal static ModelLibrary Installed() => Installed(null);
    // User-selected folders get first priority in a bounded scan. Engines
    // are still discovered only in Oracle's own trusted installation tree.
    internal static ModelLibrary Installed(string[]? folders)
    {
        var data = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        var home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        return Discover(Path.Combine(data, "Oracle", "engine"), [
            ..(folders ?? []), ..SecondaryCaches(),Path.Combine(home,".cache","huggingface","hub"),
            Path.Combine(data,"Oracle","models"),Path.Combine(home,".lmstudio","models"),
            Path.Combine(home,".cache","lm-studio","models"),Path.Combine(home,".cache","llama.cpp"),
        ], verify: true);
    }
    static IEnumerable<string> SecondaryCaches()
    {
        // A moved cache can have a suffix. Only look inside the known Local AI
        // folder on fixed disks, and let Discover validate every candidate.
        foreach (var drive in DriveInfo.GetDrives())
        {
            var root = Path.Combine(drive.Name, "Local AI");
            if (!LocalRoot(root, out bool linked))
            {
                if (linked) yield return root; // report it without following the link
                continue;
            }
            string[] caches;
            try { caches = Directory.EnumerateDirectories(root, "Hugging Face*").Take(8).ToArray(); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { continue; }
            foreach (var path in caches) yield return path;
            yield return Path.Combine(root, "models");
            yield return Path.Combine(root, "GGUF");
        }
    }
    static bool Regular(string path)
    {
        try
        {
            var attrs = File.GetAttributes(path);
            return (attrs & (FileAttributes.ReparsePoint | FileAttributes.Offline)) == 0 && !Privacy.Secret(path);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return false; }
    }
    internal static string ValidateFolder(string path)
    {
        if (LocalRoot(path, out bool linked)) return Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
        throw new Notice(linked ? "Linked folder skipped. Choose the original model folder on this PC." :
            "Choose an existing folder on a local fixed drive, not a whole drive or a network location.");
    }
    static bool LocalRoot(string path, out bool linked)
    {
        linked = false;
        if (!Privacy.Label(path, 32767) || !Path.IsPathFullyQualified(path) || path.StartsWith('\\') ||
            path.StartsWith('/') || path.AsSpan(2).Contains(':')) return false;
        try
        {
            var full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
            var root = Path.GetPathRoot(full)!;
            if (root == full || new DriveInfo(root).DriveType != DriveType.Fixed) return false;
            var part = root;
            foreach (var name in full[root.Length..].Split(Path.DirectorySeparatorChar))
            {
                part = Path.Combine(part, name);
                var attributes = File.GetAttributes(part);
                if ((attributes & FileAttributes.ReparsePoint) != 0) { linked = true; return false; }
                if ((attributes & (FileAttributes.Directory | FileAttributes.Offline)) != FileAttributes.Directory) return false;
            }
            return Directory.Exists(full);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or ArgumentException) { return false; }
    }
    static string? EngineIn(string root)
    {
        if (!LocalRoot(root, out _)) return null;
        try
        {
            return Directory.EnumerateDirectories(root, "b*").Take(256).Where(Regular)
                .Select(p => (Path: p, Build: Regex.Match(Path.GetFileName(p), @"^b([0-9]{1,8})-(cuda|cpu|vulkan)$", RegexOptions.IgnoreCase)))
                .Where(x => x.Build.Success).OrderByDescending(x => int.Parse(x.Build.Groups[1].Value))
                .ThenByDescending(x => x.Build.Groups[2].Value.Equals("cuda", StringComparison.OrdinalIgnoreCase))
                .ThenBy(x => x.Path, StringComparer.OrdinalIgnoreCase)
                .Select(x => Path.Combine(x.Path, "llama-server.exe")).FirstOrDefault(p => File.Exists(p) && Regular(p));
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { return null; }
    }
    internal static ModelLibrary Discover(string engines, IEnumerable<string> roots, bool verify = false)
    {
        var result = new List<LocalModel>();
        var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var pending = new Queue<(string Path, int Depth, string? Vision)>();
        var truncated = false;
        int entries = 0, weights = 0, links = 0;
        void QueueFolder(string path, int depth, string? vision)
        {
            if (seen.Count >= MaxFolders) { truncated = true; return; }
            if (seen.Add(path)) pending.Enqueue((path, depth, vision));
        }
        foreach (var root in roots.Take(33))
        {
            if (seen.Count >= 32) { truncated = true; break; }
            if (LocalRoot(root, out bool linked))
                QueueFolder(Path.TrimEndingDirectorySeparator(Path.GetFullPath(root)), 0, null);
            else if (linked) links++;
        }
        while (pending.TryDequeue(out var folder))
        {
            if (entries >= MaxEntries || weights >= MaxWeights || result.Count >= MaxModels) { truncated = true; break; }
            var files = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var directories = new List<string>();
            var dir = new DirectoryInfo(folder.Path);
            try
            {
                if (!Regular(folder.Path)) continue;
                foreach (var item in dir.EnumerateFileSystemInfos())
                {
                    if (++entries > MaxEntries) { truncated = true; break; }
                    if (item is DirectoryInfo && (item.Attributes & FileAttributes.ReparsePoint) != 0) links++;
                    if ((item.Attributes & (FileAttributes.ReparsePoint | FileAttributes.Offline | FileAttributes.Hidden)) != 0 ||
                        item.Name.StartsWith('.') || Privacy.Secret(item.Name)) continue;
                    if (item is DirectoryInfo)
                    {
                        if (item.Name is "refs" or "blobs" or "snapshots-cache" or "incomplete") continue;
                        if (folder.Depth < 4) directories.Add(item.FullName);
                        else truncated = true;
                    }
                    else if (item.Extension.Equals(".gguf", StringComparison.OrdinalIgnoreCase))
                    {
                        if (++weights > MaxWeights) { truncated = true; break; }
                        files.Add(item.FullName);
                    }
                }
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException) { continue; }
            var incomplete = entries > MaxEntries || weights > MaxWeights;
            var snapshot = dir.Parent?.Name.Equals("snapshots", StringComparison.OrdinalIgnoreCase) == true;
            var projectors = files.Where(EngineWeights.IsVision).Take(2).ToArray();
            // A partial directory listing can hide a second projector.
            var projector = incomplete ? null : projectors.Length switch { 0 => folder.Vision, 1 => projectors[0], _ => null };
            long visionBytes = 0;
            if (projector != null && !EngineWeights.Measure(projector, verify, out visionBytes, out _)) projector = null;
            if (!incomplete) foreach (var sub in directories) QueueFolder(sub, folder.Depth + 1, snapshot ? projector : null);
            var choices = files.Where(EngineWeights.IsChat).Order(StringComparer.OrdinalIgnoreCase).ToArray();
            // A flat import directory can contain unrelated models. Never guess
            // which one belongs to a generic projector in a mixed collection.
            if (!snapshot && folder.Vision == null && choices.Length > 1) projector = null;
            foreach (var file in choices)
            {
                if (result.Count >= MaxModels) { truncated = true; break; }
                if (EngineWeights.Measure(file, verify, out var bytes, out var parts, listed: files))
                    result.Add(new(file, bytes, projector) { PartCount = parts, ProjectorBytes = projector == null ? 0 : visionBytes });
            }
        }
        return new(EngineIn(engines), result.OrderBy(x => x.Bytes).ThenBy(x => x.Path, StringComparer.OrdinalIgnoreCase).ToList())
        { Truncated = truncated, LinkedFolders = links };
    }
}
