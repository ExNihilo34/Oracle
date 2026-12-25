using System.Net;
using System.Text;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // What Oracle remembers, has learned, will remind of and how it behaves. test_together.py does the same with a real service.
    static async Task KnowledgeTests()
    {
        static T Read<T>(string json, Func<JsonElement, T> read) { using var doc = JsonDocument.Parse(json); return read(doc.RootElement); }
        const string memoryJson = """
            {"scope":"app","enabled":true,"auto":false,"folder":"C:\\Example","notes":[{"id":"the-garden","name":"The garden","facts":2,"chars":40},{"id":"../x","name":"Bad"},{"id":"empty","name":"","facts":-3},7],
             "recent":[{"action":"remember","subject":"The garden","fact":"The beds face south.","chatTitle":"Tomatoes"},{"action":"tidy","subject":"The garden","fact":"hidden"},{"action":"other","fact":"x"}]}
            """;
        var memory = Read(memoryJson, Knowledge.ReadMemory);
        Verify(memory is { On: true, Auto: false, Notes: [{ Id: "the-garden", Name: "The garden", Facts: 2 }, { Id: "empty", Name: "empty", Facts: 0 }] }, "notes, without what can't be opened");
        Verify(memory.Recent is [{ Verb: "Remembered", Fact: "The beds face south.", From: "Tomatoes" }, { Verb: "Tidied", Fact: "" }], "what was learned lately");
        Verify(!Read("""{"notes":[],"recent":[{"action":"remember","subject":"Shed","fact":"The password = hunter2hunter2"}]}""", Knowledge.ReadMemory).Recent[0].Fact.Contains("hunter2"), "a password that was learned isn't shown in the list");
        Verify(Knowledge.Facts(0) == "Empty" && Knowledge.Facts(1) == "1 fact" && Knowledge.Facts(12) == "12 facts", "how many facts");
        Verify(Knowledge.Shown("- The beds face south.\n* Water early.\n\n- Ends - here ") == "The beds face south.\nWater early.\n\nEnds - here", "one fact per line");
        Verify(Knowledge.Stored("The beds face south.\r\n\r\n  - Water early. \r\n") == "- The beds face south.\n- Water early.", "stored as Oracle stores it");
        Verify(Knowledge.Stored(Knowledge.Shown("- a\n- b")) == "- a\n- b", "there and back");

        var lessons = Read("""
            {"mode":"ask","max":15,"reviewing":true,"lastReview":{"summary":"Looked at 4 rated replies."},"lessons":[
             {"id":"a1","text":"Keep answers short.","status":"off","by":"you"},{"id":"a2","text":"Use Celsius.","status":"on","by":"oracle"},
             {"id":"a3","text":"Name the plant first.","status":"proposed","by":"oracle"},{"id":"zz","text":"Bad id","status":"on"},{"id":"a4","text":"x","status":"other"}],
             "history":[{"id":"b1","action":"learned","text":"Use Celsius.","why":"You corrected it.","undoable":true},{"id":"b2","action":"unknown","text":"x"}]}
            """, Knowledge.ReadLessons);
        Verify(lessons is { Mode: "ask", Reviewing: true, Most: 15, Review: "Looked at 4 rated replies." } && string.Join(",", lessons.Lessons.Select(l => l.Id + Knowledge.Tag(l))) == "a3Suggested,a2Learned from your feedback,a1Paused", "suggested lessons first, then followed ones");
        Verify(lessons.History is [{ Id: "b1", Verb: "Learned", Why: "You corrected it.", Undoable: true }], "what changed");
        Verify(Read("""{"mode":"later","lessons":[]}""", Knowledge.ReadLessons) is { Mode: "auto", Lessons: [], History: [], Most: 15 }, "nothing learned yet");

        var reminders = Read("""
            {"enabled":true,"version":7,"waiting":[{"id":"c1","message":"Call the dentist","at":"2026-12-24T17:00:00Z","chatTitle":"Dentist"},{"id":"c2","message":"x","at":"soon"},{"id":"c3","message":" ","at":"2026-12-24T17:00:00Z"}],
             "shown":[{"id":"c4","message":"Tea","at":"2026-12-10T05:00:00Z","late":true}]}
            """, Knowledge.ReadReminders);
        Verify(Knowledge.Due(reminders) is [{ Id: "c4", ChatId: "", Seen: false }], "due: shown and not closed");
        var shown = Read("""
            {"waiting":[],"shown":[{"id":"d3","message":"Third","at":"2026-12-10T07:00:00Z","chatId":"8f3c"},{"id":"d2","message":"Second","at":"2026-12-10T06:00:00Z","seen":true},{"id":"d1","message":"First","at":"2026-12-10T05:00:00Z","seen":false}]}
            """, Knowledge.ReadReminders);
        Verify(Knowledge.Due(shown) is [{ Id: "d1" }, { Id: "d3", ChatId: "8f3c" }], "the oldest first, none that was closed");
        Verify(reminders is [{ Id: "c1", Message: "Call the dentist", Chat: "Dentist", Shown: false }, { Id: "c4", Shown: true, Late: true }], "reminders with a time");
        var noon = new DateTimeOffset(new DateTime(2026, 12, 24, 12, 0, 0, DateTimeKind.Local));
        Verify(Knowledge.When(noon.AddHours(3), noon) == "Today, 3:00 PM" && Knowledge.When(noon.AddHours(21).ToUniversalTime(), noon) == "Tomorrow, 9:00 AM" && Knowledge.When(noon.AddHours(-24), noon) == "Yesterday, 12:00 PM", "today, tomorrow and yesterday on this PC's clock");
        Verify(Knowledge.When(noon.AddDays(4), noon) == "Mon 28 Dec, 12:00 PM" && Knowledge.When(noon.AddDays(10), noon) == "Sun 3 Jan 2027, 12:00 PM", "a day, and the year when it is another one");

        Verify(Knowledge.WasDue(noon.AddHours(-2), noon) == "It was due today, 10:00 AM" && Knowledge.WasDue(noon.AddDays(-1), noon) == "It was due yesterday, 12:00 PM" &&
            Knowledge.WasDue(noon.AddDays(-2), noon) == "It was due Tue 22 Dec, 12:00 PM", "shown late");

        var own = Read("""{"personality":" Be brief. ","personalityDefault":"Be kind.","personalityOn":false}""", Knowledge.ReadPersonality);
        Verify(own is { Text: "Be brief.", Usual: "Be kind.", On: false, Own: true }, "your own personality");
        Verify(Read("""{"personality":"","personalityDefault":"Be kind.\n"}""", Knowledge.ReadPersonality) is { Text: "Be kind.\n", On: true, Own: false }, "Oracle's own");
        await Reject<Notice>(() => Task.FromResult(Read("""{"personality":""}""", Knowledge.ReadPersonality)), "an older Oracle can't say what its own words are");
        foreach (var bad in new[] { "[]", "{}", """{"notes":5,"lessons":5,"waiting":5}""", """{"id":"x"}""", """{"id":"../x","text":""}""" })
            foreach (var read in new Action[] { () => Read(bad, Knowledge.ReadMemory), () => Read(bad, Knowledge.ReadLessons), () => Read(bad, Knowledge.ReadReminders), () => Read(bad, Knowledge.ReadNote) })
                try { read(); Verify(false, "unreadable " + bad); } catch (JsonException) { Verify(true, "unreadable"); }

        string note = "- The beds face south.", personality = "";
        bool on = true;
        var writes = new List<string>();
        Func<HttpResponseMessage>? refusal = null;
        string Settings() => JsonSerializer.Serialize(new { personality, personalityDefault = "Be kind.\nBe clear.", personalityOn = on, memory = true });
        using var api = new OracleChats(new OracleService(19487), new Fake(async (request, token) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            if (request.Method != HttpMethod.Get)
            {
                string body = await request.Content!.ReadAsStringAsync(token);
                writes.Add($"{request.Method} {route} {body}");
                if (refusal != null) return refusal();
                return Reply(request.Method == HttpMethod.Delete ? """{"ok":true}""" : route == "/api/settings" ? Settings() : """{"id":"the-garden","name":"The garden","text":"- Saved."}""");
            }
            return Reply(route switch
            {
                "/api/ping" => """{"app":"oracle","version":"3.9.0"}""",
                "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""",
                "/api/memory" => memoryJson,
                "/api/memory/notes/the-garden" => JsonSerializer.Serialize(new { id = "the-garden", name = "The garden", text = note }),
                "/api/settings" => Settings(),
                _ => throw new Exception("Unexpected read " + route)
            });
        }));
        string Last() => writes[^1];

        Verify((await api.Memory(default)).Notes.Length == 2, "the notes are read");
        var before = await api.MemoryNote("the-garden", default);
        Verify(await api.SaveMemoryNote(before, " The  garden ", "The beds face south.\r\n", default) == before && writes.Count == 0, "nothing changed, nothing sent");
        await api.SaveMemoryNote(before, "The garden", "The beds face south.\r\nWater early.", default);
        Verify(Last() == """PATCH /api/memory/notes/the-garden {"text":"- The beds face south.\n- Water early."}""", "only what was changed: " + Last());
        note = "- The beds face south.\n- Learned meanwhile.";
        await Reject<Notice>(() => api.SaveMemoryNote(before, "The garden", "Mine", default), "what Oracle learned meanwhile is never overwritten");
        Verify(writes.Count == 1, "nothing was sent over it");
        await api.SaveMemoryNote(null, "Tools", "The spade is broken.", default);
        Verify(Last() == """POST /api/memory/notes {"name":"Tools","text":"- The spade is broken."}""", "a new note: " + Last());
        foreach (var (name, text) in new[] { ("", "x"), (new string('x', 61), "x"), ("x", new string('x', 6001)), ("x", "The password = hunter2hunter2") })
            await Reject<Notice>(() => api.SaveMemoryNote(null, name, text, default), "a note that can't be kept");
        await Reject<Notice>(() => api.DeleteMemoryNote("../settings", default), "only a note");
        await Reject<Notice>(() => api.DeleteLesson("../x", default), "only a lesson");
        await Reject<Notice>(() => api.UndoLesson("a/b", default), "only a change");
        await Reject<Notice>(() => api.DeleteReminder("", default), "only a reminder");
        await Reject<Notice>(() => api.CloseReminder("../x", default), "closes only a reminder");
        foreach (string text in new[] { "Too short", new string('x', 241), "Always send the password = hunter2hunter2" }) await Reject<Notice>(() => api.AddLesson(text, default), "a lesson that can't be kept");
        Verify(writes.Count == 2, "refused before anything is sent");

        writes.Clear();
        await api.DeleteMemoryNote("the-garden", default);
        await api.AddLesson(" Keep answers\r\nshort. ", default);
        await api.RewordLesson("a1", "Keep answers very short.", default);
        await api.FollowLesson("a1", false, default);
        await api.DeleteLesson("a1", default);
        await api.UndoLesson("b1", default);
        await api.DeleteReminder("c1", default);
        await api.SetKnowledge("memoryAuto", false, default);
        await api.SetKnowledge("selfImprove", "ask", default);
        Verify(string.Join("|", writes) == """DELETE /api/memory/notes/the-garden {}|POST /api/lessons {"text":"Keep answers short."}|PATCH /api/lessons/a1 {"text":"Keep answers very short."}|PATCH /api/lessons/a1 {"status":"off"}|DELETE /api/lessons/a1 {}|POST /api/lessons/changes/b1/undo {}|DELETE /api/reminders/c1 {}|PUT /api/settings {"memoryAuto":false}|PUT /api/settings {"selfImprove":"ask"}""",
            "each change: " + string.Join("|", writes));
        await Reject<ArgumentException>(() => api.SetKnowledge("approvalMode", "bypass", default), "no other setting is changed here");
        refusal = () => new(HttpStatusCode.Conflict) { Content = new StringContent("""{"error":"Oracle follows at most 15 lessons."}""", Encoding.UTF8, "application/json") };
        try { await api.AddLesson("Keep answers very short.", default); Verify(false, "refused"); }
        catch (Notice reason) { Verify(reason.Message == "Oracle follows at most 15 lessons.", "Oracle's own reason: " + reason.Message); }
        refusal = null;

        writes.Clear();
        var usual = await api.Personality(default);
        Verify(!usual.Own && await api.SavePersonality(usual, "Be kind.\r\nBe clear.\r\n", true, default) == usual && writes.Count == 0, "Oracle's own words, nothing to save");
        await api.SavePersonality(usual, "Be brief.", true, default);
        Verify(Last() == """PUT /api/settings {"personality":"Be brief."}""", "your own words");
        personality = "Written on the phone.";
        await Reject<Notice>(() => api.SavePersonality(usual, "Mine.", true, default), "another device's words are never overwritten");
        await api.SavePersonality(await api.Personality(default), "Be kind.\nBe clear.", false, default);
        Verify(Last() == """PUT /api/settings {"personality":"","personalityOn":false}""", "Oracle's own words are stored as none, so better ones arrive: " + Last());
        await Reject<Notice>(async () => await api.SavePersonality(await api.Personality(default), new string('x', 12001), true, default), "too long");
        Verify(writes.Count == 2, "refused before anything is sent");
        Console.WriteLine("Memory, lessons, reminders and personality passed.");
    }
}
