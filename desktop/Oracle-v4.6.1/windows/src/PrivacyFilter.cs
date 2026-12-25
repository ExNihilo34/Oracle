using System.Text;
using System.Text.RegularExpressions;

namespace OracleWindows;

internal static partial class Privacy
{
    const string Replacement = "[redacted]";
    const string Boundary = @"(?<![A-Za-z0-9_-])";
    const string FieldName = @"(?i:\b(?:password|passwd|passphrase|passcode|(?:(?:access|refresh|session|auth|id)[_ -]?)?token|api[_ -]?key|authorization|(?:client[_ -]?)?secret|private[_ -]?key))";
    const string FieldMarker = FieldName + @"[""']?\s*[:=]\s*";
    const string Bearer = @"(?i:\bbearer)\s+";
    const string Pem = @"-----BEGIN [A-Z ]*PRIVATE KEY";
    const string PemEnd = @"-----END [A-Z ]*PRIVATE KEY-----";

    // Prefixes are case-sensitive and start outside an identifier. In particular,
    // the last two letters of "task" never start a key. Mask an entire PEM block.
    [GeneratedRegex(Boundary + @"(?<value>sk-(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}(?![A-Za-z0-9]))|" +
        Bearer + @"(?<value>[A-Za-z0-9._~+/=-]{8,})|(?<value>" + Pem + @"[\s\S]*?(?:" + PemEnd + @"|\z))",
        RegexOptions.CultureInvariant)]
    private static partial Regex Key();

    // Preserve the label and delimiters. Reject unfinished field markers in
    // metadata and on input as before, without blocking code after the marker.
    [GeneratedRegex(FieldMarker + @"\z", RegexOptions.CultureInvariant)]
    private static partial Regex EmptyMarker();

    [GeneratedRegex(FieldMarker + @"(?:""(?<value>[^""\r\n]{8,})(?:""|\z)|'(?<value>[^'\r\n]{8,})(?:'|\z)|" +
        @"(?<value>[\p{L}\d_+=!@%.*~/:?&-]{8,})(?![\p{L}\d_+=!@%.*~/:?&-]|\s*[(\[]))", RegexOptions.CultureInvariant)]
    private static partial Regex Labelled();

    static bool Literal(Match match)
    {
        var value = match.Groups["value"].ValueSpan;
        bool letter = false, digit = false;
        foreach (var c in value)
        {
            letter |= char.IsLetter(c);
            digit |= char.IsDigit(c);
            if (letter && digit) return true;
        }
        return false;
    }

    public static bool Secret(string text)
    {
        if (Key().IsMatch(text) || EmptyMarker().IsMatch(text)) return true;
        foreach (Match m in Labelled().Matches(text))
            if (Literal(m)) return true;
        return false;
    }

    static string ReplaceValue(Match m)
    {
        var part = m.Groups["value"];
        int start = part.Index - m.Index;
        return string.Concat(m.ValueSpan[..start], Replacement, m.ValueSpan[(start + part.Length)..]);
    }

    // Only use redaction for model output. Outgoing messages, approval previews
    // and persisted records are still checked against the untouched input.
    static string MaskValues(string text)
    {
        var masked = Key().Replace(text, ReplaceValue);
        return Labelled().Replace(masked, m => Literal(m) ? ReplaceValue(m) : m.Value);
    }
    public static string Mask(string text) => EmptyMarker().Replace(MaskValues(text), Replacement);

    // The places of the values that Mask replaces, in order. A review covers exactly these.
    internal static List<(int Start, int Length)> Values(string text)
    {
        var found = Key().Matches(text).Select(m => (m.Groups["value"].Index, m.Groups["value"].Length)).ToList();
        var rest = text.ToCharArray();
        foreach (var (start, length) in found) rest.AsSpan(start, length).Fill('\u2588');
        foreach (Match m in Labelled().Matches(new string(rest)))
            if (Literal(m)) found.Add((m.Groups["value"].Index, m.Groups["value"].Length));
        found.Sort();
        return found;
    }

    // One unbroken word, as keys are, or the lines of a complete private key. Anything else
    // that was found beside a word like "password" could just as well be part of a program.
    [GeneratedRegex(@"\A(?:[A-Za-z0-9._~+/=@!%*?&:$^#-]{1,4096}|" + Pem + @"-----(?:[\sA-Za-z0-9+/=]|\\[nr])*" + PemEnd + @")\z", RegexOptions.CultureInvariant)]
    private static partial Regex Plain();
    internal static bool PlainValue(ReadOnlySpan<char> value) => Plain().IsMatch(value);

    // In a pending answer any of these suffixes could grow into a credential.
    // Wait for a delimiter or the authoritative end before releasing the suffix.
    [GeneratedRegex(Boundary + @"(?:s|sk|sk-[A-Za-z0-9_-]*|g|gh|gh[pousr]|gh[pousr]_[A-Za-z0-9]*|" +
        @"gi|git|gith|githu|github|github_|github_p|github_pa|github_pat|github_pat_[A-Za-z0-9_]*|A|AK|AKI|AKIA[0-9A-Z]*)\z|" +
        "(?:" + FieldMarker + ")?" + Bearer + @"[A-Za-z0-9._~+/=-]*\z|" +
        FieldMarker + @"(?:""[^""\r\n]*|'[^'\r\n]*|[\p{L}\d_+=!@%.*~/:?&-]*)\z|" +
        @"(?:(?<!-)(?<!PRIVATE KEY)-{1,5}|-----[A-Z]{1,5}|-----BEGIN [A-Z ]*)\z|" +
        Pem + @"(?:(?!" + PemEnd + @")[\s\S])*\z", RegexOptions.CultureInvariant)]
    private static partial Regex PendingValue();

    public static string MaskPreview(string text)
    {
        var tail = PendingValue().Match(text);
        return MaskValues(tail.Success ? text[..tail.Index] : text);
    }

    // This path emits deltas, so context already sent cannot be scanned again.
    // Keep labels including separators and a short trailing word in the buffer.
    [GeneratedRegex(@"(?:\b[\p{L}\d_-]{1,24}|" + FieldName + @"[""']?\s*|(?i:\b(?:api|client|private|access|refresh|session|auth|id)[_ -][a-z]{0,6}))\z", RegexOptions.CultureInvariant)]
    private static partial Regex PendingWord();

    internal sealed class ReplyFilter
    {
        readonly StringBuilder buffer = new();
        int next = 48;
        bool inWord;

        internal string Append(string piece)
        {
            buffer.Append(piece);
            if (buffer.Length < next) return "";
            string text = buffer.ToString();
            int cut = text.Length;
            var tail = PendingValue().Match(text);
            if (tail.Success) cut = tail.Index;
            if (cut > 0 && char.IsHighSurrogate(text[cut - 1])) cut--;
            if (cut == 0)
            {
                // Avoid quadratic rescanning of long unresolved quoted values.
                next = Math.Max(48, text.Length * 2);
                return "";
            }
            string chunk = Filter(text[..cut], false);
            buffer.Remove(0, cut);
            var word = PendingWord().Match(chunk);
            if (word.Success)
            {
                buffer.Insert(0, word.Value);
                chunk = chunk[..word.Index];
            }
            if (chunk.Length > 0) inWord = char.IsAsciiLetterOrDigit(chunk[^1]) || chunk[^1] is '_' or '-';
            next = buffer.Length > 512 ? buffer.Length * 2 : buffer.Length + 1;
            return chunk;
        }

        string Filter(string text, bool preview)
        {
            if (inWord) text = "x" + text;
            var filtered = preview ? MaskPreview(text) : MaskValues(text);
            return inWord ? filtered[1..] : filtered;
        }

        internal string Finish()
        {
            var tail = buffer.ToString();
            buffer.Clear();
            if (EmptyMarker().IsMatch(tail))
                throw new Notice("The reply ended at a private field. Ask for an example without credentials.");
            return Filter(tail, false);
        }

        internal string Interrupt()
        {
            var tail = buffer.ToString();
            buffer.Clear();
            return Filter(tail, true);
        }
    }
}
