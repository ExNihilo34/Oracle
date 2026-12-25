using System.Globalization;
using System.Text;

namespace OracleWindows;

// Turns text that arrives in uneven pieces into an even flow of letters. It keeps only the position;
// the caller owns the clock and the drawing. The pace is the one of the web, Mac and iPhone apps
// (ui/typewriter.js, Typewriter.swift): with a backlog b, the model's own smoothed speed a and
// T = 200 ms, letters appear at max(30 a second, a, b / T). A fast model is followed a fifth of a
// second behind, a slow one still shows single letters instead of whole words, and once the reply
// has ended the rest is on screen within 250 ms.
internal sealed class LetterFlow
{
    internal const double Slowest = 30, CatchUpMs = 200, RateWindowMs = 600, FinishMs = 250, StallMs = 400, MaxFrameMs = 100;
    internal const int Snap = 2000;
    double carry, rate, finish = double.PositiveInfinity;
    int arrived;
    internal string Target { get; private set; } = "";
    internal int Shown { get; private set; }
    internal int Backlog => Target.Length - Shown;
    internal string Visible => Target[..Shown];

    // A masked or corrected reply can change text that is already on screen.
    // Go back only as far as the two versions agree.
    internal void Aim(string text)
    {
        if (text.StartsWith(Target, StringComparison.Ordinal)) arrived += text.Length - Target.Length;
        else Shown = Boundary(text, Target.AsSpan(0, Shown).CommonPrefixLength(text));
        Target = text;
    }

    // The whole reply is known: bound the remaining time.
    internal void End() { if (double.IsPositiveInfinity(finish)) finish = FinishMs; }

    internal bool Advance(double ms)
    {
        if (!(ms > 0)) return false;
        rate = rate * Math.Exp(-ms / RateWindowMs) + arrived * 1000 / RateWindowMs;
        arrived = 0;
        int backlog = Backlog;
        if (backlog == 0) { carry = 0; return false; }
        if (backlog > Snap || ms >= StallMs) return Skip();
        double dt = Math.Min(ms, MaxFrameMs);
        if (finish <= dt) return Skip();
        double pace = Math.Max(Math.Max(Slowest, rate) * dt / 1000, backlog * (1 - Math.Exp(-dt / CatchUpMs)));
        if (!double.IsPositiveInfinity(finish)) { pace = Math.Max(pace, backlog * dt / finish); finish -= dt; }
        carry += Math.Min(backlog, pace);
        int before = Shown;
        while (carry >= 1 && Shown < Target.Length)
        {
            // Never draw half of an emoji or an accent without its letter.
            int step = StringInfo.GetNextTextElementLength(Target.AsSpan(Shown));
            Shown += step;
            carry -= step;
        }
        return Shown != before;
    }

    internal bool Skip()
    {
        carry = 0;
        if (Backlog == 0) return false;
        Shown = Target.Length;
        return true;
    }

    static int Boundary(string text, int index)
    {
        if (index <= 0 || index >= text.Length) return Math.Clamp(index, 0, text.Length);
        int position = Math.Max(0, index - 64);
        if (position > 0 && char.IsLowSurrogate(text[position])) position--;
        while (position < index)
        {
            int next = position + StringInfo.GetNextTextElementLength(text.AsSpan(position));
            if (next > index) break;
            position = next;
        }
        return position;
    }

    static bool Fence(ReadOnlySpan<char> line) => line.TrimStart().StartsWith("```");

    // Finished paragraphs and closed code blocks can take their final format while the rest is still
    // being written. Returns the end of that part, never inside a code block.
    internal static int Settled(string text, int from)
    {
        int end = from;
        bool code = false;
        for (int start = from; start < text.Length;)
        {
            int newline = text.IndexOf('\n', start), next = newline < 0 ? text.Length : newline + 1;
            var line = text.AsSpan(start, (newline < 0 ? text.Length : newline) - start);
            if (Fence(line))
            {
                if (!code) end = start;
                else if (newline >= 0) end = next;
                code = !code;
            }
            else if (!code && newline >= 0 && line.IsWhiteSpace()) end = next;
            start = next;
        }
        return end;
    }

    // Complete rows of a table that is still growing: from start up to the returned end, or 0.
    internal static int TableEnd(string text, out int start)
    {
        start = 0;
        if (Fence(text)) return 0;
        int end = 0, rows = 0, first = 0;
        for (int at = 0; at < text.Length;)
        {
            int newline = text.IndexOf('\n', at);
            if (newline < 0) break;
            var line = text.AsSpan(at, newline - at).Trim();
            if (line.StartsWith("|"))
            {
                if (rows++ == 0) first = at;
                if (rows == 2 && line.IndexOfAnyExcept("|-: \t".AsSpan()) >= 0) rows = 1;
                if (rows >= 2) { start = first; end = newline + 1; }
            }
            else if (rows >= 2) break;
            else rows = 0;
            at = newline + 1;
        }
        return end;
    }

    // The unfinished paragraph stays plain text. Leave out the marks that its
    // finished version will not show, so nothing flickers when it changes.
    internal static string Tail(string text, out bool code)
    {
        code = Fence(text);
        if (!code) return Plain(text);
        int line = text.IndexOf('\n');
        return line < 0 ? "" : text[(line + 1)..].TrimEnd('`').TrimEnd('\r', '\n');
    }

    static string Plain(string text)
    {
        var result = new StringBuilder(text.Length);
        bool start = true;
        for (int i = 0; i < text.Length; i++)
        {
            char c = text[i];
            if (start)
            {
                // A table is shown by rows (TableEnd). Its raw line would only flicker here.
                if (c == '|') { int row = text.IndexOf('\n', i); if (row < 0) break; i = row; continue; }
                int marks = i;
                while (marks < text.Length && text[marks] == '#' && marks - i < 7) marks++;
                if (marks > i && marks - i <= 6)
                {
                    if (marks == text.Length) break;
                    if (text[marks] == ' ') { i = marks; start = false; continue; }
                }
                if (c is '-' or '*' or '+')
                {
                    if (i + 1 == text.Length) break;
                    if (text[i + 1] == ' ') { result.Append("•  "); i++; start = false; continue; }
                }
                if (c == '>' && (i + 1 == text.Length || text[i + 1] == ' ')) { i++; continue; }
            }
            start = c == '\n' || start && c is ' ' or '\t';
            if (c == '`') continue;
            if (c == '*')
            {
                bool before = i > 0 && !char.IsWhiteSpace(text[i - 1]), after = i + 1 < text.Length && !char.IsWhiteSpace(text[i + 1]);
                if (i + 1 == text.Length) break; // It may still become a bold mark.
                if (before || after) continue;
            }
            if (c == '[' && Link(text, i, out string words, out int next)) { result.Append(words); i = next - 1; continue; }
            if (c == '\r') continue;
            result.Append(c);
        }
        return result.ToString().TrimEnd('\r', '\n');
    }

    static bool Link(string text, int open, out string words, out int next)
    {
        words = "";
        next = text.Length;
        int close = text.IndexOfAny([']', '\n'], open + 1);
        if (close >= 0 && text[close] == '\n') return false;
        if (close < 0 || close + 1 == text.Length) { words = text[(open + 1)..(close < 0 ? text.Length : close)]; return true; }
        if (text[close + 1] != '(') return false;
        int end = text.IndexOfAny([')', '\n'], close + 2);
        if (end >= 0 && text[end] == '\n') return false;
        words = text[(open + 1)..close];
        if (end >= 0) next = end + 1;
        return true;
    }
}
