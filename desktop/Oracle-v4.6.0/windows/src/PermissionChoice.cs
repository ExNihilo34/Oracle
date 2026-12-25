using System.Text.Json;

namespace OracleWindows;

// Permissions: who answers when a reply asks before it does something. "Ask": the person, every
// time. "Auto": Oracle goes ahead and asks only about the actions with the highest risk. "Bypass":
// Oracle goes ahead with everything, except trading and money and what is on the person's own list.
// The rules and the decision live in the Oracle service (oracle/autopilot.py, oracle/risks.py), so
// every device follows the same ones. The web page and the iPhone app have the same words.
internal static class PermissionChoice
{
    internal const string Ask = "ask", Auto = "auto", Bypass = "bypass";
    internal const string Title = "Permissions", List = "Always ask about", Allowed = "Went ahead without asking";
    internal const string ListHelp = "Programs, folders or words, with commas between. Holds in every mode. For example: Broker bot, D:\\Ledger";
    internal const string Update = "Update the Oracle service to 3.7 or later to choose Auto.";
    internal const int ListLimit = 1000;

    internal static string Name(string mode) => mode switch { Auto => "Auto", Bypass => "Bypass", _ => "Ask" };
    internal static string Help(string mode) => mode switch
    {
        Auto => "Asks only about the riskiest actions.",
        Bypass => "Never asks, except about money and your list.",
        _ => "Oracle asks before every change, program and command."
    };
    // What choosing it means, shown before it is switched on.
    internal static string Note(string mode) => mode switch
    {
        Auto => "Oracle goes ahead by itself. It asks only before it deletes for good, sends something out, touches passwords, " +
            "changes the computer, stops a program, or does anything that looks like trading or money. It goes by rules and can misjudge an action. " +
            "Changes in shared folders can be undone for 7 days. This applies to all your devices.",
        Bypass => "Oracle does everything without asking. It can delete files for good, send emails and change the computer, " +
            "and a web page or an email can mislead it into that. It still asks about trading and money, programs it can't look into, and your " +
            "“Always ask about” list. This applies to all your devices until you turn it off.",
        _ => ""
    };
    internal static string Confirm(string mode) => mode switch { Auto => "Turn on Auto", Bypass => "Bypass permissions", _ => "Save" };
    internal static string InFolders(string mode) => mode is Auto or Bypass
        ? "Oracle changes files without asking. You can undo a change for 7 days." : "Oracle asks before it changes a file.";
    internal static string Asking(string why) => $"Oracle is asking because {why}.";
    internal static string Count(int steps) => steps == 0 ? "" : steps == 1 ? "1 action without asking" : $"{steps:N0} actions without asking";

    // "" for a service before 3.7. An unknown mode is shown as asking. It never reads as Auto or Bypass.
    internal static string Mode(JsonElement approvals)
    {
        if (approvals.ValueKind != JsonValueKind.Object) return "";
        if (approvals.TryGetProperty("bypass", out var bypass) && bypass.ValueKind == JsonValueKind.True) return Bypass;
        return approvals.TryGetProperty("mode", out var mode) && mode.ValueKind == JsonValueKind.String && mode.ValueEquals(Auto) ? Auto : Ask;
    }

    // null for a service before 3.8: it has neither Bypass nor a list.
    internal static string? AlwaysAsk(JsonElement approvals) => approvals.ValueKind == JsonValueKind.Object &&
        approvals.TryGetProperty("bypass", out var bypass) && bypass.ValueKind is JsonValueKind.True or JsonValueKind.False &&
        approvals.TryGetProperty("alwaysAsk", out var list) && list.ValueKind == JsonValueKind.String &&
        list.GetString() is { Length: <= ListLimit } words ? words : null;
}
