using System.Net.Http;
using System.Text.Json;

namespace OracleWindows;

internal sealed record CouncilSeat(string Id, string Name, string Role, string Model, string Instructions);

// One of a style's own settings: a number in a range, or a switch (0 and 1).
internal sealed record CouncilOption(string Key, string Label, string Help, int Least, int Most, int Usual)
{
    internal bool Switch => Most == 1 && Least == 0;
}

// Who sits on one style's council. It holds for every chat with that style, on every device.
internal sealed record CouncilLineup(string Style, CouncilSeat[] Seats, string Chair, IReadOnlyDictionary<string, int> Options)
{
    public bool Equals(CouncilLineup? other) => other != null && Style == other.Style && Chair == other.Chair &&
        Seats.AsSpan().SequenceEqual(other.Seats) && Options.Count == other.Options.Count &&
        Options.All(o => other.Options.TryGetValue(o.Key, out int value) && value == o.Value);
    public override int GetHashCode() => HashCode.Combine(Style, Chair, Seats.Length);
}

// How the seats of every council work.
internal sealed record CouncilPace(string Length, bool SideBySide, int AtOnce);

internal sealed record CouncilModel(string Id, string Name, bool Usable);
internal sealed record CouncilChoice(string Value, string Label)
{
    public override string ToString() => Label;
}

// The same rules and words as on Oracle's page (oracle/web/assets/ui/council.js). The service
// checks what is saved again (oracle/council.py) and says in words what it can't keep.
internal static class CouncilSeats
{
    internal const int Most = 8, MaxName = 40, MaxWords = 600;
    internal const string ChatModel = "The chat’s model", NeedsWords = "Tell this seat how to work: a custom role needs its own instructions.",
        ChangedElsewhere = "The council was changed on another device meanwhile. Close this window and open it again to see it.",
        Intro = "This applies to every chat with this council, on all your devices.",
        OneModel = "Your computer keeps one model in memory at a time, so seats with different models take turns. Seats that share a model are quickest.";
    internal static readonly string[] Roles = ["analyst", "creative", "skeptic", "expert", "teacher", "custom"];
    internal static readonly CouncilChoice[] Lengths = [new("short", "Short, quickest"), new("normal", "Normal"), new("long", "Long, for big questions")];

    internal const string Newer = "This council has settings that this version of the app doesn’t know. Update Oracle for Windows to change them here.";
    internal static string Elsewhere(string home) => $"The chats shown here live on {home}, which answers with its own seats. Choose them in Oracle on {home}.";

    internal static bool Fixed(string style) => style is "triumvirate" or "magi";
    internal static bool HasChair(string style) => style is "merge" or "debate" or "route" or "magi";

    internal static (string Label, string Help) Role(string role) => role switch
    {
        "creative" => ("Creative", "Looks for other angles and better ideas"),
        "skeptic" => ("Skeptic", "Looks for what could be wrong, missing or risky"),
        "expert" => ("Expert", "A seasoned practitioner: practical and precise"),
        "teacher" => ("Teacher", "Plain words, a clear order, a short example"),
        "custom" => ("Custom", "Works the way you describe"),
        "builder" => ("Builder", "Writes the answer to meet the contract, fixes what the review finds, and delivers it"),
        "reviewer" => ("Reviewer", "Writes the contract, then judges the work against it (findings only, never rewrites)"),
        "optimizer" => ("Optimizer", "Fresh eyes after the review: finds remaining errors and makes it clearer"),
        "scientist" => ("Scientist", "Judges by evidence and logic"),
        "protector" => ("Protector", "Judges by safety and care for the people affected"),
        "intuitive" => ("Intuitive", "Judges by practical sense and what the person truly wants"),
        _ => ("Analyst", "Careful and step by step; checks facts, numbers and logic")
    };

    internal static string ChairWork(string style) => style switch
    {
        "merge" => "The chair combines the seats’ answers into the reply.",
        "debate" => "The chair combines the improved answers into the reply.",
        "route" => "The chair picks the seat that answers each question.",
        "magi" => "The chair proposes the reply the judges vote on, and writes the final answer.",
        _ => ""
    };

    internal static string Note(string style) => style switch
    {
        "review" => "Seat 1 writes the answer and the final reply; every other seat critiques it. A single seat critiques its own draft.",
        "route" => "Only the seat the chair picks answers, so a route costs about as much as one model.",
        "triumvirate" => "The Reviewer writes the contract first; the Builder answers, fixes what the review finds and delivers the final reply.",
        "magi" => "Routine and consequential replies need 2 of 3 votes; a critical one needs all 3, and one “no” stops it.",
        _ => ""
    };

    internal static CouncilOption[] Options(string style) => style switch
    {
        "debate" => [new("rounds", "Rounds", "How many times the seats read each other’s answers and improve their own.", 1, 3, 1)],
        "triumvirate" =>
        [
            new("fixRounds", "Fix rounds", "How many times the Builder may fix what the review finds before the open issues go to you.", 1, 3, 2),
            new("deltaRounds", "Change reviews", "How many times the Reviewer checks the Optimizer’s changes before they are set aside.", 1, 3, 2)
        ],
        "magi" => [new("amend", "Amend once when denied", "A reply the judges deny is amended once and voted on again.", 0, 1, 1)],
        _ => []
    };

    // "Analyst", or "Analyst 2" when that name is taken.
    internal static string FreeName(string wanted, IEnumerable<string> taken)
    {
        var names = taken.Select(name => name.Trim().ToLowerInvariant()).ToHashSet();
        string name = wanted;
        for (int n = 2; names.Contains(name.ToLowerInvariant()); n++) name = $"{wanted} {n}";
        return name;
    }

    // One more seat: the first role nobody has yet, on the chat's own model.
    internal static CouncilSeat Another(IReadOnlyCollection<CouncilSeat> seats)
    {
        string role = Roles.FirstOrDefault(r => r != "custom" && seats.All(s => s.Role != r)) ?? "analyst";
        return new("seat-" + Guid.NewGuid().ToString("N")[..8], FreeName(Role(role).Label, seats.Select(s => s.Name)), role, "", "");
    }

    // A seat still called after its old role is renamed after its new one.
    internal static string Renamed(string name, string from, string to, IEnumerable<string> others)
    {
        string plain = name.Trim().TrimEnd('0', '1', '2', '3', '4', '5', '6', '7', '8', '9').TrimEnd();
        return plain.Equals(Role(from).Label, StringComparison.OrdinalIgnoreCase) ? FreeName(Role(to).Label, others) : name;
    }

    internal static CouncilChoice[] Models(IReadOnlyList<CouncilModel> models, string now)
    {
        var list = new List<CouncilChoice> { new("", ChatModel) };
        list.AddRange(models.Where(m => m.Usable || m.Id == now).Select(m => new CouncilChoice(m.Id, m.Usable ? m.Name : m.Name + " (can’t be used)")));
        if (now.Length > 0 && models.All(m => m.Id != now)) list.Add(new(now, now + " (not on this computer)"));
        return [.. list];
    }

    // What a seat or the chair does while the model it names can't be used, or "".
    internal static string ModelProblem(IReadOnlyList<CouncilModel> models, string id, string style, bool chair = false)
    {
        if (id.Length == 0 || models.Any(m => m.Id == id && m.Usable)) return "";
        return (models.Any(m => m.Id == id) ? "llama.cpp can’t use this model. " : "This model isn’t on this computer any more. ") +
            (chair ? "The chat’s model chairs until you choose another one." : Fixed(style)
                ? "The chat’s model takes this seat until you choose another one." : "The seat sits out until you choose another one.");
    }

    internal static string SameModel(CouncilLineup lineup)
    {
        if (lineup.Style != "triumvirate") return "";
        var shared = lineup.Seats.Where(s => lineup.Seats.Count(o => o.Model == s.Model) > 1).Select(s => s.Name).ToArray();
        if (shared.Length < 2) return "";
        return (shared.Length == lineup.Seats.Length ? "All three roles use the same model." : $"{string.Join(" and ", shared)} use the same model.") +
            " The Triumvirate works best with a different model in each role, so that each one catches what the others miss.";
    }

    // Why this can't be saved yet, or "".
    internal static string Problem(CouncilLineup lineup) =>
        lineup.Seats.FirstOrDefault(s => s.Role == "custom" && s.Instructions.Trim().Length == 0) is { } seat ? $"“{seat.Name}”: {NeedsWords}" : "";

    // null: nothing this app could show and store again without losing a part of it.
    internal static CouncilLineup? Read(string style, JsonElement lineup)
    {
        if (lineup.ValueKind != JsonValueKind.Object || !lineup.TryGetProperty("seats", out var list) || list.ValueKind != JsonValueKind.Array ||
            list.GetArrayLength() is < 1 or > Most) return null;
        // A newer Oracle may keep more here. What this app doesn't know would be lost with the next save.
        if (lineup.EnumerateObject().Any(p => p.Name != "seats" && !(p.Name == "chair" && HasChair(style)) && Options(style).All(o => o.Key != p.Name))) return null;
        var seats = new List<CouncilSeat>();
        foreach (var row in list.EnumerateArray())
        {
            if (row.ValueKind != JsonValueKind.Object || row.EnumerateObject().Any(p => p.Name is not ("id" or "name" or "role" or "model" or "instructions")) || Text(row, "id") is not { Length: > 0 and <= 40 } id || Text(row, "name") is not { Length: <= MaxName } name ||
                Text(row, "role") is not { } role || Text(row, "model") is not { Length: <= 400 } model ||
                Text(row, "instructions") is not { Length: <= MaxWords } words) return null;
            if (Fixed(style) ? Role(role).Label.ToLowerInvariant() != role || Roles.Contains(role) : !Roles.Contains(role)) return null;
            seats.Add(new(id, name, role, model, words));
        }
        if (seats.Select(s => s.Id).Distinct().Count() != seats.Count || Fixed(style) && seats.Count != 3) return null;
        var options = new Dictionary<string, int>();
        foreach (var option in Options(style))
            options[option.Key] = !lineup.TryGetProperty(option.Key, out var value) ? option.Usual
                : option.Switch ? value.ValueKind == JsonValueKind.False ? 0 : 1
                : value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out int n) ? Math.Clamp(n, option.Least, option.Most) : option.Usual;
        return new(style, [.. seats], HasChair(style) ? Text(lineup, "chair") ?? "" : "", options);
    }
    static string? Text(JsonElement row, string key) =>
        !row.TryGetProperty(key, out var value) ? "" : value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    internal static Dictionary<string, object> Body(CouncilLineup lineup)
    {
        var body = new Dictionary<string, object>
        {
            ["seats"] = lineup.Seats.Select(s => new { id = s.Id, name = s.Name.Trim(), role = s.Role, model = s.Model, instructions = ProjectFiles.Lines(s.Instructions).Trim() }).ToArray()
        };
        if (HasChair(lineup.Style)) body["chair"] = lineup.Chair;
        foreach (var option in Options(lineup.Style))
            if (lineup.Options.TryGetValue(option.Key, out int value)) body[option.Key] = option.Switch ? value == 1 : value;
        return body;
    }
}

internal sealed partial class OracleChats
{
    // Sends only what was changed, and never over a council that another device changed meanwhile.
    internal async Task<CouncilSetup> SaveCouncilSeats(CouncilSetup before, CouncilLineup lineup, CouncilPace pace, CancellationToken token)
    {
        if (CouncilSeats.Problem(lineup) is { Length: > 0 } problem) throw new Notice(problem);
        if (lineup.Seats.Any(s => Privacy.Secret(s.Name) || Privacy.Secret(s.Instructions))) throw new Notice("Remove private credentials from the seats first.");
        var old = before.Lineups.GetValueOrDefault(lineup.Style) ?? throw new Notice(CouncilSeats.ChangedElsewhere);
        var change = new Dictionary<string, object>();
        if (lineup != old) change["councilLineups"] = new Dictionary<string, object> { [lineup.Style] = CouncilSeats.Body(lineup) };
        if (pace.Length != before.Pace.Length) change["councilLength"] = pace.Length;
        if (pace.SideBySide != before.Pace.SideBySide) change["councilSideBySide"] = pace.SideBySide;
        if (pace.AtOnce != before.Pace.AtOnce) change["councilModelsAtOnce"] = pace.AtOnce;
        if (change.Count == 0) return before;
        await ConfirmService(token);
        var now = await CouncilSettings(token);
        if (now.Lineups.GetValueOrDefault(lineup.Style) != old || now.Pace != before.Pace) throw new Notice(CouncilSeats.ChangedElsewhere);
        var saved = await Request(HttpMethod.Put, "api/settings", change, ReadCouncilSetup, token, explained: true, late: "Oracle took too long. Open this window again to see what was saved.");
        if (saved.Pace != pace || saved.Lineups.GetValueOrDefault(lineup.Style) is not { } kept || kept.Chair != lineup.Chair ||
            !kept.Seats.Select(s => (s.Role, s.Model)).SequenceEqual(lineup.Seats.Select(s => (s.Role, s.Model))))
            throw new Notice("Oracle kept a different council. Open this window again to see it.");
        return saved;
    }
}
