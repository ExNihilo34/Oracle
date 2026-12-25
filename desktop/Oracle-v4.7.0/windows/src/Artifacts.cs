using System.Globalization;
using System.Net.Http;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

// Where a reply's text holds a document: from its title line up to the end of its code block.
internal sealed record ArtifactBlock(string Title, string Language, string Content, int Start, int End, bool Closed);
// The service's note on a reply: its document number At is kept as version Version of Id.
internal sealed record ArtifactLink(string Id, int Version, string Title, string Kind, string Language, int At);
internal sealed record ArtifactInfo(string Id, string Title, string Kind, string Language, int Versions, string Chat, DateTimeOffset Updated);
internal sealed record ArtifactVersion(int Number, string Content, DateTimeOffset At, string Model);
internal sealed record Artifact(string Id, string Title, string Kind, string Language, ArtifactVersion[] History);

// Documents, pages and programs a model wrote as something to keep. The rules are oracle/artifacts.py's;
// tests/fixtures/artifact_cases.json holds the service, Oracle's page and this app to the same cases.
internal static partial class Artifacts
{
    internal const int MaxTitle = 120, MaxLanguage = 24, MaxContent = 1_000_000;
    [GeneratedRegex(@"^[ \t]{0,3}(?:\*\*|__|#{1,6}[ \t]+)?artifact[ \t]*:[ \t]*(\S.*?)?[ \t]*\z", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)] private static partial Regex TitleLine();
    [GeneratedRegex(@"^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)[^`]*\z")] private static partial Regex FenceLine();

    static string OneLine(string text) => string.Join(' ', text.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
    internal static string CleanTitle(string raw)
    {
        string text = OneLine(raw).Trim('*', '`', '"', '“', '”', '\'', ' ', '\t');
        if (text.Length > 4 && text.StartsWith("__", StringComparison.Ordinal) && text.EndsWith("__", StringComparison.Ordinal)) text = text[2..^2].Trim();
        var kept = new StringBuilder();
        int count = 0;
        foreach (var rune in text.EnumerateRunes())
            if (Rune.GetUnicodeCategory(rune) is not (UnicodeCategory.Control or UnicodeCategory.Format or UnicodeCategory.Surrogate or UnicodeCategory.PrivateUse or UnicodeCategory.OtherNotAssigned) &&
                count++ < MaxTitle) kept.Append(rune);
        return kept.ToString().Trim() is { Length: > 0 } title ? title : "Untitled";
    }
    // Letter case and spacing make no other document of it.
    internal static bool SameTitle(string a, string b) => OneLine(a.Normalize(NormalizationForm.FormKC)).Equals(OneLine(b.Normalize(NormalizationForm.FormKC)), StringComparison.OrdinalIgnoreCase);
    static (char Mark, int Length, string Language)? Fence(string line)
    {
        // A long line without a fence is not looked at letter by letter.
        if (!line.AsSpan().TrimStart(' ').StartsWith("```") && !line.AsSpan().TrimStart(' ').StartsWith("~~~")) return null;
        var found = FenceLine().Match(line);
        if (!found.Success) return null;
        string run = found.Groups[1].Value, language = found.Groups[2].Value.ToLowerInvariant();
        return (run[0], run.Length, language.Length > MaxLanguage ? language[..MaxLanguage] : language);
    }
    static bool Closes(string line, char mark, int length)
    {
        string text = line.Trim(' ', '\t');
        return line.Length - line.TrimStart(' ').Length <= 3 && text.Length >= length && text.All(c => c == mark);
    }
    // The last line of the block that opens at this fence. A Markdown document may hold code blocks of
    // its own: a fence with a language opens one, and the next bare fence closes that one.
    static (int Last, bool Closed) BlockEnd(string[] lines, int at)
    {
        var (mark, length, language) = Fence(lines[at])!.Value;
        bool nested = Known(language) == "markdown";
        (char Mark, int Length)? inner = null;
        for (int k = at + 1; k < lines.Length; k++)
        {
            if (inner is { } within)
            {
                if (Closes(lines[k], within.Mark, within.Length)) inner = null;
                continue;
            }
            if (Closes(lines[k], mark, length)) return (k, true);
            if (nested && Fence(lines[k]) is { Language.Length: > 0 } other) inner = (other.Mark, other.Length);
        }
        return (lines.Length - 1, false);
    }

    // text: with \n at the end of its lines. Start and End count in it.
    internal static ArtifactBlock[] Parse(string text)
    {
        if (!text.Contains("artifact", StringComparison.OrdinalIgnoreCase)) return [];
        string[] lines = text.Split('\n');
        var starts = new int[lines.Length];
        for (int i = 1; i < lines.Length; i++) starts[i] = starts[i - 1] + lines[i - 1].Length + 1;
        var found = new List<ArtifactBlock>();
        for (int i = 0; i < lines.Length; i++)
        {
            int at = i + 1;
            var title = lines[i].Length <= 2000 ? TitleLine().Match(lines[i]) : Match.Empty;
            if (title.Success && at < lines.Length && lines[at].All(c => c is ' ' or '\t')) at++;
            if (title.Success && at < lines.Length && Fence(lines[at]) is { } opened)
            {
                var (last, closed) = BlockEnd(lines, at);
                found.Add(new(CleanTitle(title.Groups[1].Value), opened.Language, string.Join("\n", lines[(at + 1)..Math.Max(at + 1, closed ? last : last + 1)]),
                    starts[i], starts[last] + lines[last].Length, closed));
                i = last;
            }
            // Nothing in an ordinary code block counts.
            else if (Fence(lines[i]) != null) i = BlockEnd(lines, i).Last;
        }
        return [.. found];
    }

    static string Known(string language) => language switch
    {
        "html" or "htm" or "xhtml" => "html", "svg" => "svg", "markdown" or "md" or "mdx" => "markdown",
        "" or "text" or "txt" or "plain" or "plaintext" => "text", _ => ""
    };
    internal static string KindOf(string language, string content)
    {
        string kind = Known(language);
        if (kind is "html" or "svg" or "markdown") return kind;
        string head = content[..Math.Min(400, content.Length)].TrimStart().ToLowerInvariant();
        if (kind == "text" || language == "xml")
        {
            if (head.StartsWith("<!doctype html", StringComparison.Ordinal) || head.StartsWith("<html", StringComparison.Ordinal)) return "html";
            if (head.StartsWith("<svg", StringComparison.Ordinal) || head.StartsWith("<?xml", StringComparison.Ordinal) && head.Contains("<svg")) return "svg";
        }
        return kind.Length > 0 ? kind : "code";
    }
    internal static string Words(string kind, string language) => kind switch
    {
        "html" => "Page", "svg" => "Drawing", "markdown" => "Document", "text" => "Text", _ => language.Length > 0 ? char.ToUpperInvariant(language[0]) + language[1..] : "Code"
    };
    static string Extension(string language, string kind) => kind is "html" or "svg" ? kind : kind == "markdown" ? "md" : language switch
    {
        "mdx" => "mdx", "python" or "py" => "py", "javascript" or "js" => "js", "jsx" => "jsx", "typescript" or "ts" => "ts", "tsx" => "tsx", "json" => "json",
        "css" => "css", "scss" => "scss", "bash" or "sh" or "shell" or "zsh" => "sh", "powershell" or "ps1" or "pwsh" => "ps1", "batch" or "bat" or "cmd" => "bat",
        "c" => "c", "cpp" or "c++" => "cpp", "csharp" or "cs" => "cs", "java" => "java", "kotlin" => "kt", "swift" => "swift", "go" => "go", "rust" or "rs" => "rs",
        "ruby" or "rb" => "rb", "php" => "php", "sql" => "sql", "yaml" or "yml" => "yaml", "toml" => "toml", "ini" => "ini", "csv" => "csv", "tsv" => "tsv", "xml" => "xml",
        "latex" or "tex" => "tex", "r" => "r", "lua" => "lua", "perl" => "pl", "dart" => "dart", "mermaid" => "mmd", "dockerfile" => "Dockerfile", "makefile" => "Makefile",
        "diff" => "diff", _ => "txt"
    };
    // A name every file system takes, offered when a copy is saved.
    internal static string FileName(string title, string language, string kind)
    {
        string ending = Extension(language, kind);
        string name = OneLine(string.Concat(CleanTitle(title).Select(c => c < 32 || "<>:\"/\\|?*".Contains(c) ? '-' : c))).Trim(' ', '.');
        if (name.Length > 80) name = name[..(char.IsHighSurrogate(name[79]) ? 79 : 80)].Trim(' ', '.');
        if (name.Length == 0) name = "artifact";
        if (Reserved().IsMatch(name)) name += "-artifact";
        if (char.IsUpper(ending[0])) return name.Equals(ending, StringComparison.OrdinalIgnoreCase) ? name : name + "." + ending;
        return name.EndsWith("." + ending, StringComparison.OrdinalIgnoreCase) ? name : name + "." + ending;
    }
    // Windows keeps these names for devices, also with an ending behind them.
    [GeneratedRegex(@"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\.|\z)", RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)] private static partial Regex Reserved();

    internal static bool ArtifactId(string id) => id.Length is >= 8 and <= 32 && id.All(char.IsAsciiHexDigitLower);
    static JsonElement Field(JsonElement row, string key) => row.ValueKind == JsonValueKind.Object && row.TryGetProperty(key, out var value) ? value : default;
    static string Text(JsonElement row, string key) => Field(row, key) is { ValueKind: JsonValueKind.String } value ? value.GetString()! : "";
    static int Number(JsonElement row, string key) => Field(row, key) is { ValueKind: JsonValueKind.Number } value && value.TryGetInt32(out int n) && n >= 0 ? n : -1;
    static DateTimeOffset Time(JsonElement row, string key) => Field(row, key) is { ValueKind: JsonValueKind.String } value && value.TryGetDateTimeOffset(out var at) ? at : default;
    static string Kind(JsonElement row) => Text(row, "kind") is "html" or "svg" or "markdown" or "code" or "text" ? Text(row, "kind") : "text";
    static string Language(JsonElement row) => Text(row, "language") is { Length: <= MaxLanguage } language ? language : "";

    internal static ArtifactLink[] Links(JsonElement message) => Field(message, "artifacts") is not { ValueKind: JsonValueKind.Array } list ? [] :
        [.. list.EnumerateArray().Take(12).Where(a => ArtifactId(Text(a, "id")) && Number(a, "version") > 0 && Number(a, "at") >= 0)
            .Select(a => new ArtifactLink(Text(a, "id"), Number(a, "version"), CleanTitle(Text(a, "title")), Kind(a), Language(a), Number(a, "at")))];
    internal static ArtifactInfo[] List(JsonElement root) => Field(root, "artifacts") is not { ValueKind: JsonValueKind.Array } list ? throw new JsonException() :
        [.. list.EnumerateArray().Take(2000).Where(a => ArtifactId(Text(a, "id")))
            .Select(a => new ArtifactInfo(Text(a, "id"), CleanTitle(Text(a, "title")), Kind(a), Language(a), Math.Max(1, Number(a, "versions")), OneLine(Privacy.Mask(Text(a, "chatTitle"))), Time(a, "updatedAt")))];
    internal static Artifact Read(JsonElement root)
    {
        if (!ArtifactId(Text(root, "id")) || Field(root, "history") is not { ValueKind: JsonValueKind.Array } list) throw new JsonException();
        ArtifactVersion[] history = [.. list.EnumerateArray().Where(v => Number(v, "n") > 0 && Field(v, "content").ValueKind == JsonValueKind.String)
            .Select(v => new ArtifactVersion(Number(v, "n"), Text(v, "content"), Time(v, "createdAt"), OneLine(Text(v, "modelName")))).OrderBy(v => v.Number)];
        return history.Length == 0 ? throw new JsonException() : new(Text(root, "id"), CleanTitle(Text(root, "title")), Kind(root), Language(root), history);
    }
}

internal sealed partial class OracleChats
{
    const string LateArtifact = "Oracle took too long. Try again.";
    static string ArtifactPath(string id) => Artifacts.ArtifactId(id) ? "api/artifacts/" + id : throw new Notice("Invalid document.");
    // chat or project: only what was made there. Neither: everything.
    internal Task<ArtifactInfo[]> ListArtifacts(string chat, string project, CancellationToken token) =>
        Request(HttpMethod.Get, "api/artifacts" + (chat.Length > 0 ? "?chat=" + Id(chat) : project.Length > 0 ? "?project=" + Id(project) : ""), null, Artifacts.List, token, 8 << 20, explained: true, late: LateArtifact);
    // With every version that is kept, 40 at most.
    internal Task<Artifact> Artifact(string id, CancellationToken token) =>
        Request(HttpMethod.Get, ArtifactPath(id), null, Artifacts.Read, token, 160 << 20, explained: true, late: LateArtifact);
    internal async Task DeleteArtifact(string id, CancellationToken token)
    {
        string path = ArtifactPath(id);
        await ConfirmService(token);
        if (!await Request(HttpMethod.Delete, path, new { }, root => Flag(root, "ok"), token, explained: true, late: LateArtifact)) throw new Notice("Oracle did not confirm that this was deleted.");
    }
}
