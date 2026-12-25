using OracleWindows;

static partial class Tests
{
    // The same vectors as tests/web/thinkingline.test.mjs and ios/OracleTests/ThinkingLineTests.swift.
    static void ThinkingLineTests()
    {
        int seed = ThinkingLine.Seed("m0000001");
        Verify(seed == 446 && ThinkingLine.Seed(null) == 0 && ThinkingLine.Words.Length == 12, "shared start of the words");
        Verify(new[] { 0, 3999, 4000, 8000, 12000, 16000 }.Select(ms => ThinkingLine.WordAt(seed, ms)).SequenceEqual(
            ["Thinking", "Thinking", "Looking closer", "Pondering", "Weighing it up", "Decoding"]), "shared order of the words");
        Verify(Enumerable.Range(1, 11).Select(n => ThinkingLine.WordAt(seed, n * 4000)).Distinct().Count() == 11, "every word gets a turn");
        Verify(ThinkingLine.Shown(seed, 0) == "Thinking…" && ThinkingLine.Shown(seed, 4000) == "L" &&
            ThinkingLine.Shown(seed, 4035) == "Lo" && ThinkingLine.Shown(seed, 5000) == "Looking closer…", "a word is written letter by letter");
        Verify(ThinkingLine.Shown(seed, 4035, still: true) == "Thinking…", "one word without movement");
        Verify(ThinkingLine.Time(2999) == "" && ThinkingLine.Time(double.NaN) == "" && ThinkingLine.Time(12_900) == "12 s" &&
            ThinkingLine.Time(65_000) == "1 m 5 s" && ThinkingLine.Time(3_720_000) == "1 h 2 m", "time so far");
        var now = new DateTimeOffset(2026, 12, 25, 6, 0, 0, TimeSpan.Zero);
        Verify(ThinkingLine.Start("2026-12-25T05:59:30Z", now) == now.AddSeconds(-30) && ThinkingLine.Start("2026-12-25T06:00:01Z", now) == now &&
            ThinkingLine.Start("2026-12-24T05:00:00Z", now) == now && ThinkingLine.Start("soon", now) == now, "a wrong clock is not used");
    }

    static void LetterFlowTests()
    {
        const double frame = 1000d / 60;
        LetterFlow Run(LetterFlow flow, int frames) { for (int i = 0; i < frames; i++) flow.Advance(frame); return flow; }

        // A slow model: one word every 200 ms must come as letters, never as a whole word.
        var slow = new LetterFlow();
        string text = "";
        int largest = 0;
        for (int word = 0; word < 12; word++)
        {
            slow.Aim(text += "letters ");
            for (int i = 0; i < 12; i++) { int from = slow.Shown; slow.Advance(frame); largest = Math.Max(largest, slow.Shown - from); }
        }
        Verify(largest <= 2 && slow.Backlog <= 10, "single letters from a slow model");

        // A fast model: 800 letters a second, followed about a fifth of a second behind.
        var fast = new LetterFlow();
        text = "";
        for (int i = 0; i < 180; i++) { fast.Aim(text += "abcdefghijklm"); fast.Advance(frame); }
        Verify(fast.Backlog is > 0 and < 220, "a fast model stays a moment behind");
        fast.End();
        Run(fast, 16);
        Verify(fast.Backlog == 0 && fast.Visible == text, "the rest is on screen within a quarter of a second");

        var whole = new LetterFlow();
        whole.Aim(new string('x', 2001));
        whole.Advance(frame);
        Verify(whole.Backlog == 0, "a reply that arrived in one piece is shown at once");
        var late = new LetterFlow();
        late.Aim(new string('x', 300));
        late.Advance(500);
        Verify(late.Backlog == 0, "a covered window doesn't replay");

        const string emoji = "a👩‍👩‍👧e\u0301🇫🇷z";
        var clusters = new LetterFlow();
        clusters.Aim(emoji);
        var seen = new HashSet<string>();
        for (int i = 0; i < 60; i++) { clusters.Advance(frame); seen.Add(clusters.Visible); }
        Verify(seen.SetEquals(["", "a", "a👩‍👩‍👧", "a👩‍👩‍👧e\u0301", "a👩‍👩‍👧e\u0301🇫🇷", emoji]) || seen.IsSubsetOf(
            new[] { "", "a", "a👩‍👩‍👧", "a👩‍👩‍👧e\u0301", "a👩‍👩‍👧e\u0301🇫🇷", emoji }), "never half an emoji or accent");

        var corrected = Run(new LetterFlow(), 0);
        corrected.Aim("The key is abc");
        Run(corrected, 60);
        corrected.Aim("The key is hidden");
        Verify(corrected.Visible == "The key is ", "corrected text goes back only as far as it changed");

        const string reply = "Intro line\n\nSecond **bold** part\n```python\nprint(1)\n\nprint(2)\n```\nAfter";
        int settled = LetterFlow.Settled("Intro line\n\nSecond", 0);
        Verify(settled == 12, "a finished paragraph takes its format");
        int code = reply.IndexOf("```", StringComparison.Ordinal);
        Verify(LetterFlow.Settled(reply[..(code + 12)], 12) == code, "text before a code block is finished");
        Verify(LetterFlow.Settled(reply[..(code + 25)], code) == code, "an open code block is not finished");
        Verify(LetterFlow.Settled(reply, code) == reply.IndexOf("After", StringComparison.Ordinal), "a closed code block is");
        Verify(LetterFlow.Tail(reply[code..(code + 17)], out bool isCode) == "print(1" && isCode, "code without its fence");
        Verify(LetterFlow.Tail("## A **big** `x` and *it", out isCode) == "A big x and it" && !isCode, "no marks on screen");
        Verify(LetterFlow.Tail("- one\n- tw", out _) == "•  one\n•  tw" && LetterFlow.Tail("2 * 3 = 6", out _) == "2 * 3 = 6", "lists and sums");
        Verify(LetterFlow.Tail("See [the site](https://exa", out _) == "See the site" && LetterFlow.Tail("See [the si", out _) == "See the si" &&
            LetterFlow.Tail("Item [1] of", out _) == "Item [1] of", "links show their words");
        const string table = "Sizes:\n| A | B |\n|---|---|\n| 1 | 2 |\n| 3 |";
        Verify(LetterFlow.Tail(table, out _) == "Sizes:" && LetterFlow.TableEnd(table, out int start) == table.LastIndexOf("| 3", StringComparison.Ordinal) &&
            start == 7, "a table appears row by row");
    }
}
