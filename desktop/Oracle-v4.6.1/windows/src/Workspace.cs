using System.IO;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

internal sealed class Notice(string text, bool transient = false) : Exception(text)
{
    internal bool Transient { get; } = transient;
}

internal sealed record Options(int Port = 8080, bool Java = false, double Temperature = .7, int Limit = 4096,
    int TextSize = 17, bool Rain = true, string Model = "", bool SearchDefault = true, bool AllowHelpers = false,
    int ContextSize = 0, string[]? ModelFolders = null, bool CheckUpdates = true)
{
    public Options Validate()
    {
        if (Port is < 1024 or > 65535 || Temperature is < 0 or > 2 || !double.IsFinite(Temperature) ||
            Limit is < 64 or > 65536 || ContextSize is not (0 or 8192 or 16384 or 32768 or 65536) ||
            TextSize is < 13 or > 26 || !Privacy.Label(Model, 512))
            throw new Notice("Check the port, response length and model settings.");
        if (ModelFolders is { Length: > 12 } || ModelFolders?.Any(path =>
            !Privacy.Label(path, 512) || !Path.IsPathFullyQualified(path) || path.StartsWith(@"\\") ||
            path.AsSpan(2).Contains(':')) == true)
            throw new Notice("Choose up to 12 model folders on this PC.");
        return this;
    }
}

internal sealed record Citation(string Title, string Address, string Excerpt);
internal sealed record Turn(string Role, string Text, string Model = "", bool Partial = false, Citation[]? Sources = null,
    string? Image = null, double Seconds = 0, bool Truncated = false, string Reason = "",
    [property: System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingDefault)]
    int Omitted = 0)
{
    string? inline = Image;
    public string? Image
    {
        get => inline ?? Photo?.Url();
        init { inline = value; Photo = null; }
    }
    [System.Text.Json.Serialization.JsonIgnore] internal Workspace.SavedPhoto? Photo { get; init; }
    // A reply written again, or a message edited on another device: which of the kept versions this is.
    [System.Text.Json.Serialization.JsonIgnore] internal MessageVersion? Version { get; init; }
    // Other pictures of a message from a phone or Mac. Only shown; a message from here has one.
    [System.Text.Json.Serialization.JsonIgnore] internal string[] MorePhotos { get; init; } = [];
    [System.Text.Json.Serialization.JsonIgnore] internal bool InProgress { get; init; }
    [System.Text.Json.Serialization.JsonIgnore] internal ReplyActivity? Activity { get; init; }
    [System.Text.Json.Serialization.JsonIgnore] internal CouncilWork? Council { get; init; }
    // Why the reply ended early, then the service's own lines about it ("No program was run for this
    // reply, although it says so"). The person has to see these: they correct what the reply says.
    [System.Text.Json.Serialization.JsonIgnore] internal string Ended { get; init; } = "";
    [System.Text.Json.Serialization.JsonIgnore] internal string[] Notes { get; init; } = [];
    // Documents this reply wrote, as the service keeps them.
    [System.Text.Json.Serialization.JsonIgnore] internal ArtifactLink[] Made { get; init; } = [];
}
// Index counts from 0, the oldest.
internal sealed record MessageVersion(string MessageId, int Index, int Count);
internal sealed class Conversation
{
    // Fingerprint the exact bytes we opened. Historical files need no migration.
    [System.Text.Json.Serialization.JsonIgnore] internal byte[]? Revision { get; set; }
    [System.Text.Json.Serialization.JsonIgnore] internal string[] SavedPhotos { get; set; } = [];
    [System.Text.Json.Serialization.JsonIgnore] public string EarlierSource { get; set; } = "";
    [System.Text.Json.Serialization.JsonIgnore] public string? ServiceId { get; set; }
    [System.Text.Json.Serialization.JsonIgnore] public bool Generating { get; set; }
    [System.Text.Json.Serialization.JsonIgnore] public bool Asking { get; set; } // its reply waits for an answer
    [System.Text.Json.Serialization.JsonIgnore] internal WaitingMessage[] Waiting { get; set; } = [];
    [System.Text.Json.Serialization.JsonIgnore] internal int Folders { get; set; }
    [System.Text.Json.Serialization.JsonIgnore] internal string Effort { get; set; } = "auto";
    // "" in a chat that isn't on the service yet: nothing chosen, so the service's own choice for new chats.
    [System.Text.Json.Serialization.JsonIgnore] internal string Council { get; set; } = "";
    // Chosen before the chat exists on the service.
    [System.Text.Json.Serialization.JsonIgnore] internal string[] NewFolders { get; set; } = [];
    [System.Text.Json.Serialization.JsonIgnore] public string ProjectId { get; set; } = "";
    [System.Text.Json.Serialization.JsonIgnore] public string ProjectName { get; set; } = "";
    public Guid Id { get; init; } = Guid.NewGuid();
    public string Title { get; set; } = "New conversation";
    public DateTimeOffset Updated { get; set; } = DateTimeOffset.UtcNow;
    public bool? Search { get; set; }
    public bool Pinned { get; set; }
    public bool Archived { get; set; }
    [System.Text.Json.Serialization.JsonIgnore] public bool Earlier { get; set; }
    [System.Text.Json.Serialization.JsonIgnore] public bool Temporary { get; init; }
    public List<Turn> Turns { get; init; } = [];
    [System.Text.Json.Serialization.JsonIgnore] public string Draft { get; set; } = "";
    [System.Text.Json.Serialization.JsonIgnore] public string? PendingImage { get; set; }
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Valid => Id != Guid.Empty && Privacy.Label(Title, 250) && Turns != null && Turns.All(Privacy.ValidTurn);
}
internal static partial class Privacy
{
    public const string ImagePrefix = "data:image/jpeg;base64,";
    public static bool Image(string url)
    {
        if (url.Length is < 32 or > 4_194_304 || !url.StartsWith(ImagePrefix + "/9j/", StringComparison.Ordinal)) return false;
        return System.Buffers.Text.Base64.IsValid(url.AsSpan(ImagePrefix.Length));
    }
    [GeneratedRegex(@"(?i)@|://|\\\\|[a-z]:[\\/]|\b(?:\d{1,3}\.){3}\d{1,3}\b|(?:\d[\s()+.-]*){7}|[\w-]{30,}|\b(?:localhost|www\.)|\b[\w-]+\.(?:local|internal|com|org|dev|net|io|ai)\b|(?:^|\s)/[\w.-]+/")]
    private static partial Regex Personal();
    public static bool Label(string? text, int max) => text != null && text.Length <= max && !text.Any(char.IsControl) && !Secret(text);
    public static bool ValidCitation(Citation? source)
    {
        if (source == null || !Label(source.Title, 150) || !Label(source.Excerpt, 450) ||
            !Label(source.Address, 8192) || !OracleService.External(source.Address)) return false;
        // Saved search links use the public page path only. Private URL parameters must never be persisted.
        var uri = new Uri(source.Address);
        return uri.Query == "" && uri.Fragment == "" && !Secret(Uri.UnescapeDataString(uri.AbsolutePath));
    }
    public static bool ValidTurn(Turn? turn) => turn != null && turn.Role is "user" or "assistant" &&
        turn.Text is { Length: <= 1_000_000 } && !Secret(turn.Text) && Label(turn.Model, 1024) &&
        Label(turn.Reason, 320) && turn.Omitted >= 0 &&
        (turn.Photo != null ? turn.Role == "user" : turn.Image == null || turn.Role == "user" && Image(turn.Image)) &&
        (turn.Sources == null || turn.Sources.Length <= 4 && turn.Sources.All(ValidCitation));
    public static bool Public(string text) => text.Trim().Length is >= 2 and <= 150 && !text.Any(char.IsControl) && !Secret(text) && !Personal().IsMatch(text);
    public static string Short(string text, int max)
    {
        var s = string.Join(' ', text.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        if (s.Length <= max) return s;
        int end = max - 1;
        if (char.IsHighSurrogate(s[end - 1])) end--;
        return s[..end] + "…";
    }
}

internal sealed partial class Workspace
{
    const int MaxFileBytes = 16_777_216;
    const string Conflict = "This chat changed or was deleted elsewhere. Your changes were not saved. Make a branch to keep a separate copy.";
    readonly string folder;
    readonly string? earlier;
    public int Unreadable { get; private set; }
    public Workspace(string root, string? previous = null)
    {
        folder = Directory.CreateDirectory(root).FullName;
        if ((File.GetAttributes(folder) & FileAttributes.ReparsePoint) != 0) throw new IOException("Choose a local profile.");
        if (previous != null && Directory.Exists(previous) && !File.GetAttributes(previous).HasFlag(FileAttributes.ReparsePoint) &&
            !Path.GetFullPath(previous).Equals(folder, StringComparison.OrdinalIgnoreCase)) earlier = previous;
    }
    string FileFor(Guid id) => Path.Combine(folder, id.ToString("N") + ".json");
    static readonly JsonSerializerOptions ReadOptions = new() { AllowDuplicateProperties = false };
    static FileStream OpenSnapshot(string file)
    {
        if (File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint)) throw new InvalidDataException();
        return new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
    }
    static T Read<T>(string file)
    {
        using var snapshot = OpenSnapshot(file);
        long size = snapshot.Length;
        if (size > MaxFileBytes) throw new InvalidDataException();
        var bytes = new byte[(int)size];
        snapshot.ReadExactly(bytes);
        var item = JsonSerializer.Deserialize<T>(bytes, ReadOptions) ?? throw new InvalidDataException();
        if (item is Conversation chat)
        {
            chat.Revision = SHA256.HashData(bytes);
            RestorePhotos(file, chat);
        }
        return item;
    }

    // Cooperating writers hold the same short-lived lease for comparison and
    // replacement/deletion. No waiting on the UI thread and no persistent index.
    static FileStream AcquireWriter(string path)
    {
        try
        {
            // Ownership is the exclusive handle, not the file's existence.
            // A crash can leave the name behind. Never follow a linked lease.
            var lease = new FileInfo(path + ".lock");
            if (lease.LinkTarget != null || lease.Exists && lease.Attributes.HasFlag(FileAttributes.ReparsePoint))
                throw new Notice("The chat lock is a link. Check the local profile before saving.");
            return new FileStream(lease.FullName, FileMode.OpenOrCreate, FileAccess.Write,
                FileShare.None, 1, FileOptions.DeleteOnClose);
        }
        // The first writer may already have closed the handle by this point.
        catch (IOException error) when ((error.HResult & 0xffff) is 32 or 80 or 183 || File.Exists(path + ".lock"))
        {
            throw new Notice("Another window is saving this chat. Wait a moment and try again.");
        }
        catch (UnauthorizedAccessException) when (File.Exists(path + ".lock"))
        {
            throw new Notice("The chat is locked or read-only. Close other windows and try again.");
        }
    }
    static void CheckRevision(string path, byte[]? expected)
    {
        if (expected == null)
        {
            if (File.Exists(path)) throw new Notice(Conflict);
            return;
        }
        try
        {
            using var current = OpenSnapshot(path);
            if (current.Length > MaxFileBytes || !SHA256.HashData(current).AsSpan().SequenceEqual(expected))
                throw new Notice(Conflict);
        }
        catch (FileNotFoundException) { throw new Notice(Conflict); }
    }
    static void Write<T>(string path, T value, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        var photos = value is Conversation c && c.Turns.Any(t => t.Photo != null || t.Image != null)
            ? new PhotoPlan(path, c, token) : null;
        var bytes = photos?.Json ?? JsonSerializer.SerializeToUtf8Bytes(value);
        if (bytes.Length > MaxFileBytes) throw new Notice("This chat has reached its storage limit. Start another conversation.");
        var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var file = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                file.Write(bytes); file.Flush(true);
            }
            token.ThrowIfCancellationRequested();
            if (value is Conversation chat)
            {
                var revision = SHA256.HashData(bytes);
                using var writer = AcquireWriter(path);
                CheckRevision(path, chat.Revision);
                List<string> created = [];
                try
                {
                    photos?.Publish(created, token);
                    token.ThrowIfCancellationRequested();
                    File.Move(tmp, path, overwrite: chat.Revision != null);
                }
                catch
                {
                    RetirePhotos(path, created);
                    throw;
                }
                chat.Revision = revision;
                RetirePhotos(path, chat.SavedPhotos.Where(hash => photos?.Keep.Contains(hash) != true));
                chat.SavedPhotos = photos == null ? [] : [.. photos.Keep];
            }
            else File.Move(tmp, path, true);
        }
        finally { if (File.Exists(tmp)) File.Delete(tmp); }
    }
    string Config => Path.Combine(folder, "options.json");
    public bool Configured => File.Exists(Config);
    public Options Settings()
    {
        try { return File.Exists(Config) ? Read<Options>(Config).Validate() : new(); }
        catch { Unreadable++; return new(); }
    }
    public List<Conversation> History() => Scan(folder, false);
    public List<Conversation> Previous()
    {
        try { return earlier == null ? [] : Scan(earlier, true); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { Unreadable++; return []; }
    }
    List<Conversation> Scan(string directory, bool prior)
    {
        var all = new List<Conversation>();
        foreach (var path in Directory.EnumerateFiles(directory, "*.json"))
        {
            if (!Guid.TryParseExact(Path.GetFileNameWithoutExtension(path), "N", out var key)) continue;
            try
            {
                var item = Read<Conversation>(path);
                if (!item.Valid || item.Id != key) throw new InvalidDataException();
                item.Earlier = prior; item.EarlierSource = prior ? "Oracle 1" : ""; all.Add(item);
            }
            catch { Unreadable++; }
        }
        return all.OrderByDescending(c => c.Updated).ToList();
    }
    public void Save(Options options) => Write(Config, options.Validate());
    public void Save(Conversation chat) => Persist(chat, default);
    static Conversation Snapshot(Conversation chat, List<Turn> turns) => new()
    {
        Revision = chat.Revision,
        SavedPhotos = chat.SavedPhotos,
        Id = chat.Id,
        Title = chat.Title,
        Updated = chat.Updated,
        Search = chat.Search,
        Pinned = chat.Pinned,
        Archived = chat.Archived,
        Turns = turns
    };
    public async Task SaveAsync(Conversation chat, CancellationToken token)
    {
        if (chat.ServiceId != null || chat.Earlier || chat.Temporary) throw new Notice("Only locally saved chats can be updated.");
        // Capture the turn list on the dispatcher. Serialization, validation and
        // durable writes run off the UI thread, without unsent drafts or images.
        var snapshot = Snapshot(chat, chat.Turns.Select(t => t?.Sources == null ? t! :
            t with { Sources = [.. t.Sources] }).ToList());
        await Task.Run(() => Persist(snapshot, token), token);
        chat.Revision = snapshot.Revision;
        chat.SavedPhotos = snapshot.SavedPhotos;
        chat.Updated = snapshot.Updated;
    }
    void Persist(Conversation chat, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (chat.ServiceId != null) throw new Notice("Use the Oracle service to update this chat.");
        if (chat.Temporary) throw new Notice("Temporary conversations stay out of history.");
        if (chat.Earlier) throw new Notice("Branch this earlier conversation to continue in Oracle 4.");
        if (!chat.Valid) throw new Notice("Check the chat for private credentials or invalid content before saving.");
        var before = chat.Updated;
        chat.Updated = DateTimeOffset.UtcNow;
        try { Write(FileFor(chat.Id), chat, token); }
        catch { chat.Updated = before; throw; }
    }
    public void Delete(Conversation chat)
    {
        if (chat.ServiceId != null || chat.Earlier || chat.Temporary) throw new Notice("Only saved Oracle 4 chats can be deleted here.");
        if (chat.Revision == null) throw new Notice(Conflict);
        var path = FileFor(chat.Id);
        using var writer = AcquireWriter(path);
        CheckRevision(path, chat.Revision);
        File.Delete(path);
        RetirePhotos(path, chat.SavedPhotos);
    }
}
