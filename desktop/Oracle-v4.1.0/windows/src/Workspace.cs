using System.IO;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

internal sealed class Notice(string text) : Exception(text);

internal sealed record Options(int Port = 8080, bool Java = false, double Temperature = .7, int Limit = 1024,
    int TextSize = 17, bool Rain = true, string Model = "", bool SearchDefault = true, bool AllowHelpers = false)
{
    public Options Validate()
    {
        if (Port is < 1024 or > 65535 || Temperature is < 0 or > 2 || !double.IsFinite(Temperature) ||
            Limit is < 64 or > 8192 || TextSize is < 13 or > 26 || !Privacy.Label(Model, 512))
            throw new Notice("Check the port, response length and model settings.");
        return this;
    }
}

internal sealed record Citation(string Title, string Address, string Excerpt);
internal sealed record Turn(string Role, string Text, string Model = "", bool Partial = false, Citation[]? Sources = null, string? Image = null, double Seconds = 0, bool Truncated = false);
internal sealed class Conversation
{
    [System.Text.Json.Serialization.JsonIgnore] public string EarlierSource { get; set; } = "";
    [System.Text.Json.Serialization.JsonIgnore] public string? ServiceId { get; set; }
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
    [GeneratedRegex(@"(?i)\b(?:password|passwd|passphrase|passcode|(?:(?:access|refresh|session|auth|id)[_ -]?)?token|api[_ -]?key|authorization|(?:client[_ -]?)?secret|private[_ -]?key)[""']?\s*[:=]|\bbearer\s+[a-z\d._-]{8,}|(?:sk-|ghp_|github_pat_|AKIA)[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY", RegexOptions.CultureInvariant)]
    private static partial Regex Sensitive();
    [GeneratedRegex(@"(?i)@|://|\\\\|[a-z]:[\\/]|\b(?:\d{1,3}\.){3}\d{1,3}\b|(?:\d[\s()+.-]*){7}|[\w-]{30,}|\b(?:localhost|www\.)|\b[\w-]+\.(?:local|internal|com|org|dev|net|io|ai)\b|(?:^|\s)/[\w.-]+/")]
    private static partial Regex Personal();
    public static bool Secret(string text) => Sensitive().IsMatch(text);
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
        (turn.Image == null || turn.Role == "user" && Image(turn.Image)) &&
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

internal sealed class Workspace
{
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
    static T Read<T>(string file)
    {
        if (new FileInfo(file).Length > 16_777_216 || File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint))
            throw new InvalidDataException();
        return JsonSerializer.Deserialize<T>(File.ReadAllBytes(file), ReadOptions) ?? throw new InvalidDataException();
    }
    static void Write<T>(string path, T value, CancellationToken token = default)
    {
        token.ThrowIfCancellationRequested();
        var bytes = JsonSerializer.SerializeToUtf8Bytes(value);
        if (bytes.Length > 16_777_216) throw new Notice("This chat has reached its storage limit. Start another conversation.");
        var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            using (var file = new FileStream(tmp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                file.Write(bytes); file.Flush(true);
            }
            token.ThrowIfCancellationRequested();
            File.Move(tmp, path, true);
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
    public async Task SaveAsync(Conversation chat, CancellationToken token)
    {
        if (chat.ServiceId != null || chat.Earlier || chat.Temporary) throw new Notice("Only locally saved chats can be updated.");
        // Capture the turn list on the dispatcher. Serialization, validation and
        // durable writes run off the UI thread, without unsent drafts or images.
        var snapshot = new Conversation
        {
            Id = chat.Id,
            Title = chat.Title,
            Updated = chat.Updated,
            Search = chat.Search,
            Pinned = chat.Pinned,
            Archived = chat.Archived,
            Turns = chat.Turns.ToList()
        };
        await Task.Run(() => Persist(snapshot, token), token);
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
        File.Delete(FileFor(chat.Id));
    }
}
