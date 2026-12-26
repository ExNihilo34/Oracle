using System.Globalization;
using System.Text;

namespace OracleWindows;

// How a request that waits for a decision is written in the review window. Nothing is dropped
// without a word: a value that looks like a key or password is covered and counted, and a
// character nobody could see is written out with its code. What can't be shown at all has a
// Problem, in words the person can act on. The request itself is never changed by this.
internal sealed record ShownRequest(string Text, string Note = "", string Problem = "")
{
    internal const string Covered = "[covered]";
    const int LongestHiddenRun = 8;

    // The untouched text, only when a covered value could hold more than a key (spaces, quotes,
    // several lines). It has to be uncovered by the person before the request can be allowed.
    internal string Uncovered { get; init; } = "";
    public override string ToString() => "Shown request";

    internal static ShownRequest Of(string text, int limit, int lines = 1, string what = "text")
    {
        int count = text.Count(c => c == '\n') + 1;
        if (text.Length > limit) return new("", "", $"The {what} has {text.Length:N0} characters. This window can show {limit:N0}.");
        if (count > lines) return new("", "", $"The {what} has {count:N0} lines. This window can show {lines:N0}.");

        var values = Privacy.Values(text);
        int[] sizes = [.. values.Select(v => v.Length)];
        bool code = values.Any(v => !Privacy.PlainValue(text.AsSpan(v.Start, v.Length)));
        var output = new StringBuilder(text.Length + 32);
        int at = 0, marked = 0, longest = 0;
        foreach (var (start, length) in values)
        {
            Mark(text[at..start], output, ref marked, ref longest);
            output.Append(Covered);
            at = start + length;
        }
        Mark(text[at..], output, ref marked, ref longest);
        if (longest > LongestHiddenRun)
            return new("", "", $"The {what} has {longest:N0} invisible characters in a row. They can carry a hidden message.");

        var notes = new List<string>();
        if (sizes.Length > 0)
        {
            string size = sizes.Length == 1 ? $" ({sizes[0]:N0} characters)" : "";
            notes.Add((sizes.Length == 1 ? "One part looks" : $"{sizes.Length:N0} parts look") +
                $" like a key or password, so it says {Covered} here{size}. Oracle uses the original." +
                (code ? " It could also hold a command. Uncover it before you allow this." : ""));
        }
        if (marked > 0)
            notes.Add((marked == 1 ? "One character is" : $"{marked:N0} characters are") +
                " invisible or can change the reading order. Each is written out as ⟦U+…⟧.");
        string uncovered = "";
        if (code)
        {
            var whole = new StringBuilder(text.Length + 32);
            Mark(text, whole, ref marked, ref longest);
            if (longest > LongestHiddenRun)
                return new("", "", $"The {what} has {longest:N0} invisible characters in a row. They can carry a hidden message.");
            uncovered = whole.ToString();
        }
        return new(output.ToString(), string.Join(" ", notes)) { Uncovered = uncovered };
    }

    static void Mark(string text, StringBuilder output, ref int marked, ref int longest)
    {
        Rune before = default;
        int run = 0;
        bool Picture(Rune rune) => Rune.GetUnicodeCategory(rune) is UnicodeCategory.OtherSymbol or UnicodeCategory.MathSymbol
            or UnicodeCategory.ModifierSymbol || rune.Value is 0x203C or 0x2049 or '#' or '*' or >= '0' and <= '9';
        for (int i = 0; i < text.Length;)
        {
            bool whole = Rune.TryGetRuneAt(text, i, out var rune);
            int step = whole ? rune.Utf16SequenceLength : 1, c = whole ? rune.Value : text[i];
            // An emoji's own parts: the style mark after a symbol, and the joiner between two.
            bool style = c is 0xFE0E or 0xFE0F && Picture(before);
            bool joiner = c == 0x200D && (Picture(before) || before.Value == 0xFE0F) &&
                Rune.TryGetRuneAt(text, i + 1, out var next) && Picture(next) && next.Value > 0xFF;
            bool lineEnd = c == '\r' && i + 1 < text.Length && text[i + 1] == '\n';
            bool unseen = !whole || c != '\n' && c != '\t' && !style && !joiner && !lineEnd &&
                (Rune.GetUnicodeCategory(rune) is UnicodeCategory.Control or UnicodeCategory.Format or UnicodeCategory.LineSeparator or
                    UnicodeCategory.ParagraphSeparator or UnicodeCategory.PrivateUse || c is >= 0xFE00 and <= 0xFE0F or >= 0xE0100 and <= 0xE01EF or
                    0x115F or 0x1160 or 0x3164 or 0xFFA0 or 0x2800);
            if (unseen)
            {
                output.Append($"⟦U+{c:X4}⟧");
                marked++;
                longest = Math.Max(longest, ++run);
            }
            else
            {
                output.Append(text, i, step);
                run = 0;
            }
            if (whole) before = rune;
            i += step;
        }
    }
}
