using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Serialization;

namespace OracleWindows;

internal sealed record SpeedRow(SpeedMode Mode, double TokensPerSecond, double FirstMs, double TotalMs, long PeakBytes, int Runs)
{
    [JsonIgnore]
    internal bool Valid => Mode is SpeedMode.Standard or SpeedMode.Eco or SpeedMode.Fast or SpeedMode.Turbo &&
        TokensPerSecond is > 0 and < 1_000_000 && FirstMs > 0 && FirstMs <= TotalMs &&
        TotalMs < 1_800_000 && PeakBytes > 0 && Runs is >= 3 and <= 100;

    // Medians keep one unusually slow request from picking the winner.
    internal static SpeedRow Summarize(SpeedMode mode, IReadOnlyList<SpeedSample> samples)
    {
        double Median(Func<SpeedSample, double> value)
        {
            double[] data = samples.Select(value).Order().ToArray();
            return (data[(data.Length - 1) / 2] + data[data.Length / 2]) / 2;
        }
        if (samples.Count < 3 || samples.Any(s => s.Tokens <= 0 || s.PeakBytes <= 0 || s.FirstMs <= 0 ||
            s.TotalMs < s.FirstMs || !(s.TokensPerSecond > 0) || !double.IsFinite(s.TotalMs + s.TokensPerSecond + s.FirstMs)))
            throw new Notice("No complete speed reading. Run the comparison again.");
        var row = new SpeedRow(mode, Median(x => x.TokensPerSecond), Median(x => x.FirstMs),
            Median(x => x.TotalMs), samples.Max(x => x.PeakBytes), samples.Count);
        return row.Valid ? row : throw new Notice("Incomplete benchmark. Standard is still available.");
    }
}

internal sealed record SpeedReport(SpeedRow[] Rows)
{
    [JsonIgnore]
    internal bool Valid => Rows is { Length: >= 1 and <= 4 } && Rows.All(r => r is { Valid: true }) &&
        Rows.Select(r => r.Mode).Distinct().Count() == Rows.Length && Rows.Any(r => r.Mode == SpeedMode.Standard);

    bool Improves(SpeedRow trial)
    {
        var standard = Rows.Single(r => r.Mode == SpeedMode.Standard);
        return trial.Runs == standard.Runs && trial.TokensPerSecond >= standard.TokensPerSecond * 1.05 &&
            trial.TotalMs <= standard.TotalMs * 1.05 && trial.FirstMs <= standard.FirstMs * 1.25 + 75;
    }

    [JsonIgnore] public bool TurboReady => Valid && Rows.Any(r => r.Mode == SpeedMode.Turbo && Improves(r));
    [JsonIgnore] public SpeedMode Winner => !Valid ? SpeedMode.Standard : Rows.Where(Improves)
        .OrderByDescending(r => r.TokensPerSecond).ThenBy(r => r.FirstMs).FirstOrDefault()?.Mode ?? SpeedMode.Standard;
}

internal sealed record SpeedChoice(SpeedMode Preference = SpeedMode.Standard, SpeedReport? Report = null)
{
    [JsonIgnore] public SpeedMode Effective => Preference switch
    {
        SpeedMode.Eco or SpeedMode.Fast => Preference,
        SpeedMode.Adaptive => Report?.Winner ?? SpeedMode.Standard,
        SpeedMode.Turbo when Report?.TurboReady == true => SpeedMode.Turbo,
        _ => SpeedMode.Standard
    };
    [JsonIgnore] internal bool Valid => Enum.IsDefined(Preference) && (Report == null || Report.Valid);
}

internal sealed partial class Workspace
{
    // Cache only measurements and a choice. Invalidate on model, engine, projector
    // or benchmark revision changes. Never serialize paths, prompts or generated text.
    internal static string SpeedKey(string program, string model, string? projector)
    {
        static string Stamp(string path)
        {
            var file = new FileInfo(path);
            return FormattableString.Invariant($"{file.FullName.ToUpperInvariant()}|{file.Length}|{file.LastWriteTimeUtc.Ticks}");
        }
        var material = string.Join("\n", "oracle-speed-v1", Environment.ProcessorCount.ToString(),
            Stamp(program), Stamp(model), projector == null ? "-" : Stamp(projector));
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(material)));
    }

    string SpeedFile(string key) => key is { Length: 64 } && key.All(char.IsAsciiHexDigitUpper)
        ? Path.Combine(folder, "speed-" + key + ".json") : throw new Notice("Invalid speed profile.");

    internal SpeedChoice LoadSpeed(string key)
    {
        try
        {
            string path = SpeedFile(key);
            if (!File.Exists(path) || new FileInfo(path).Length > 8192) return new();
            var record = Read<SpeedChoice>(path);
            return record is { Valid: true } ? record : new();
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException or System.Text.Json.JsonException)
        { return new(); }
    }
    internal void SaveSpeed(string key, SpeedChoice choice)
    {
        if (!choice.Valid) throw new Notice("Speed measurements are incomplete.");
        Write(SpeedFile(key), choice);
    }
}
