using System.Globalization;

namespace OracleWindows;

// Turns text that arrives in uneven pieces into an even flow of letters. It
// keeps only the position; the caller owns the clock and the drawing. The speed
// follows the backlog, so a fast model never falls more than a moment behind
// and a slow one still shows single letters instead of whole words.
internal sealed class LetterFlow
{
    const double Slowest = 26, Pull = 3.4;
    double credit, floor;
    internal string Target { get; private set; } = "";
    internal int Shown { get; private set; }
    internal int Backlog => Target.Length - Shown;
    internal string Visible => Target[..Shown];

    // A masked or corrected reply can change text that is already on screen.
    // Go back only as far as the two versions agree.
    internal void Aim(string text)
    {
        if (!text.StartsWith(Target, StringComparison.Ordinal))
        {
            int same = Target.AsSpan(0, Shown).CommonPrefixLength(text);
            Shown = Boundary(text, same);
        }
        Target = text;
        if (Backlog == 0) credit = 0;
    }

    // Called once when the whole reply is known, to bound the remaining time.
    internal void FinishWithin(TimeSpan time) => floor = Backlog / Math.Max(.05, time.TotalSeconds);

    internal bool Advance(TimeSpan elapsed)
    {
        if (Backlog == 0) return false;
        // After a stall, catch up smoothly rather than all at once.
        double seconds = Math.Clamp(elapsed.TotalSeconds, 0, .1);
        credit += seconds * Math.Max(floor, Math.Max(Slowest, Backlog * Pull));
        int before = Shown;
        while (credit >= 1 && Shown < Target.Length)
        {
            // Never draw half of an emoji or an accent without its letter.
            int step = StringInfo.GetNextTextElementLength(Target.AsSpan(Shown));
            Shown += step;
            credit -= step;
        }
        return Shown != before;
    }

    internal bool Skip()
    {
        if (Backlog == 0) return false;
        Shown = Target.Length;
        credit = 0;
        return true;
    }

    static int Boundary(string text, int index)
    {
        if (index <= 0 || index >= text.Length) return Math.Clamp(index, 0, text.Length);
        int from = Math.Max(0, index - 64);
        if (from > 0 && char.IsLowSurrogate(text[from])) from--;
        int position = from;
        while (position < index)
        {
            int next = position + StringInfo.GetNextTextElementLength(text.AsSpan(position));
            if (next > index) break;
            position = next;
        }
        return position;
    }

    // Finished paragraphs and closed code blocks can take their final format
    // while the rest is still being written. Returns the end of that part, never
    // inside a code block. A line that only starts a block stays in the tail.
    internal static int Settled(string text, int from)
    {
        int end = from;
        bool code = false;
        for (int i = from; i < text.Length; i++)
        {
            if (text[i] == '`' && i + 2 < text.Length && text[i + 1] == '`' && text[i + 2] == '`')
            {
                code = !code;
                i += 2;
                if (!code) end = i + 1;
            }
            else if (!code && text[i] == '\n' && i + 1 < text.Length && text[i + 1] == '\n') end = i + 2;
        }
        return end;
    }

    // The unfinished paragraph stays plain text. Leave out the marks that its
    // finished version will not show, so nothing flickers when it changes.
    internal static string Tail(string text, out bool code)
    {
        int fence = text.IndexOf("```", StringComparison.Ordinal);
        code = fence >= 0;
        if (code)
        {
            int line = text.IndexOf('\n', fence);
            string intro = Plain(text[..fence]).TrimEnd('\n');
            string body = line < 0 ? "" : text[(line + 1)..].TrimEnd('`');
            return intro.Length == 0 ? body : intro + "\n\n" + body;
        }
        return Plain(text);
    }

    static string Plain(string text)
    {
        var result = new System.Text.StringBuilder(text.Length);
        bool start = true;
        for (int i = 0; i < text.Length; i++)
        {
            char c = text[i];
            if (start)
            {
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
                    if (text[i + 1] == ' ') { result.Append('•'); start = false; continue; }
                }
            }
            if (c == '`' || c == '*' && i + 1 < text.Length && text[i + 1] == '*') { if (c == '*') i++; start = false; continue; }
            if (c == '*' && i + 1 == text.Length) break; // May become a bold mark.
            result.Append(c);
            start = c == '\n' || start && c is ' ' or '\t';
        }
        return result.ToString();
    }
}
