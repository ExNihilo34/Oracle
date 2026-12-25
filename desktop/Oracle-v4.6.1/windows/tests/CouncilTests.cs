using System.Net;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // Records as a real service wrote them (three seats that share one model).
    const string MergeAtWork = """
        {"id":"a1","role":"assistant","content":"","pending":true,"council":{"style":"merge","phase":"seats",
          "chair":{"modelId":"m1","modelName":"Tiny"},
          "seats":[{"n":1,"name":"Analyst","role":"analyst","modelId":"m1","modelName":"Tiny"},{"n":2,"name":"Creative","role":"creative","modelId":"m1","modelName":"Tiny"}],
          "turns":[{"id":"c1","kind":"draft","round":1,"status":"done","text":"At **dawn**.","seat":1,"tokens":128,"ms":1361},
                   {"id":"c2","kind":"draft","round":1,"status":"running","text":"","seat":2,"thinking":true}]},
         "steps":[{"id":"c1","kind":"council","title":"Analyst answered","status":"done","stage":"draft","seat":1},
                  {"id":"c2","kind":"council","title":"Creative is answering","status":"running","stage":"draft","seat":2}]}
        """;
    const string MagiDone = """
        {"id":"a2","role":"assistant","content":"Water them early.","council":{"style":"magi","phase":"done","ms":65231,
          "chair":{"modelId":"m1","modelName":"Tiny"},"final":{"modelId":"m1","modelName":"Tiny"},
          "magi":{"result":"denied","approvals":1,"denials":2,"of":3,"stakes":"critical","required":3,"round":2},
          "seats":[{"n":1,"name":"Melchior","role":"scientist","modelName":"Tiny"},{"n":2,"name":"Balthasar","role":"protector","modelName":"Tiny"}],
          "turns":[{"id":"c1","kind":"proposal","status":"done","text":"Water at noon.","seat":0,"tokens":1,"ms":207},
                   {"id":"c2","kind":"vote","status":"done","text":"REASONS: It is hot.\nCONDITIONS: None\nSTAKES: CRITICAL\nVOTE: DENY","seat":1,"vote":"deny","ms":339},
                   {"id":"c3","kind":"vote","status":"error","text":"","seat":2,"error":"The model ran out of memory."}]},
         "steps":[{"id":"c1","kind":"council","title":"The chair proposed a reply","status":"done","stage":"proposal"},
                  {"id":"tally2","kind":"council","title":"Denied on the amended reply, 1 of 3 (critical: all must approve)","status":"done","stage":"tally"},
                  {"id":"s1","kind":"search","status":"done","ms":20}]}
        """;

    static async Task CouncilTests()
    {
        static CouncilWork? Read(string json) { using var doc = JsonDocument.Parse(json); return CouncilWork.Parse(doc.RootElement); }

        var work = Read(MergeAtWork)!;
        Verify(work is { Id: "a1", Style: "merge", Live: true, Label: "Creative is answering…", Turns.Length: 2 }, "who writes now");
        Verify(work.Turns[0] is { Title: "Analyst answered", Detail: "Tiny   ·   128 tokens   ·   1 s", Text: "At **dawn**.", Active: false } &&
            work.Turns[1] is { Active: true, Text: "", Detail: "Tiny   ·   thinking" }, "what each seat did");
        Verify(work == Read(MergeAtWork) && work.GetHashCode() == Read(MergeAtWork)!.GetHashCode() &&
            work != Read(MergeAtWork.Replace("dawn", "dusk")), "read again, unchanged, is the same council");

        var magi = Read(MagiDone)!;
        Verify(magi.Label == "Magi: denied on the amended reply, 1 of 3 (critical: all must approve)" && !magi.Live, "the service's count");
        Verify(magi.Outcome == "Denied, 1 of 3 approved. Critical stakes: all 3 must approve.", "how many had to approve: " + magi.Outcome);
        Verify(magi.Turns[1].Text == "**Reasons:** It is hot.\n\n**Conditions:** None\n\n**Stakes:** Critical\n\n**Vote:** Deny\n", "a form is readable");
        Verify(magi.Turns[1].Title == "Melchior: Vote" && magi.Turns[2] is { Attention: true, Detail: "Tiny   ·   The model ran out of memory." }, "a seat that failed says why");
        Verify(magi.Foot == "Final answer by Tiny, the council took 1 min 5 s.", "who wrote the answer: " + magi.Foot);

        var tri = Read("""
            {"id":"a3","role":"assistant","content":"x","council":{"style":"triumvirate","phase":"done","turns":[
              {"id":"c1","kind":"review","status":"done","seat":2,"text":"FINDINGS:\n1. [MAJOR] No source.\nVERDICT: 0 blockers, 1 majors, 0 minors"}],
              "tri":{"state":"done","open":["No source is named."],"questions":["Which garden?"," ",5]}}}
            """)!;
        Verify(tri.Issues is ["No source is named."] && tri.Questions is ["Which garden?"], "what is left for the person");
        Verify(tri.Turns[0].Text.Contains("1. **Major:** No source.") && tri.Label == "Council of 1", "findings as words");
        foreach (string none in new[] { "{}", "[]", """{"council":null}""", """{"council":{"style":"merge"}}""", """{"council":{"style":"off","turns":[]}}""",
            """{"council":{"style":"later","turns":[]}}""", """{"council":{"style":5,"turns":[{}]}}""" })
            Verify(Read(none) == null, "no council in " + none);
        Verify(Read("""{"council":{"style":"route","turns":[5,{"id":"c1"},{"id":"c1","kind":"route","seat":-4,"status":"?","ms":-1,"text":7}],"seats":5,"tri":[],"magi":5}}""")!
            is { Turns: [{ Title: "The chair: Choice of seat", Detail: "", Text: "" }] }, "a record with odd values");
        Verify(!Read(MagiDone.Replace("Water at noon.", "password = hunter2hunter2"))!.Turns[0].Text.Contains("hunter2"), "a credential a seat wrote is masked");

        const string chat = "abcdef01";
        var writes = new List<string>();
        string answer = "", stored = MagiDone;
        using var api = new OracleChats(new OracleService(19485), new Fake(async (request, token) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            if (request.Method != HttpMethod.Get) { writes.Add(request.Method + " " + route + " " + await request.Content!.ReadAsStringAsync(token)); return Reply(answer); }
            return Reply(route switch
            {
                "/api/ping" => """{"app":"oracle","version":"3.8.0"}""",
                "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""",
                "/api/settings" => """{"council":false,"councilDefault":"merge","councilLineups":{"merge":{"seats":[{"name":"Analyst"},{"name":"Skeptic"}]},"odd":5}}""",
                _ => $$"""{"id":"{{chat}}","council":"magi","messages":[{"id":"u1","role":"user","content":"Noon?"},{{stored}}]}"""
            });
        }));
        var opened = await api.Chat(chat, default);
        Verify(opened.Council == "magi" && opened.Turns[1].Council == magi, "the chat's style and the reply's council");
        Verify(opened.Turns[1].Activity is { Steps: [{ Label: "Web search" }] }, "the council's work isn't listed twice");
        stored = MergeAtWork;
        opened = await api.Chat(chat, default);
        Verify(opened is { Pending: true, ToolStatus: "Creative is answering…" }, "the readout names the seat");

        answer = $$"""{"id":"{{chat}}","council":"debate","messages":[]}""";
        Verify(await api.SetCouncil(chat, "debate", default) == "debate" && writes.Single() == $$"""PATCH /api/chats/{{chat}} {"council":"debate"}""", "only the style changes");
        await Reject<Notice>(() => api.SetCouncil(chat, "merge", default), "a style that wasn't kept is reported");
        answer = $$"""{"id":"{{chat}}","messages":[]}""";
        Verify(await api.SetCouncil(chat, "off", default) == "off", "off");
        await Reject<Notice>(() => api.SetCouncil(chat, "vote", default), "unknown style");
        Verify(writes.Count == 3, "nothing unknown is sent");
        var setup = await api.CouncilSettings(default);
        Verify(setup is { On: false, Default: "merge" } && setup.Seats.Single().Value == "Analyst, Skeptic", "who sits where");
        await SeatTests();
        Console.WriteLine("Council passed.");
    }

    // Who sits on a council: what is read, changed and saved, and what another device did meanwhile.
    static async Task SeatTests()
    {
        const string merge = """{"seats":[{"id":"merge-analyst","name":"Analyst","role":"analyst","model":"","instructions":""},{"id":"merge-skeptic","name":"Doubter","role":"skeptic","model":"m2","instructions":"Be brief.\nBe kind."}],"chair":"m1"}""";
        const string tri = """{"seats":[{"id":"a","name":"Builder","role":"builder","model":"m1","instructions":""},{"id":"b","name":"Reviewer","role":"reviewer","model":"m1","instructions":""},{"id":"c","name":"Optimizer","role":"optimizer","model":"m2","instructions":""}],"fixRounds":3,"deltaRounds":9}""";
        const string magi = """{"seats":[{"id":"a","name":"Melchior","role":"scientist","model":"","instructions":""},{"id":"b","name":"Balthasar","role":"protector","model":"","instructions":""},{"id":"c","name":"Casper","role":"intuitive","model":"","instructions":""}],"chair":"","amend":false}""";
        string Settings(string first, string length = "normal") =>
            """{"council":true,"councilDefault":"off","councilSideBySide":false,"councilModelsAtOnce":2,"councilLength":""" + JsonSerializer.Serialize(length) +
            ",\"councilLineups\":{\"merge\":" + first + ",\"triumvirate\":" + tri + ",\"magi\":" + magi + "}}";
        static CouncilSetup Setup(string json) { using var doc = JsonDocument.Parse(json); return OracleChats.ReadCouncilSetup(doc.RootElement); }

        var setup = Setup(Settings(merge));
        Verify(setup.Lineups.Count == 3 && setup.Pace == new CouncilPace("normal", false, 2), "what can be changed");
        var now = setup.Lineups["merge"];
        Verify(now.Seats[1] == new CouncilSeat("merge-skeptic", "Doubter", "skeptic", "m2", "Be brief.\nBe kind.") && now.Chair == "m1" && now.Options.Count == 0, "a seat as it is stored");
        Verify(setup.Lineups["triumvirate"].Options is { Count: 2 } rounds && rounds["fixRounds"] == 3 && rounds["deltaRounds"] == 3 && setup.Lineups["magi"].Options["amend"] == 0, "a style's own settings");
        Verify(now == Setup(Settings(merge)).Lineups["merge"] && now != Setup(Settings(merge.Replace("brief", "short"))).Lineups["merge"], "the same council is equal");
        foreach (string odd in new[] { "5", "{}", """{"seats":[]}""", """{"seats":[5]}""", merge.Replace("\"skeptic\"", "\"later\""), merge.Replace("\"m2\"", "5"),
            merge.Replace("merge-skeptic", "merge-analyst"), merge.Replace("Doubter", new string('x', 41)), merge.Replace("Be brief.", new string('x', 601)),
            merge.Replace("\"chair\"", "\"rounds\":2,\"chair\""), merge.Replace("\"role\":\"skeptic\"", "\"role\":\"skeptic\",\"tools\":true") })
            Verify(!Setup(Settings(odd)).Lineups.ContainsKey("merge"), "never shown in part and saved over: " + odd[..Math.Min(60, odd.Length)]);
        Verify(!Setup(Settings(merge).Replace("\"protector\"", "\"analyst\"")).Lineups.ContainsKey("magi"), "a judge keeps its role");

        var third = CouncilSeats.Another(now.Seats);
        Verify(third is { Role: "creative", Name: "Creative", Model: "", Instructions: "" } && third.Id.Length == 13, "the first role nobody has");
        Verify(CouncilSeats.Another([.. CouncilSeats.Roles.Select(r => new CouncilSeat(r, r, r, "", ""))]) is { Role: "analyst", Name: "Analyst 2" }, "a free name");
        Verify(CouncilSeats.Renamed("Analyst 2", "analyst", "skeptic", ["skeptic"]) == "Skeptic 2" && CouncilSeats.Renamed("Ada", "analyst", "skeptic", []) == "Ada", "a name of its own stays");
        CouncilModel[] models = [new("m1", "One", true), new("m2", "Two", false), new("m3", "Three", false)];
        Verify(CouncilSeats.Models(models, "m2").Select(c => c.Label).SequenceEqual(["The chat’s model", "One", "Two (can’t be used)"]) &&
            CouncilSeats.Models(models, "gone")[^1] is { Value: "gone", Label: "gone (not on this computer)" }, "a model that can't be used is still named");
        Verify(CouncilSeats.ModelProblem(models, "", "merge") == "" && CouncilSeats.ModelProblem(models, "m1", "merge") == "" &&
            CouncilSeats.ModelProblem(models, "m2", "merge").StartsWith("llama.cpp") && CouncilSeats.ModelProblem(models, "gone", "magi").Contains("takes this seat") &&
            CouncilSeats.ModelProblem(models, "gone", "merge", true).Contains("chairs"), "and what happens then");
        Verify(CouncilSeats.SameModel(setup.Lineups["triumvirate"]).StartsWith("Builder and Reviewer use the same model.") && CouncilSeats.SameModel(now) == "", "one model in two roles");

        var writes = new List<string>();
        string stored = Settings(merge);
        string? answer = null;
        using var api = new OracleChats(new OracleService(19486), new Fake(async (request, token) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            if (request.Method != HttpMethod.Get) { writes.Add(request.Method + " " + route + " " + await request.Content!.ReadAsStringAsync(token)); var reply = Reply(answer ?? "{\"error\":\"A Merge council has 1 to 8 seats.\"}"); if (answer == null) reply.StatusCode = HttpStatusCode.BadRequest; return reply; }
            return Reply(route switch
            {
                "/api/ping" => """{"app":"oracle","version":"3.8.1"}""",
                "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""",
                _ => stored
            });
        }));
        Verify(await api.SaveCouncilSeats(setup, now, setup.Pace, default) == setup && writes.Count == 0, "nothing changed, nothing sent");
        var changed = now with { Seats = [now.Seats[0] with { Model = "m2" }], Chair = "" };
        await Reject<Notice>(() => api.SaveCouncilSeats(setup, changed with { Seats = [now.Seats[0] with { Role = "custom", Instructions = " " }] }, setup.Pace, default), "a custom seat needs words");
        await Reject<Notice>(() => api.SaveCouncilSeats(setup, changed with { Seats = [now.Seats[0] with { Instructions = "password = hunter2hunter2" }] }, setup.Pace, default), "no credentials");
        Verify(writes.Count == 0, "refused before anything is sent");
        try { await api.SaveCouncilSeats(setup, changed, setup.Pace, default); Verify(false, "refused"); }
        catch (Notice refused) { Verify(refused.Message == "A Merge council has 1 to 8 seats.", "the service's own words: " + refused.Message); }
        answer = Settings("""{"seats":[{"id":"merge-analyst","name":"Analyst","role":"analyst","model":"m2","instructions":""}],"chair":""}""");
        var saved = await api.SaveCouncilSeats(setup, changed, setup.Pace, default);
        Verify(saved.Lineups["merge"] == changed && saved.Seats["merge"] == "Analyst", "saved");
        Verify(writes[^1] == """PUT /api/settings {"councilLineups":{"merge":{"seats":[{"id":"merge-analyst","name":"Analyst","role":"analyst","model":"m2","instructions":""}],"chair":""}}}""", "only this council is sent: " + writes[^1]);
        answer = Settings(merge, "long");
        await api.SaveCouncilSeats(setup, now, setup.Pace with { Length = "long" }, default);
        Verify(writes[^1] == """PUT /api/settings {"councilLength":"long"}""", "only the length is sent");
        await Reject<Notice>(() => api.SaveCouncilSeats(setup, changed, setup.Pace, default), "kept differently");
        int count = writes.Count;
        stored = Settings(merge.Replace("Doubter", "Critic"));
        try { await api.SaveCouncilSeats(setup, changed, setup.Pace, default); Verify(false, "a change from another device"); }
        catch (Notice refused) { Verify(refused.Message == CouncilSeats.ChangedElsewhere && writes.Count == count, "is never written over"); }
        var switched = setup.Lineups["magi"] with { Options = new Dictionary<string, int> { ["amend"] = 1 } };
        Verify(JsonSerializer.Serialize(CouncilSeats.Body(switched)).EndsWith("\"chair\":\"\",\"amend\":true}") &&
            JsonSerializer.Serialize(CouncilSeats.Body(setup.Lineups["triumvirate"])).EndsWith("\"fixRounds\":3,\"deltaRounds\":3}"), "switches and numbers");
    }
}
