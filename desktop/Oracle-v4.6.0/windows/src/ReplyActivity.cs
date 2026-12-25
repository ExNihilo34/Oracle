using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

internal sealed record ActivityStep(string Label, string Outcome, bool Attention, int Milliseconds)
{
    // Oracle's Auto mode allowed this one. Nobody was asked.
    public bool Auto { get; init; }
    // The service still has the earlier version of this file or folder (kept for 7 days).
    public string Change { get; init; } = "";
}

// Never retain the service's step text. Even a title or result may include private input.
internal sealed record ReplyActivity(ActivityStep[] Steps, int Omitted, int Tokens, double Rate)
{
    const int MaximumSteps = 40, MinimumRateTokens = 32;

    // The council's turns are left out when the reply shows its council in a row of its own.
    internal static ReplyActivity? Parse(JsonElement row, bool council = true)
    {
        var stats = Field(row, "stats");
        int tokens = PositiveInt(stats, "completionTokens");
        double rate = 0;
        // This is the service's generation rate. Wall time may also include tool and approval waits.
        var speed = Field(stats, "tokensPerSecond");
        if (tokens >= MinimumRateTokens && speed.ValueKind == JsonValueKind.Number &&
            speed.TryGetDouble(out double value) && value is > 0 and < 1_000_000)
            rate = value;

        var steps = Field(row, "steps");
        if (steps.ValueKind != JsonValueKind.Array || steps.GetArrayLength() == 0)
            return tokens == 0 ? null : new([], 0, tokens, rate);

        // Count only recognized statuses. Keep a bounded window even for oversized imported lists.
        var recent = new Queue<(JsonElement Step, string Status)>(MaximumSteps);
        int omitted = 0;
        foreach (var step in steps.EnumerateArray())
        {
            string status = Text(step, "status");
            if (status is not ("done" or "error" or "refused" or "skipped" or "stopped" or
                "aborted" or "waiting" or "running")) continue;
            if (!council && Text(step, "kind") == "council") continue;
            if (recent.Count == MaximumSteps) { recent.Dequeue(); omitted++; }
            recent.Enqueue((step, status));
        }
        if (recent.Count == 0 && tokens == 0) return null;
        return new(recent.Select(x => Describe(x.Step, x.Status)).ToArray(), omitted, tokens, rate);
    }

    static JsonElement Field(JsonElement parent, string key) =>
        parent.ValueKind == JsonValueKind.Object && parent.TryGetProperty(key, out var item) ? item : default;

    static int PositiveInt(JsonElement parent, string key)
    {
        var item = Field(parent, key);
        return item.ValueKind == JsonValueKind.Number && item.TryGetInt32(out int n) && n > 0 ? n : 0;
    }

    static string Text(JsonElement parent, string key)
    {
        var item = Field(parent, key);
        if (item.ValueKind != JsonValueKind.String) return "";
        try { return item.GetString()!; }
        catch (InvalidOperationException) { return ""; } // Invalid Unicode in optional metadata.
    }

    static ActivityStep Describe(JsonElement step, string status)
    {
        string kind = Text(step, "kind");
        string label = kind switch
        {
            "code" => Text(step, "tool") switch
            {
                "run_command" => "Command", "running_programs" => "Running programs", _ => "Program"
            }, "search" => "Web search", "page" => "Web page",
            "files" => "Project files", "folder" => "Folder", "screen" => "Screen control",
            "thread" or "thread-info" => "Project thread", "memory" => "Memory", "checklist" => "Checklist",
            "council" => "Council", "chats" => "Chat history", "reminder" => "Reminder",
            "weather" => "Weather", "places" => "Places", "route" => "Route", "clock" => "Time",
            "money" => "Financial lookup", "scores" => "Sports scores", "news" => "News",
            "mail" => "Mail", "calendar" => "Calendar", "drive" => "Drive",
            _ => "Tool"
        };
        // A finished message cannot have an actionable approval or a live tool.
        string outcome = status switch
        {
            "running" or "waiting" => "Incomplete",
            "stopped" or "aborted" => "Stopped",
            "refused" => Refusal(Text(step, "error")),
            "skipped" => "Skipped",
            "error" when kind == "code" && Regex.IsMatch(Text(step, "error"),
                @"\A(?:The program|It) ran longer than [1-9][0-9]{0,3} minutes and was stopped\.\z",
                RegexOptions.CultureInvariant) => "Timed out",
            "error" => "Failed",
            "done" when kind == "code" && Field(step, "problem") is { ValueKind: JsonValueKind.String } problem &&
                !problem.ValueEquals("") => "Reported an error",
            "done" when kind == "folder" && Field(step, "undone").ValueKind == JsonValueKind.True => "Undone",
            "done" when kind == "search" && Field(step, "limited").ValueKind == JsonValueKind.True => "Limited results",
            "done" when kind == "screen" && Field(step, "acted").ValueKind == JsonValueKind.True => "Action taken",
            _ => "Finished"
        };
        return new(label, outcome, outcome is not ("Finished" or "Action taken"), PositiveInt(step, "ms"))
        {
            Auto = Field(step, "auto").ValueKind == JsonValueKind.True,
            Change = status == "done" && kind == "folder" && outcome != "Undone" && Text(step, "change") is var change &&
                OracleChats.ChangeId(change) ? change : ""
        };
    }

    // The service also uses refused for policy blocks and missed prompts. Never guess who declined.
    static string Refusal(string reason) => reason switch
    {
        "No answer within 10 minutes, so the program wasn't run." or
        "No answer within 10 minutes, so nothing was changed." or
        "No answer within 10 minutes, so nothing was changed or sent." => "Approval timed out",
        "You said no, so the program wasn't run." or
        "You said no, so it wasn't run." or
        "You said no, so it keeps running." or
        "You said no, so nothing was changed." or
        "You said no, so nothing was changed or sent." => "Declined",
        _ => "Skipped"
    };
}
