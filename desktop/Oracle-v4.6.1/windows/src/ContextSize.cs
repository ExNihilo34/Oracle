namespace OracleWindows;

internal sealed record ContextRow(int Value, string Label, string Help)
{
    public override string ToString() => $"{Label}   ·   {Help}";
}

/// <summary>How much of a chat the model sees at once. The rules and words of ui/context.js and the phone apps.
/// The size belongs to the model: POST /api/models/context {id, contextSize}, 0 Auto, -1 Max.</summary>
internal static class ContextSize
{
    internal const int Auto = 0, Max = -1;
    internal const string Note = "How much of the chat the model can see at once, for this model in every chat. Bigger uses more memory. Changing it reloads the model.";
    static readonly int[] Sizes = [8192, 16384, 32768, 65536, 131072, 262144];

    internal static string Short(int tokens) => tokens switch
    {
        <= 0 => "",
        >= 1048576 when tokens % 1048576 == 0 => $"{tokens / 1048576}M",
        >= 1024 => $"{(int)Math.Round(tokens / 1024.0, MidpointRounding.AwayFromZero)}K",
        _ => tokens.ToString(System.Globalization.CultureInfo.InvariantCulture)
    };

    internal static string Label(int value, int most = 0) => value == Max ? most > 0 ? $"Max ({Short(most)})" : "Max" : value > 0 ? Short(value) : "Auto";

    static string Help(int tokens) => tokens switch
    {
        <= 8192 => "Least memory, short chats",
        <= 16384 => "Everyday chats",
        <= 32768 => "Long chats, web search, files",
        <= 65536 => "Long documents, more memory",
        _ => "Very long, lots of memory"
    };

    // The present choice is always there, also an unusual number set elsewhere.
    internal static ContextRow[] Rows(int setting, int most)
    {
        var sizes = Sizes.Where(n => most <= 0 || n < most);
        if (setting > 0 && (most <= 0 || setting < most)) sizes = sizes.Append(setting).Distinct().Order();
        return [new(Auto, "Auto", "Fits this computer"), .. sizes.Select(n => new ContextRow(n, Short(n), Help(n))),
            new(Max, Label(Max, most), "The most this model takes")];
    }

    internal static int Checked(int setting, int most) => setting > 0 && most > 0 && setting >= most ? Max : setting == Max || setting > 0 ? setting : Auto;

    internal static string Changed(int value, ServiceModel model, string notice) =>
        notice.Length > 0 ? notice
        : model.Loaded ? $"Reloading {model.Name} with a context size of {Label(value, model.Maximum)}…"
        : $"Context size {Label(value, model.Maximum)}. It applies when {model.Name} loads.";
}
