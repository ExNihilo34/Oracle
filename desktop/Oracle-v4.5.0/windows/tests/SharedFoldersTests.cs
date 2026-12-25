using System.Net;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // Choosing folders and asking for the last reply again. test_together.py covers the ordinary
    // way with a real service.
    static async Task SharedFoldersTests()
    {
        const string chat = "abcdef01", path = "/api/chats/" + chat, notes = "3f2a9c1b7d4e",
            remote = "0123456789abcdef0123456789abcdef.aaaa9c1b7d4e";
        string Json(object value) => JsonSerializer.Serialize(value);
        foreach (var bad in new[] { "", "notes", "3F2A9C1B7D4E", "../3f2a9c1b", remote + ".3f2a9c1b7d4e", notes + "/x" })
            Verify(!OracleChats.FolderId(bad), "folder identifier " + bad);
        Verify(OracleChats.FolderId(notes) && OracleChats.FolderId(remote), "folder identifiers");

        var writes = new List<string>();
        string state = "", list = "[]";
        Func<string, string> write = _ => throw new Exception("Unexpected write");
        OracleChats Client() => new(new OracleService(19484), new Fake(async (request, token) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            if (request.Method == HttpMethod.Get) return Reply(route switch
            {
                "/api/ping" => """{"app":"oracle","version":"3.7.0"}""",
                "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""",
                "/api/status" => """{"model":{"id":"m1"},"screen":{"active":false},"reach":{"screens":{},"running":{}}}""",
                "/api/workfolders" => list,
                path => state,
                _ => throw new Exception("Unexpected read " + route)
            });
            writes.Add(request.Method + " " + route + " " + await request.Content!.ReadAsStringAsync(token));
            return Reply(write(route));
        }));
        string Chat(string[] folders, bool web = false, object[]? messages = null, object[]? queue = null) => Json(new
        {
            id = chat, folders, tools = new { web }, queue = queue ?? [],
            messages = messages ?? [new { id = "u1", role = "user", content = "Hi" }, new { id = "a1", role = "assistant", content = "Hello" }]
        });
        using var api = Client();
        list = Json(new object[]
        {
            new { id = notes, name = "Notes", path = "D:\\Notes", access = "edit", exists = true, projects = new[] { "abcdef99" } },
            new { id = remote, name = "Plans on Gaming PC", path = "", access = "read", machine = "Gaming PC", exists = false },
            new { id = "../x", name = "Odd", access = "edit" }
        });
        var found = await api.SharedFolders(default);
        Verify(found is [{ Name: "Notes", Edit: true, Exists: true, Where: "D:\\Notes", Projects: ["abcdef99"] },
            { Edit: false, Exists: false, Where: "On Gaming PC" }], "folders here and on another machine");

        state = Chat([notes]);
        write = _ => Chat([notes, remote]);
        Verify((await api.SetFolders(chat, [notes], [notes, remote], default)).Folders == 2 &&
            writes.Single() == $$"""PATCH {{path}} {"folders":["{{notes}}","{{remote}}"]}""", "only the folders change");
        await Reject<Notice>(() => api.SetFolders(chat, [], [remote], default), "changed on another device");
        await Reject<Notice>(() => api.SetFolders(chat, [notes], ["../x"], default), "made-up folder");
        Verify(writes.Count == 1, "refused before anything is written");
        write = _ => Chat([notes]);
        await Reject<Notice>(() => api.SetFolders(chat, [notes], [notes, remote], default), "a folder that was dropped is reported");

        writes.Clear();
        write = _ => """{"assistantId":"a2"}""";
        await api.Regenerate(chat, "m1", null, default);
        Verify(writes.Single() == $$"""POST {{path}}/regenerate {"messageId":"a1"}""", "exactly the reply on screen, once");
        await Reject<Notice>(() => api.Regenerate(chat, "m2", null, default), "another model was chosen meanwhile");
        await Reject<Notice>(() => api.Regenerate(chat, "m1", _ => throw new Notice("Moved."), default), "destination changed");
        foreach (var refused in new[] { Chat([], web: true), Chat([], messages: []),
            Chat([], messages: [new { id = "u1", role = "user", content = "Hi" }]),
            Chat([], messages: [new { id = "a1", role = "assistant", content = "", pending = true }]),
            Chat([], queue: [new { id = "q1", content = "Next" }]) })
        {
            state = refused;
            await Reject<Notice>(() => api.Regenerate(chat, "m1", null, default), "not a finished reply without extra access");
        }
        Verify(writes.Count == 1, "refused without a write");

        // Thinking levels: the vectors of tests/web/effort.test.mjs.
        string[] Offer(string model) { using var doc = JsonDocument.Parse(model); return ThinkingLevels.Offered(doc.RootElement); }
        Verify(Offer("{}").Length == 5 && Offer("""{"thinking":false,"effort":[]}""").Length == 0 &&
            Offer("""{"thinking":true,"effort":["off","low","high","odd"]}""").SequenceEqual(["auto", "off", "low", "high"]), "levels a model offers");
        Verify(ThinkingLevels.Shown("medium", ["auto", "low", "high"]) == "high" && ThinkingLevels.Shown("high", ["auto", "low"]) == "auto" &&
            ThinkingLevels.Shown("low", []) == "low", "a missing level is the next one up");
        await Reject<Notice>(() => api.SetEffort(chat, "extreme", default), "unknown level");

        // Undo keeps to real change identifiers, and a step says when there is something to undo.
        await Reject<Notice>(() => api.Undo("../settings", default), "made-up change");
        Verify(writes.Count == 1, "still nothing written");
        string Step(string extra) => $$"""{"steps":[{"kind":"folder","status":"done"{{extra}}}]}""";
        string Undoable(string extra) { using var doc = JsonDocument.Parse(Step(extra)); return ReplyActivity.Parse(doc.RootElement)!.Steps[0].Change; }
        Verify(Undoable($$""","change":"{{notes}}" """) == notes && Undoable("") == "" && Undoable(""","change":"../x" """) == "" &&
            Undoable($$""","change":"{{notes}}","undone":true""") == "", "what can be undone");

        // Adding a folder of this PC, and saying so when paired machines get to use it.
        bool shares = false;
        writes.Clear();
        using var links = new MachineLinks(new OracleService(19485), new Fake(async (request, token) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            if (request.Method != HttpMethod.Get)
            {
                string body = await request.Content!.ReadAsStringAsync(token);
                writes.Add(request.Method + " " + route + " " + body);
                if (body.Contains("Windows")) return new HttpResponseMessage(HttpStatusCode.BadRequest)
                    { Content = new StringContent("""{"error":"Choose a folder of your own."}""", System.Text.Encoding.UTF8, "application/json") };
            }
            if (route == "/api/settings") shares = true;
            return Reply(route switch
            {
                "/api/ping" => """{"app":"oracle","version":"3.7.0"}""",
                "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""",
                "/api/settings" => """{"shareFolders":true}""",
                "/api/reach/folders" => Json(new { id = notes }),
                "/api/reach" => Json(new { shareFolders = shares, lending = true }),
                _ => throw new Exception("Unexpected " + route)
            });
        }));
        Verify(await links.AddFolder("D:\\Notes", false, false, default) == new FolderSharing(notes, false, true) &&
            writes.Single() == """POST /api/reach/folders {"path":"D:\\Notes","access":"read"}""", "a folder stays on this PC");
        Verify((await links.AddFolder("D:\\Notes", true, true, default)).Shared &&
            writes[1] == """PUT /api/settings {"shareFolders":true}""" && writes[2].EndsWith("\"access\":\"edit\"}"), "shared when agreed");
        try { await links.AddFolder("C:\\Windows", false, false, default); throw new Exception("accepted"); }
        catch (Notice reason) { Verify(reason.Message == "Choose a folder of your own.", "the service's reason is shown"); }
    }
}
