using System.Net.Http;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

// The Council: several local models work on a reply together before it is written. The same styles
// and words as the web, Mac and iPhone apps (oracle/web/assets/ui/council.js). How the seats work is
// the service's (oracle/council.py); this app chooses the style of a chat and shows what was done.
internal static class CouncilStyles
{
    internal static readonly string[] All = ["off", "merge", "review", "debate", "route", "triumvirate", "magi"];
    internal const string Footnote = "For this chat. A council takes longer than one model: each seat writes first.";
    internal const string Off = "The Council is switched off in Oracle’s settings, so one model answers whatever you choose here.";
    internal static (string Label, string Help) Words(string style) => style switch
    {
        "merge" => ("Merge", "Every seat answers, the chair combines the answers"),
        "review" => ("Review", "Seat 1 drafts, the others critique, seat 1 revises"),
        "debate" => ("Debate", "Seats answer, read each other, improve; the chair combines"),
        "route" => ("Route", "The chair picks the best seat for each question"),
        "triumvirate" => ("Triumvirate", "Builder, Reviewer and Optimizer: contract, build, review, fix, optimize"),
        "magi" => ("Magi", "Three judges vote on a proposed reply; the bar rises with the stakes"),
        _ => ("Off", "One model answers")
    };

    // A chat without a style, or with one this app doesn't know, is answered by one model.
    internal static string Read(JsonElement chat) => chat.ValueKind == JsonValueKind.Object &&
        chat.TryGetProperty("council", out var style) && style.ValueKind == JsonValueKind.String &&
        All.Contains(style.GetString()) ? style.GetString()! : "off";
}

// Who sits on each style's council, from the service's settings: names and models, for the choice.
internal sealed record CouncilSetup(bool On, string Default, IReadOnlyDictionary<string, string> Seats)
{
    // Those this app can change (CouncilSeats.cs).
    internal IReadOnlyDictionary<string, CouncilLineup> Lineups { get; init; } = new Dictionary<string, CouncilLineup>();
    internal CouncilPace Pace { get; init; } = new("normal", false, 1);
}

internal sealed record CouncilTurn(string Id, string Title, string Detail, string Status, string Text)
{
    internal bool Active => Status is "waiting" or "running";
    internal bool Attention => Status is "error" or "stopped" or "skipped";
}

// What the council did for one reply. Records compare arrays by reference: compare what is in them,
// so a reply read again unchanged keeps its place on the page and what was opened in it.
internal sealed record CouncilWork(string Id, string Style, string Label, bool Live, string Outcome, string[] Issues,
    string[] Questions, CouncilTurn[] Turns, string Foot)
{
    const int MostTurns = 80, MostText = 20_000;

    public bool Equals(CouncilWork? other) => other != null && Id == other.Id && Style == other.Style && Label == other.Label && Live == other.Live &&
        Outcome == other.Outcome && Foot == other.Foot && Issues.AsSpan().SequenceEqual(other.Issues) &&
        Questions.AsSpan().SequenceEqual(other.Questions) && Turns.AsSpan().SequenceEqual(other.Turns);
    public override int GetHashCode() => HashCode.Combine(Id, Style, Label, Live, Turns.Length);

    // null: one model wrote the reply, or the record can't be read.
    internal static CouncilWork? Parse(JsonElement message)
    {
        var record = Field(message, "council");
        var turns = Field(record, "turns");
        string style = Text(record, "style");
        if (turns.ValueKind != JsonValueKind.Array || style == "off" || !CouncilStyles.All.Contains(style)) return null;
        var steps = Field(message, "steps") is { ValueKind: JsonValueKind.Array } list
            ? list.EnumerateArray().Where(s => Text(s, "kind") == "council").ToArray() : [];
        var titles = new Dictionary<string, string>();
        foreach (var step in steps) titles[Text(step, "id")] = Plain(step, "title", 300);
        var seats = new Dictionary<int, (string Name, string Model)>();
        if (Field(record, "seats") is { ValueKind: JsonValueKind.Array } sitting)
            foreach (var seat in sitting.EnumerateArray().Take(8))
                if (Number(seat, "n") is > 0 and var n) seats[n] = (Plain(seat, "name", 60), Model(seat));
        seats[0] = ("The chair", Model(Field(record, "chair")));

        var work = new List<CouncilTurn>();
        foreach (var turn in turns.EnumerateArray().Take(MostTurns))
        {
            string id = Text(turn, "id"), kind = Text(turn, "kind"), status = Text(turn, "status");
            if (id is not { Length: > 0 and <= 64 } || kind.Length == 0) continue;
            if (status is not ("waiting" or "running" or "error" or "stopped" or "skipped")) status = "done";
            var (name, model) = seats.GetValueOrDefault(Number(turn, "seat"), ("The council", ""));
            string title = titles.GetValueOrDefault(id, "");
            if (title.Length == 0) title = (name.Length > 0 ? name : "The council") + ": " + Work(kind);
            if (status is "waiting" or "running") title = title.TrimEnd('…', '.') + "…";
            string text = Text(turn, "text");
            if (text.Length > MostText) text = text[..MostText] + "…";
            work.Add(new(id, title, string.Join("   ·   ", new[]
            {
                model, Number(turn, "tokens") is > 0 and var tokens ? tokens == 1 ? "1 token" : $"{tokens:N0} tokens" : "",
                Time(Number(turn, "ms")), status is "error" or "skipped" or "stopped" ? Plain(turn, "error", 400) : "",
                Flag(turn, "cut") ? "ran out of room" : "", status == "running" && Flag(turn, "thinking") ? "thinking" : ""
            }.Where(part => part.Length > 0)), status, Privacy.Mask(Readable(text, kind))));
        }

        bool live = Flag(message, "pending") && Text(record, "phase") == "seats";
        var tri = Field(record, "tri");
        string outcome = style == "magi" ? Verdict(Field(record, "magi")) : "";
        string label;
        if (live)
            label = (work.Find(t => t.Status == "running") ?? work.Find(t => t.Status == "waiting"))?.Title
                ?? CouncilStyles.Words(style).Label + " council at work…";
        else label = Phrase(steps, work.Count(t => t.Status == "done") == 0 ? 0 : turns.EnumerateArray()
            .Where(t => Text(t, "status") == "done" && Number(t, "seat") > 0).Select(t => Number(t, "seat")).Distinct().Count(), style);

        var final = Model(Field(record, "final"));
        int ms = Number(record, "ms");
        string foot = string.Join(", ", new[]
        {
            !live && final.Length > 0 ? "final answer by " + final : "", ms >= 1000 ? "the council took " + Time(ms) : "",
            Flag(record, "sideBySide") ? "seats ran side by side" : ""
        }.Where(part => part.Length > 0));
        if (foot.Length > 0) foot = char.ToUpperInvariant(foot[0]) + foot[1..] + ".";
        return new(Text(message, "id"), style, label, live, outcome, Lines(tri, "open"), Lines(tri, "questions"), [.. work], foot);
    }

    // The service's own summary: the count of votes, the Triumvirate's outcome, the chosen seat.
    static string Phrase(JsonElement[] steps, int seats, string style)
    {
        foreach (string stage in new[] { "tally", "summary", "route" })
        {
            var found = steps.LastOrDefault(s => Text(s, "stage") == stage && Text(s, "status") == "done");
            string title = Plain(found, "title", 300);
            if (title.Length > 0) return stage == "tally" ? "Magi: " + char.ToLowerInvariant(title[0]) + title[1..] : title;
        }
        return seats > 0 ? "Council of " + seats : CouncilStyles.Words(style).Label + " council";
    }

    static string Verdict(JsonElement magi)
    {
        string result = Text(magi, "result");
        if (result == "none") return "No clear vote. The judges’ votes couldn’t be read, so the reply was written without them.";
        if (result is not ("approved" or "denied")) return "";
        int of = Number(magi, "of") is > 0 and var n ? n : 3, yes = Number(magi, "approvals");
        string stakes = Text(magi, "stakes") switch { "critical" => "Critical", "consequential" => "Consequential", _ => "Routine" };
        int required = Number(magi, "required") is > 0 and var r ? r : stakes == "Critical" ? of : of / 2 + 1;
        return (result == "approved" ? $"Approved{(Number(magi, "round") > 1 ? " on the amended reply" : "")}, {yes} of {of}. "
            : $"Denied, {yes} of {of} approved. ") + $"{stakes} stakes: " + (required >= of ? $"all {of} must approve." : $"{required} of {of} must approve.");
    }

    static string Work(string kind) => kind switch
    {
        "draft" => "Answer", "critique" => "Critique", "revision" => "Improved answer", "route" => "Choice of seat",
        "contract" => "Contract", "build" => "Build", "review" => "Review", "fix" => "Fixes", "spot-check" => "Spot check",
        "optimize" => "Debug and optimize", "delta-review" => "Review of the changes", "proposal" => "Proposed reply",
        "vote" => "Vote", "amend" => "Amended reply", _ => "Work"
    };

    // The headings of a turn that has a form, as words: "**Out of scope**", not "OUT OF SCOPE:".
    static string Readable(string text, string kind)
    {
        string heads = kind switch
        {
            "contract" => "GOAL|CHECKS|OUT OF SCOPE|QUESTIONS|SIDE-EFFECT TIER",
            "build" => "ANSWER|ASSUMPTIONS|CONTRACT CONCERNS",
            "review" or "spot-check" or "delta-review" => "FINDINGS|COVERAGE|VERDICT",
            "fix" => "RESOLUTIONS|REVISED ANSWER", "optimize" => "DEBUG LOG|IMPROVEMENTS|REVISED ANSWER",
            "vote" => "REASONS|CONDITIONS|STAKES|VOTE", _ => ""
        };
        if (heads.Length == 0) return text;
        static string Sentence(string word) => word.Length == 0 ? "" : char.ToUpperInvariant(word[0]) + word[1..].ToLowerInvariant();
        text = Regex.Replace(text, $@"^[ \t]*(?:#{{1,6}}[ \t]+)?[*_]{{0,2}}({heads})[*_]{{0,2}}[ \t]*:[*_]{{0,2}}[ \t]*([^\r\n]*)", found =>
        {
            string head = Sentence(found.Groups[1].Value), rest = found.Groups[2].Value.Trim();
            if (rest.Length == 0) return $"\n**{head}**\n";
            return $"\n**{head}:** {(Regex.IsMatch(rest, "^[A-Z]{2,}$") ? Sentence(rest) : rest)}\n";
        }, RegexOptions.Multiline | RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, TimeSpan.FromSeconds(1));
        if (heads.StartsWith("FINDINGS", StringComparison.Ordinal))
            text = Regex.Replace(text, @"\[(BLOCKER|MAJOR|MINOR)\][ \t]*", found => $"**{Sentence(found.Groups[1].Value)}:** ");
        return Regex.Replace(text, @"\n{3,}", "\n\n").TrimStart('\n');
    }

    static string Time(int ms) => ms <= 0 ? "" : ms < 1000 ? "under 1 s" : ms < 60_000 ? $"{ms / 1000} s" : $"{ms / 60_000} min {ms / 1000 % 60} s";
    static string Model(JsonElement item) => Plain(item, "modelName", 200) is { Length: > 0 } name ? name : Plain(item, "modelId", 200);
    static string[] Lines(JsonElement item, string key) => Field(item, key) is { ValueKind: JsonValueKind.Array } list
        ? list.EnumerateArray().Where(x => x.ValueKind == JsonValueKind.String).Select(x => Privacy.Mask(x.GetString()!.Trim()))
            .Where(x => x.Length > 0).Take(8).ToArray() : [];
    static JsonElement Field(JsonElement item, string key) =>
        item.ValueKind == JsonValueKind.Object && item.TryGetProperty(key, out var value) ? value : default;
    static string Text(JsonElement item, string key)
    {
        var value = Field(item, key);
        if (value.ValueKind != JsonValueKind.String) return "";
        try { return value.GetString()!; }
        catch (InvalidOperationException) { return ""; } // Broken Unicode in something a model wrote.
    }
    static string Plain(JsonElement item, string key, int max) => Text(item, key).Trim() is var value && Privacy.Label(value, max) ? value : "";
    static int Number(JsonElement item, string key) =>
        Field(item, key) is { ValueKind: JsonValueKind.Number } value && value.TryGetInt32(out int n) && n >= 0 ? n : 0;
    static bool Flag(JsonElement item, string key) => Field(item, key).ValueKind == JsonValueKind.True;
}

internal sealed partial class OracleChats
{
    // Who answers in this chat, on every device.
    internal async Task<string> SetCouncil(string id, string style, CancellationToken token)
    {
        if (!CouncilStyles.All.Contains(style)) throw new Notice("Unknown council.");
        await ConfirmService(token);
        string now = await Request(HttpMethod.Patch, "api/chats/" + Id(id), new { council = style },
            root => Text(root, "id") == id ? CouncilStyles.Read(root) : throw new Notice(Changed), token, MaxChatBytes);
        return now == style ? now : throw new Notice("Oracle kept the previous council.");
    }

    internal Task<CouncilSetup> CouncilSettings(CancellationToken token) =>
        Request(HttpMethod.Get, "api/settings", null, ReadCouncilSetup, token);

    internal static CouncilSetup ReadCouncilSetup(JsonElement root)
    {
        var seats = new Dictionary<string, string>();
        var known = new Dictionary<string, CouncilLineup>();
        if (root.TryGetProperty("councilLineups", out var lineups) && lineups.ValueKind == JsonValueKind.Object)
            foreach (var lineup in lineups.EnumerateObject())
                if (CouncilStyles.All.Contains(lineup.Name) && lineup.Value.ValueKind == JsonValueKind.Object &&
                    lineup.Value.TryGetProperty("seats", out var list) && list.ValueKind == JsonValueKind.Array)
                {
                    seats[lineup.Name] = string.Join(", ", list.EnumerateArray().Take(8).Where(seat => seat.ValueKind == JsonValueKind.Object).Select(seat => Label(seat, "name", 60)).Where(n => n.Length > 0));
                    if (CouncilSeats.Read(lineup.Name, lineup.Value) is { } readable) known[lineup.Name] = readable;
                }
        string fresh = Text(root, "councilDefault"), length = Text(root, "councilLength");
        int together = root.TryGetProperty("councilModelsAtOnce", out var number) && number.ValueKind == JsonValueKind.Number &&
            number.TryGetInt32(out int n) ? Math.Clamp(n, 1, 3) : 1;
        return new(!root.TryGetProperty("council", out var on) || on.ValueKind != JsonValueKind.False,
            CouncilStyles.All.Contains(fresh) ? fresh : "off", seats)
        {
            Lineups = known, Pace = new(CouncilSeats.Lengths.Any(l => l.Value == length) ? length : "normal", Flag(root, "councilSideBySide"), together)
        };
    }
}
