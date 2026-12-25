using System.Globalization;

namespace OracleWindows;

// The words and times that show Oracle is working. The web and Mac app (ui/thinkingline.js) and the
// iPhone app (ThinkingLine.swift) have the same words, order and timing, so a reply that is open on
// two devices says the same on both. Change all three together. The words are only a sign of life:
// they never say what the model thinks.
internal static class ThinkingLine
{
    internal static readonly string[] Words = ["Thinking", "Pondering", "Reasoning", "Considering", "Working it out",
        "Connecting the dots", "Weighing it up", "Looking closer", "Piecing it together", "Following the thread", "Sifting", "Decoding"];
    internal const int WordMs = 4000, LetterMs = 35, TimeAfterMs = 3000;
    static readonly TimeSpan Longest = TimeSpan.FromHours(24);

    internal static int Seed(string? id)
    {
        int sum = 0;
        foreach (var rune in (id ?? "").EnumerateRunes()) sum = (sum + rune.Value) % 9973;
        return sum;
    }
    internal static string WordAt(int seed, double ms)
    {
        long n = (long)Math.Floor(Math.Max(0, ms) / WordMs);
        return n == 0 ? Words[0] : Words[1 + (int)((seed + (n - 1) * 5) % (Words.Length - 1))];
    }
    // A new word is written letter by letter. Without movement, one word stays.
    internal static string Shown(int seed, double ms, bool still = false)
    {
        if (still) return Words[0] + "…";
        string whole = WordAt(seed, ms) + "…";
        return ms < WordMs ? whole : whole[..Math.Min(whole.Length, (int)(ms % WordMs / LetterMs) + 1)];
    }
    internal static string Time(double ms)
    {
        if (!(ms >= TimeAfterMs)) return "";
        long s = (long)(ms / 1000);
        return s < 60 ? $"{s} s" : s < 3600 ? $"{s / 60} m {s % 60} s" : $"{s / 3600} h {s % 3600 / 60} m";
    }
    // Count from when the reply was made, on whichever machine writes it. A clock that is off is
    // not used: then count from now.
    internal static DateTimeOffset Start(string? createdAt, DateTimeOffset now) =>
        DateTimeOffset.TryParse(createdAt, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out var at) &&
        at <= now && now - at < Longest ? at : now;
}
