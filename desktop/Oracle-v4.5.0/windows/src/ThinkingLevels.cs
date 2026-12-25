using System.Text.Json;

namespace OracleWindows;

// How much the model thinks before it answers. The same levels and words as the web, Mac and
// iPhone apps (oracle/web/assets/ui/effort.js).
internal static class ThinkingLevels
{
    internal static readonly string[] All = ["auto", "off", "low", "medium", "high"];
    internal const string Footnote = "For this chat. More thinking can help with harder questions, but takes longer.";
    internal const string CannotThink = "This model can’t think before it answers.";
    internal static (string Label, string Help) Words(string level) => level switch
    {
        "off" => ("Off", "Answer straight away"),
        "low" => ("Low", "Think briefly"),
        "medium" => ("Medium", "Think a normal amount"),
        "high" => ("High", "Think hard"),
        _ => ("Auto", "The model’s own setting")
    };

    // A chat without a level, or with one this app doesn't know, uses the model's own setting.
    internal static string Read(JsonElement chat) => chat.TryGetProperty("effort", out var level) &&
        level.ValueKind == JsonValueKind.String && All.Contains(level.GetString()) ? level.GetString()! : "auto";

    // What the model offers. Not known yet (never loaded): every level, the service decides when it
    // sends. Empty: this model can't think.
    internal static string[] Offered(JsonElement model)
    {
        if (model.ValueKind != JsonValueKind.Object || !model.TryGetProperty("thinking", out var thinking)) return All;
        if (thinking.ValueKind == JsonValueKind.False) return [];
        if (thinking.ValueKind != JsonValueKind.True || !model.TryGetProperty("effort", out var levels) ||
            levels.ValueKind != JsonValueKind.Array) return All;
        var known = levels.EnumerateArray().Where(l => l.ValueKind == JsonValueKind.String).Select(l => l.GetString()!).ToHashSet();
        return All.Where(level => level == "auto" || known.Contains(level)).ToArray();
    }

    // A level the model lacks is used as the next one up.
    internal static string Shown(string level, string[] offered) => offered.Length == 0 || offered.Contains(level) ? level :
        All.SkipWhile(l => l != level).FirstOrDefault(l => l is "low" or "medium" or "high" && offered.Contains(l)) ?? "auto";
}
