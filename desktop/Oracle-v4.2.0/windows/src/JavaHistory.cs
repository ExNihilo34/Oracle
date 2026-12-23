using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace OracleWindows;

// A snapshot of Java's visible text only. Java owns its files, revisions and in-flight replies.
internal static class JavaHistory
{
    const int MaxBytes = 16 * 1024 * 1024;
    static readonly JsonDocumentOptions Strict = new() { AllowDuplicateProperties = false, MaxDepth = 48 };

    static bool Id(string s) => s.Length is >= 8 and <= 32 && s.All(char.IsAsciiHexDigitLower);
    static bool Unreadable(Exception e) => e is IOException or UnauthorizedAccessException or InvalidDataException
        or JsonException or InvalidOperationException or ArgumentException or NotSupportedException;

    // Check from the drive down, so a junction cannot redirect a profile or project lookup.
    static void Local(string path)
    {
        if (!Path.IsPathFullyQualified(path) || path.StartsWith('\\') || path.StartsWith("//", StringComparison.Ordinal)
            || (OperatingSystem.IsWindows() && (!char.IsAsciiLetter(path[0]) || path.AsSpan(2).Contains(':'))))
            throw new InvalidDataException();
        var full = Path.GetFullPath(path);
        var part = Path.GetPathRoot(full)!;
        if (new DriveInfo(part).DriveType != DriveType.Fixed) throw new InvalidDataException();
        foreach (var name in full[part.Length..].Split(Path.DirectorySeparatorChar, StringSplitOptions.RemoveEmptyEntries))
        {
            part = Path.Combine(part, name);
            if ((File.GetAttributes(part) & (FileAttributes.ReparsePoint | FileAttributes.Offline)) != 0)
                throw new InvalidDataException();
        }
    }

    static JsonDocument Open(string path, ref long remaining)
    {
        Local(path);
        using var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read | FileShare.Delete);
        if (input.Length is < 2 or > MaxBytes || input.Length > remaining) throw new InvalidDataException();
        remaining -= input.Length;
        return JsonDocument.Parse(input, Strict);
    }

    static string Text(JsonElement obj, string key) =>
        obj.TryGetProperty(key, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString()! : "";
    static bool Flag(JsonElement obj, string key) => obj.TryGetProperty(key, out var value) && value.GetBoolean();

    static string Project(string home, string id, ref long remaining)
    {
        try
        {
            using var doc = Open(Path.Combine(home, "library", $"project-{id}.json"), ref remaining);
            var root = doc.RootElement;
            var name = Text(root, "name");
            if (Text(root, "id") == id && Privacy.Label(name, 200) && !string.IsNullOrWhiteSpace(name))
                return Privacy.Short(name, 70) + " · ";
        }
        catch (Exception e) when (Unreadable(e)) { } // A missing project must not hide its chats.
        return "";
    }

    static Conversation ReadChat(JsonElement root, string id)
    {
        if (Text(root, "id") != id || !root.TryGetProperty("updatedAt", out var stamp)
            || !stamp.TryGetDateTimeOffset(out var updated) || !root.TryGetProperty("messages", out var messages)
            || messages.GetArrayLength() > 8192) throw new InvalidDataException();
        string title = Text(root, "title");
        var chat = new Conversation
        {
            Id = new Guid(SHA256.HashData(Encoding.ASCII.GetBytes("Oracle-Java-v1/chats/" + id)).AsSpan(0, 16)),
            Earlier = true, EarlierSource = Flag(root, "archived") ? "Java archive" : "Java",
            Updated = updated, Search = false, Pinned = Flag(root, "starred"),
            Title = Privacy.Label(title, 500) && !string.IsNullOrWhiteSpace(title) ? Privacy.Short(title, 170) : "Java chat"
        };
        foreach (var row in messages.EnumerateArray())
        {
            var role = Text(row, "role");
            if (role is not ("user" or "assistant")) continue;
            string content = Text(row, "content");
            bool partial = Flag(row, "pending") || row.TryGetProperty("error", out _);
            if (string.IsNullOrWhiteSpace(content))
            {
                if (role == "user" && row.TryGetProperty("images", out var images) && images.GetArrayLength() > 0)
                    content = "[Photo omitted]";
                else if (partial) content = "[Incomplete reply]";
                else continue;
            }
            string model = role == "assistant" ? Text(row, "modelName") : "";
            chat.Turns.Add(new Turn(role, content, Privacy.Label(model, 1024) ? model : "", partial,
                Truncated: Flag(row, "truncated")));
        }
        if (!chat.Valid) throw new InvalidDataException();
        return chat;
    }

    internal static (List<Conversation> Chats, int Skipped) Read(string javaHome)
    {
        List<Conversation> chats = [];
        var projects = new Dictionary<string, string>(StringComparer.Ordinal);
        long remaining = 64L * 1024 * 1024;
        int skipped = 0;
        try
        {
            var folder = Path.Combine(javaHome, "chats");
            Local(folder);
            foreach (var path in Directory.EnumerateFiles(folder, "*.json"))
            {
                var id = Path.GetFileNameWithoutExtension(path);
                if (!Id(id) || !path.EndsWith(".json", StringComparison.Ordinal)) continue;
                if (chats.Count + skipped >= 4096) { skipped++; break; }
                try
                {
                    using var doc = Open(path, ref remaining);
                    var chat = ReadChat(doc.RootElement, id);
                    if (chat.Turns.Count == 0) continue;
                    var project = Text(doc.RootElement, "projectId");
                    if (Id(project))
                    {
                        if (!projects.TryGetValue(project, out var prefix))
                            projects[project] = prefix = Project(javaHome, project, ref remaining);
                        chat.Title = prefix + chat.Title;
                    }
                    if (!Privacy.Label(chat.Title, 250)) throw new InvalidDataException();
                    chats.Add(chat);
                }
                catch (Exception e) when (Unreadable(e)) { skipped++; }
            }
        }
        catch (Exception e) when (e is DirectoryNotFoundException or FileNotFoundException) { }
        catch (Exception e) when (Unreadable(e)) { skipped++; }
        return (chats, skipped);
    }
}
