using System.Globalization;

namespace OracleWindows;

internal enum SpeedMode { Standard, Eco, Fast, Turbo, Adaptive }

// Only the app-owned llama-server gets these arguments. Model, context,
// vision, sampling and network settings are independent of the speed choice.
internal static class SpeedProfiles
{
    internal static void RequireConcrete(SpeedMode mode)
    {
        if (mode is not (SpeedMode.Standard or SpeedMode.Eco or SpeedMode.Fast or SpeedMode.Turbo))
            throw new Notice("Choose a specific speed profile before starting the local model.");
    }

    internal static string[] Arguments(SpeedMode mode, int logicalProcessors)
    {
        RequireConcrete(mode);
        if (mode == SpeedMode.Standard) return [];
        if (mode == SpeedMode.Eco)
        {
            string Threads(int divisor) => Math.Clamp(logicalProcessors / divisor, 1, 4)
                .ToString(CultureInfo.InvariantCulture);
            return ["--poll", "0", "--threads", Threads(4), "--threads-batch", Threads(3),
                "--ubatch-size", "128", "--cache-ram", "128"];
        }

        // Reuse token sequences from this conversation. The same model still
        // verifies each proposal. A shorter lookup proposes more often, which
        // can cost time when the continuation is unlikely to repeat.
        bool turbo = mode == SpeedMode.Turbo;
        string limit = turbo ? "12" : "6";
        return ["--cache-prompt", "--spec-type", "ngram-simple",
            "--spec-ngram-simple-size-n", turbo ? "4" : "8",
            "--spec-ngram-simple-size-m", limit, "--spec-draft-n-max", limit];
    }
}
