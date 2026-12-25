using System.Text;
using System.Text.Json;

namespace OracleWindows;

// One of the two parts voice needs: "voice" (what you say becomes text) and "speech" (Oracle's own voice).
internal sealed record VoicePart(bool Enabled, string State, double Progress, int Megabytes, string Message);

// What the service says about voice. Both parts run on this PC. null: a service without that part.
internal sealed record VoiceStatus(VoicePart? Voice, VoicePart? Speech)
{
    internal static readonly VoiceStatus None = new(null, null);

    internal static VoiceStatus Read(JsonElement status)
    {
        if (status.ValueKind != JsonValueKind.Object || !status.TryGetProperty("features", out var features) ||
            features.ValueKind != JsonValueKind.Array) return None;
        bool Has(string name) => features.EnumerateArray().Any(f => f.ValueKind == JsonValueKind.String && f.ValueEquals(name));
        VoicePart? Part(string name)
        {
            if (!status.TryGetProperty(name, out var part) || part.ValueKind != JsonValueKind.Object) return null;
            string Word(string key) => part.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String &&
                v.GetString() is { } s && Privacy.Label(s, 400) ? s : "";
            double Number(string key) => part.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.Number &&
                v.TryGetDouble(out double n) && double.IsFinite(n) ? n : 0;
            return new(!part.TryGetProperty("enabled", out var on) || on.ValueKind != JsonValueKind.False, Word("state"),
                Math.Clamp(Number("progress"), 0, 1), (int)Math.Clamp(Number("downloadMB"), 0, 1_000_000), Word("message"));
        }
        return new(Has("voice") ? Part("voice") : null, Has("talk") ? Part("speech") : null);
    }

    // "ready", "setup" (ask, then download), "wait" (it is downloading), "off" or "unavailable".
    static string Action(VoicePart? part) => part switch
    {
        null => "unavailable",
        { Enabled: false } => "off",
        { State: "ready" } => "ready",
        { State: "installing" } => "wait",
        { State: "missing" or "failed" } => "setup",
        _ => "unavailable"
    };
    internal string Dictate => Action(Voice);
    internal string ReadAloud => Action(Speech);
    internal string Talk
    {
        get
        {
            string[] both = [Dictate, ReadAloud];
            return new[] { "unavailable", "off", "wait", "setup" }.FirstOrDefault(both.Contains) ?? "ready";
        }
    }
    internal static bool Shown(string action) => action is not ("off" or "unavailable");
    internal string[] Missing => [.. (Dictate == "setup" ? new[] { "voice" } : []), .. (ReadAloud == "setup" ? new[] { "speech" } : [])];
    internal double Progress
    {
        get
        {
            var running = new[] { Voice, Speech }.OfType<VoicePart>().Where(p => p.State == "installing").ToArray();
            return running.Length == 0 ? 0 : running.Average(p => p.Progress);
        }
    }
    // "voice typing (about 1.2 GB) and Oracle’s voice (about 334 MB)"
    internal string Parts(IEnumerable<string> names) => string.Join(" and ", names.Select(name =>
    {
        int size = (name == "voice" ? Voice : Speech)?.Megabytes ?? 0;
        return (name == "voice" ? "voice typing" : "Oracle’s voice") + (size > 0 ? $" (about {VoiceRules.Size(size)})" : "");
    }));
}

// Voice without a microphone, a speaker or a window. The same rules and words as the web app
// (ui/talkstate.js, ui/voicestate.js), the iPhone app (TalkRules.swift) and the Android app.
internal static class VoiceRules
{
    internal const int Rate = 16000;
    internal const int LongestSentence = 360;

    internal static string Size(int megabytes) => megabytes >= 1000
        ? (megabytes / 1024.0).ToString("0.0", System.Globalization.CultureInfo.InvariantCulture) + " GB"
        : $"{Math.Max(1, megabytes)} MB";

    internal static string Clock(double seconds)
    {
        int s = (int)Math.Max(0, seconds);
        return $"{s / 60}:{s % 60:00}";
    }

    // Loudness 0 to 1 of 16-bit samples. Speech sits around 0.3 to 0.8.
    internal static double Level(ReadOnlySpan<byte> pcm)
    {
        int count = pcm.Length / 2;
        if (count == 0) return 0;
        double sum = 0;
        for (int i = 0; i < count; i++)
        {
            double x = (short)(pcm[2 * i] | pcm[2 * i + 1] << 8) / 32768.0;
            sum += x * x;
        }
        return Math.Clamp((20 * Math.Log10(Math.Sqrt(sum / count) + 1e-9) + 60) / 50, 0, 1);
    }

    // Fixed text and the guess for what is being said now, with one space between.
    internal static string Spoken(string? text, string? partial)
    {
        string a = (text ?? "").Trim(), b = (partial ?? "").Trim();
        return a.Length > 0 && b.Length > 0 ? a + " " + b : a + b;
    }

    // The message box while someone speaks: the words go where the cursor was.
    internal static (string Text, int Caret) Compose(string before, string after, string spoken)
    {
        if (spoken.Length > 0)
        {
            if (before.Length > 0 && !char.IsWhiteSpace(before[^1])) spoken = " " + spoken;
            if (after.Length > 0 && !char.IsWhiteSpace(after[0]) && !".,!?;:)".Contains(after[0])) spoken += " ";
        }
        return (before + spoken + after, before.Length + spoken.Length);
    }

    // The end of a long caption: "…the last words".
    internal static string Tail(string text, int most = 140)
    {
        if (text.Length <= most) return text;
        string end = text[^(most - 1)..];
        int space = end.IndexOf(' ');
        return "…" + (space >= 0 ? end[(space + 1)..] : end);
    }

    // Text without its code: a closed block becomes a paragraph break, an open one ends the text.
    internal static (string Text, bool Open) WithoutCode(string text)
    {
        var lines = new List<string>();
        bool inside = false;
        foreach (string line in text.Split('\n'))
        {
            string trimmed = line.TrimStart(' ');
            if (line.Length - trimmed.Length <= 3 && (trimmed.StartsWith("```", StringComparison.Ordinal) || trimmed.StartsWith("~~~", StringComparison.Ordinal)))
            {
                inside = !inside;
                lines.Add("");
            }
            else if (!inside) lines.Add(line);
        }
        return (string.Join('\n', lines), inside);
    }

    static readonly HashSet<string> Abbreviations =
        ["mr", "mrs", "ms", "dr", "st", "vs", "etc", "e.g", "i.e", "no", "fig", "approx", "jr", "sr", "prof", "mt"];

    // The sentences of a reply, in order. Until it is done, only those that are surely complete, so
    // that the list only ever grows while the reply is being written.
    internal static List<string> Sentences(string text, bool done)
    {
        var (source, open) = WithoutCode(text);
        var found = new List<string>();
        int start = 0;
        void Push(int end)
        {
            string piece = string.Join(' ', source[start..end].Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
            if (piece.EnumerateRunes().Any(Rune.IsLetterOrDigit)) found.Add(piece);
            start = end;
        }
        int i = 0;
        while (i < source.Length)
        {
            char c = source[i];
            if (c == '\n') { Push(++i); continue; }
            if (c is '.' or '!' or '?' or '…')
            {
                int j = i + 1;
                while (j < source.Length && source[j] is '.' or '!' or '?') j++;
                while (j < source.Length && "\"”’')]*_".Contains(source[j])) j++;
                if (j >= source.Length) break;
                if (char.IsWhiteSpace(source[j]))
                {
                    string sofar = source[start..i].Trim();
                    string word = (sofar.Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries).LastOrDefault() ?? "")
                        .ToLowerInvariant().TrimStart('(', '"', '\'', '“', '‘');
                    bool abbreviation = c == '.' && (Abbreviations.Contains(word) || word.Length == 1 && char.IsAsciiLetter(word[0]) ||
                        sofar.Length > 0 && sofar.All(char.IsAsciiDigit));
                    if (!abbreviation) { Push(j); i = j; continue; }
                }
                i = j;
                continue;
            }
            if (i - start >= LongestSentence)
            {
                string piece = source[start..i];
                int cut = Math.Max(piece.LastIndexOf(", ", StringComparison.Ordinal), piece.LastIndexOf("; ", StringComparison.Ordinal));
                int at = cut > LongestSentence / 3 ? cut + 1 : piece.LastIndexOf(' ');
                Push(start + (at > 0 ? at : piece.Length));
                continue;
            }
            i++;
        }
        if (done && !open) Push(source.Length);
        return found;
    }
}

// Hears when a person starts and stops talking, from the loudness alone. It learns how loud the room
// is. Strict while Oracle speaks, so that its own voice in the microphone isn't taken for the person.
internal sealed class TurnDetector(double silence = 1200, double shortest = 250, double longest = 90000)
{
    internal enum Event { None, Start, End }
    double loud, quiet, talked, noise = .15;
    double? last;
    internal bool Strict { get; set; }
    internal bool Talking { get; private set; }
    internal double Threshold => Strict ? Math.Max(.55, noise + .3) : Math.Max(.32, noise + .14);

    internal void Reset()
    {
        noise = .15; loud = quiet = talked = 0; Talking = false; last = null;
    }

    internal Event Feed(double level, double now)
    {
        double step = last is { } before ? Math.Clamp(now - before, 0, 500) : 50;
        last = now;
        bool heard = level >= Threshold;
        if (!Talking)
        {
            if (!heard) noise = noise * .97 + Math.Min(level, .5) * .03;
            loud = heard ? loud + step : Math.Max(0, loud - step * 2);
            if (loud < (Strict ? Math.Max(shortest, 350) : shortest)) return Event.None;
            Talking = true; quiet = 0; talked = loud;
            return Event.Start;
        }
        talked += step;
        quiet = heard ? 0 : quiet + step;
        if (quiet < silence && talked < longest) return Event.None;
        Talking = false; loud = 0;
        return Event.End;
    }
}
