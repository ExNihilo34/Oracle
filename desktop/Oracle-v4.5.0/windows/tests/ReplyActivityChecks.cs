using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    static void ReplyActivityChecks()
    {
        static ReplyActivity? Parse(string json)
        {
            using var doc = JsonDocument.Parse(json);
            return ReplyActivity.Parse(doc.RootElement);
        }
        static ReplyActivity? Read(object row) => Parse(JsonSerializer.Serialize(row));

        foreach (var json in new[] { "null", "42", "{}", """{"steps":{},"stats":"private"}""",
            """{"steps":[null,"x",{},{"status":2},{"status":"unrecognized"}]}""",
            """{"stats":{"steps":3,"durationMs":22,"tokensPerSecond":2.0}}""",
            """{"stats":{"completionTokens":-2,"tokensPerSecond":1}}""",
            """{"stats":{"completionTokens":"50","tokensPerSecond":"2"}}""" })
            Verify(Parse(json) == null, "ignore missing or malformed activity");

        Verify(Parse("""{"stats":{"completionTokens":32,"tokensPerSecond":8.75}}""")
            is { Steps.Length: 0, Tokens: 32, Rate: 8.75, Omitted: 0 }, "generation rate at sample threshold");
        Verify(Parse("""{"stats":{"completionTokens":31,"tokensPerSecond":17}}""")
            is { Tokens: 31, Rate: 0 }, "short replies keep their count alone");
        foreach (var value in new[] { "0", "-1", "false", "1e999", "1000000", "\"34.5\"", "null" })
            Verify(Parse("{\"stats\":{\"completionTokens\":88,\"durationMs\":500,\"tokensPerSecond\":" + value + "}}")
                is { Tokens: 88, Rate: 0 }, "never invent speed from wall time");

        foreach (var (status, expected) in new[] { ("done", "Finished"), ("running", "Incomplete"),
            ("waiting", "Incomplete"), ("error", "Failed"), ("refused", "Skipped"), ("skipped", "Skipped"),
            ("stopped", "Stopped"), ("aborted", "Stopped") })
        {
            var result = Read(new { steps = new[] { new { status, kind = "page", ms = 740 } } })!;
            Verify(result.Steps.Single() == new ActivityStep("Web page", expected, status != "done", 740),
                "terminal step outcome for " + status);
        }
        foreach (var (kind, suffix) in new[] { ("code", "the program wasn't run."), ("folder", "nothing was changed."),
            ("mail", "nothing was changed or sent.") })
        {
            var result = Read(new { steps = new[]
            {
                new { kind, status = "refused", error = "No answer within 10 minutes, so " + suffix },
                new { kind, status = "refused", error = "You said no, so " + suffix },
                new { kind, status = "refused", error = "You said no, so " + suffix + " extra" }
            } })!;
            Verify(result.Steps is [{ Outcome: "Approval timed out" }, { Outcome: "Declined" }, { Outcome: "Skipped" }] &&
                result.Steps.All(s => s.Attention), "only exact approval reasons for " + kind);
        }

        var automatic = Read(new { steps = new object[]
        {
            new { kind = "folder", status = "done", auto = true }, new { kind = "code", status = "done", auto = "true" },
            new { kind = "code", status = "done" }
        } })!;
        Verify(automatic.Steps.Select(step => step.Auto).SequenceEqual([true, false, false]), "only a real mark counts as Auto");

        var varied = Read(new { steps = new object[]
        {
            new { kind = "code", status = "error", error = "The program ran longer than 5 minutes and was stopped." },
            new { kind = "code", status = "error", error = "The program ran longer than 5 minutes and was stopped.\nextra" },
            new { kind = "code", status = "done", problem = "private", ms = -4 },
            new { kind = "folder", status = "done", undone = true, ms = 1.4 },
            new { kind = "search", status = "done", limited = true, ms = "9" },
            new { kind = "screen", status = "done", acted = true, ms = 242 },
            new { kind = "screen", status = "done", acted = false },
            new { kind = "screen", status = "refused", error = "Not allowed on the PC." }
        } })!;
        Verify(varied.Steps is [{ Outcome: "Timed out" }, { Outcome: "Failed" },
            { Outcome: "Reported an error", Milliseconds: 0 }, { Outcome: "Undone", Milliseconds: 0 },
            { Outcome: "Limited results", Milliseconds: 0 }, { Outcome: "Action taken", Attention: false, Milliseconds: 242 },
            { Outcome: "Finished" }, { Outcome: "Skipped" }], "code, files, search and screen outcomes");

        var bounded = Read(new
        {
            steps = Enumerable.Range(1, 45).SelectMany(i => new object[]
            {
                new { kind = "council", status = "done", ms = i }, new { status = "bad" }
            }), stats = new { completionTokens = 300, tokensPerSecond = 9.25, steps = 300 }
        })!;
        Verify(bounded is { Omitted: 5, Tokens: 300, Rate: 9.25 } &&
            bounded.Steps.Select(s => s.Milliseconds).SequenceEqual(Enumerable.Range(6, 40)),
            "last forty recognized steps in original order, excluding malformed steps and model-call counts");

        var safe = Parse("""
            {"stepsSummary":"private","reasoning":"private","steps":[{"title":"private","detail":"private",
             "kind":"private","status":"refused","tool":"private","ask":"private","output":"private",
             "result":"private","shot":"private","code":"private","diff":"private","error":"private"}]}
            """)!;
        Verify(safe.Steps is [{ Label: "Tool", Outcome: "Skipped", Attention: true }] &&
            !JsonSerializer.Serialize(safe).Contains("private"), "never retain tool text or raw metadata");
    }
}
