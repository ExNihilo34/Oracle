using System.Text;
using System.Text.RegularExpressions;

namespace OracleWindows;

// What Auto may answer by itself. The default for anything unknown is to ask.
// This class only reads an already verified request. It never sends a decision,
// and Auto never uses the service's reply-wide permission: every action passes
// through here on its own.
internal readonly record struct AutoVerdict(bool Allow, string Action, string Reason);

internal static partial class AutoApproval
{
    // A model stuck in a loop must not be able to continue without a person.
    internal const int MaxPerReply = 20;

    internal static AutoVerdict Decide(ToolApproval? request, string prompt, bool web, bool screen, int allowed)
    {
        static AutoVerdict Ask(string action, string reason) => new(false, action, reason);
        if (request is not { CanAllow: true, Fingerprint.Length: > 0 }) return Ask("", "the full request isn’t available");
        string action = Describe(request);
        if (screen) return Ask(action, "screen control is on");
        if (Limits(prompt)) return Ask(action, "your message sets a limit on changes");
        if (allowed >= MaxPerReply) return Ask(action, $"it already allowed {MaxPerReply} actions in this reply");
        switch (request.Kind)
        {
            case "code":
                string? obstacle = Program(request.Preview);
                return obstacle == null ? new(true, action, "a calculation without files or network") : Ask(action, obstacle);
            case "folder":
                obstacle = Folder(request, web);
                return obstacle == null ? new(true, action, "a change inside a folder you shared") : Ask(action, obstacle);
            case "google": return Ask(action, "it changes your Google account");
            default: return Ask(action, "Oracle doesn’t recognize this action");
        }
    }

    static string Describe(ToolApproval request) => request.Tool switch
    {
        "run_python" => "Run a program",
        "edit_file" => "Edit " + request.Detail,
        "write_file" => "Replace the text of " + request.Detail,
        "move_file" => "Move " + request.Detail,
        "delete_file" => "Delete " + request.Detail,
        _ => "Google action"
    };

    // A plain instruction in the latest message outranks the mode. A false match
    // only costs one extra question.
    [GeneratedRegex(@"\b(?:do not|don[’']?t|never|without|stop|avoid|no)\s+(?:\w+\s+){0,3}?(?:chang|edit|modif|writ|overwrit|touch|mov|renam|delet|remov|run|execut)\w*|" +
        @"\b(?:ask|check with|confirm with|wait for)\s+me\b|\bread[- ]only\b|\bmy (?:approval|permission|ok)\b",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Limit();
    internal static bool Limits(string prompt) => Limit().IsMatch(prompt);

    // Settings that decide how money moves stay with the person, whatever the folder.
    [GeneratedRegex(@"(?<![a-z])(?:trad(?:e|es|ing|er)|broker(?:age)?|wallet|crypto|portfolio|withdraw(?:al)?|payment|payout|purchase|checkout|" +
        @"live|paper|dry[_ -]?run|real[_ -]?money|leverage|stop[_ -]?loss|position|budget|" +
        @"(?:max|min|limit|cap|risk)[_ -]?(?:\w+[_ -])*(?:usd|loss|order|spend|notional|dollars?|size|exposure))(?![a-z])",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant)]
    private static partial Regex Money();

    static readonly HashSet<string> Runnable = new(StringComparer.OrdinalIgnoreCase)
    {
        ".exe", ".dll", ".com", ".scr", ".msi", ".msix", ".sys", ".bat", ".cmd", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe",
        ".js", ".jse", ".wsf", ".wsh", ".hta", ".reg", ".lnk", ".url", ".jar", ".sh", ".command", ".plist", ".service", ".desktop",
        ".pth", ".so", ".dylib"
    };

    static string? Folder(ToolApproval request, bool web)
    {
        if (request.Tool == "delete_file") return "it deletes something";
        if (request.Tool is not ("edit_file" or "write_file" or "move_file")) return "Oracle doesn’t recognize this action";
        // Text from a web page could steer a file change in the same reply.
        if (web) return "this reply also uses the web";
        var paths = request.Tool == "move_file" ? request.Detail.Split(" → ") : [request.Detail];
        if (paths.Length != (request.Tool == "move_file" ? 2 : 1)) return "the paths aren’t clear";
        foreach (var path in paths)
        {
            var parts = path.Split('/');
            if (parts.Length < 2) return "the paths aren’t clear";
            if (parts.Any(part => part.StartsWith('.') || part.StartsWith("AGENTS", StringComparison.OrdinalIgnoreCase) ||
                part.StartsWith("CLAUDE", StringComparison.OrdinalIgnoreCase) || part.Equals("Startup", StringComparison.OrdinalIgnoreCase)))
                return "it touches a hidden, startup or instruction file";
            int dot = parts[^1].LastIndexOf('.');
            if (dot >= 0 && Runnable.Contains(parts[^1][dot..])) return "it touches a file Windows or macOS can run";
            if (Money().IsMatch(path)) return "it may affect trading or money settings";
        }
        if (request.Tool == "move_file")
        {
            if (request.Question.StartsWith("Move the folder ", StringComparison.Ordinal)) return "it moves a whole folder";
            return paths[0].Split('/')[0] == paths[1].Split('/')[0] ? null : "it moves a file to another shared folder";
        }
        int added = 0, removed = 0;
        foreach (var line in request.Preview.Split('\n').Skip(2))
        {
            if (line.Length == 0 || line[0] is not ('+' or '-')) continue;
            if (line[0] == '+' && line.Length > 1) added++;
            else if (line[0] == '-') removed++;
            if (Money().IsMatch(line)) return "it may affect trading or money settings";
        }
        if (added + removed == 0) return "the change isn’t clear";
        return removed >= 20 && added * 4 < removed ? "it removes most of the affected text" : null;
    }

    // Not a sandbox and not a Python parser. This recognizes only short, plain
    // calculations: a fixed list of modules, no attribute that starts with an
    // underscore, and none of the names that lead from those modules to files,
    // processes, the network or generated code. Names count inside strings and
    // comments too, so the text cannot hide a call. Everything else is reviewed.
    static readonly HashSet<string> Modules = new(StringComparer.Ordinal)
    { "math", "cmath", "statistics", "datetime", "random", "json", "re", "itertools", "collections", "decimal", "fractions", "string", "textwrap", "heapq", "bisect", "calendar" };

    [GeneratedRegex(@"^(?:import (?<m>[a-z]+)(?: as [a-z]+)?(?:, ?(?<m>[a-z]+)(?: as [a-z]+)?)*|from (?<m>[a-z]+) import (?:[A-Za-z][A-Za-z0-9_]*(?: as [A-Za-z][A-Za-z0-9_]*)?(?:, ?|$))+)\z", RegexOptions.CultureInvariant)]
    private static partial Regex Import();

    [GeneratedRegex(@"__|(?<![A-Za-z0-9_])_[A-Za-z]|(?<![A-Za-z0-9_])(?:" +
        "open|exec|eval|compile|input|breakpoint|help|globals|locals|vars|dir|getattr|setattr|delattr|hasattr|memoryview|" +
        "os|sys|io|ntpath|posixpath|path|pathlib|modules|loader|importlib|builtins|bltns|codecs|copyreg|enum|functools|operator|attrgetter|methodcaller|itemgetter|" +
        "reprlib|types|typing|inspect|warnings|linecache|tokenize|locale|abc|numbers|subprocess|shutil|socket|ssl|http|urllib|requests|" +
        "ctypes|threading|multiprocessing|asyncio|signal|pickle|marshal|tempfile|glob|sqlite3|webbrowser|winreg|msvcrt|platform|" +
        "system|popen|spawn|environ|remove|unlink|rmdir|rename|" +
        "[a-z]{2}_(?:frame|code|running|yieldfrom|await)|f_(?:globals|builtins|locals|back|code)|tb_[a-z]+|with_traceback|mro" +
        ")(?![A-Za-z0-9_])", RegexOptions.CultureInvariant)]
    private static partial Regex Reaching();

    static string? Program(string code)
    {
        const string Unclear = "it does more than a plain calculation";
        if (code.Length > 6000 || code.Count(c => c == '\n') > 150) return "the program is long";
        if (Limitless().IsMatch(code)) return "the program may not end by itself";
        // Python folds compatibility characters in names, so check what it will see.
        foreach (var text in new[] { code, code.Normalize(NormalizationForm.FormKC) })
        {
            // 'remove' is also how a plain list or set drops an item, and stays reviewed.
            if (Reaching().IsMatch(text)) return Unclear;
            foreach (var raw in text.Split('\n'))
            {
                string line = raw.Trim();
                if (!ImportWord().IsMatch(line)) continue;
                var match = Import().Match(line);
                if (!match.Success || match.Groups["m"].Captures.Any(m => !Modules.Contains(m.Value))) return Unclear;
            }
        }
        return null;
    }
    [GeneratedRegex(@"(?<![A-Za-z0-9_])import(?![A-Za-z0-9_])", RegexOptions.CultureInvariant)]
    private static partial Regex ImportWord();
    [GeneratedRegex(@"\bwhile\s*\(?\s*(?:True|1|not\s+False)\b", RegexOptions.CultureInvariant)]
    private static partial Regex Limitless();
}
