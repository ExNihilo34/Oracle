using System.Net;
using System.Text;
using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // What a project tells the model. test_together.py does the same with a real service.
    static async Task ProjectFilesTests()
    {
        const string id = "abcdef99", file = "a1b2c3d4e5f6", path = "/api/projects/" + id;
        string Stored(string name = "Garden", string instructions = "Answer briefly.\nUse °C.", string status = "ready", object? knowledge = null) => JsonSerializer.Serialize(new
        {
            id, name, description = "Beds and pots", instructions, chats = 3,
            files = new object[] { new { id = file, name = "Plan <1>.pdf", kind = "pdf", sizeBytes = 482113, status, note = status == "failed" ? "This PDF is protected." : "" } },
            knowledge = knowledge ?? new { mode = "full", tokens = 3277, contextSize = 32768, modelName = "Example 12B" }
        });
        static ProjectDetails Read(string json) { using var doc = JsonDocument.Parse(json); return ProjectFiles.Read(doc.RootElement); }

        var shown = Read(Stored());
        Verify(shown is { Name: "Garden", Description: "Beds and pots", Reading: false, Crowded: false, Files: [{ Name: "Plan <1>.pdf", Line: "PDF   ·   482 KB", Ready: true }] }, "a project and its file");
        Verify(shown.Knowledge == "Read in full with every message   ·   10 % of Example 12B’s context size", "how much the model reads: " + shown.Knowledge);
        Verify(Read(Stored(status: "processing")) is { Reading: true, Knowledge: "", Files: [{ Line: "Reading…" }] }, "a file that is being read");
        Verify(Read(Stored(status: "failed")).Files[0] is { Attention: true, Line: "This PDF is protected." }, "why a file can't be read");
        Verify(Read(Stored(knowledge: new { mode = "auto", tokens = 90000, contextSize = 32768 })) is { Crowded: true, Knowledge: ProjectFiles.Auto }, "too much to read at once");
        Verify(Read(Stored(knowledge: new { tokens = 90000 })).Knowledge == ProjectFiles.NoModel, "no model is loaded");
        const string secret = "The password = hunter2hunter2 opens the shed.";
        Verify(Read(Stored(instructions: secret)).Instructions == secret, "a text that is edited is never masked");
        foreach (var bad in new[] { "[]", "{}", """{"id":"abcdef99","name":"x"}""", """{"id":"../x","name":"x","files":[]}""", """{"id":"abcdef99","name":"x","instructions":5,"files":[]}""" })
            try { Read(bad); Verify(false, "unreadable project " + bad); } catch (JsonException) { Verify(true, "unreadable"); }

        string stored = Stored();
        var writes = new List<(string Line, string Body, long? Length)>();
        Func<HttpResponseMessage> answer = () => Reply(Stored());
        using var api = new OracleChats(new OracleService(19487), new Fake(async (request, token) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            if (request.Method != HttpMethod.Get)
            {
                writes.Add((request.Method + " " + route, await request.Content!.ReadAsStringAsync(token), request.Content.Headers.ContentLength));
                return answer();
            }
            if (route.EndsWith("/download"))
                return new(HttpStatusCode.OK) { Content = new ByteArrayContent("%PDF original"u8.ToArray()) };
            return Reply(route switch
            {
                "/api/ping" => """{"app":"oracle","version":"3.8.0"}""",
                "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""",
                path => stored,
                path + "/files/" + file + "/text?offset=0&limit=100000" => """{"text":"Bed 1 🌱🌱","offset":0,"total":9}""",
                _ => throw new Exception("Unexpected read " + route)
            });
        }));
        static HttpResponseMessage Refused(HttpStatusCode code, string error) =>
            new(code) { Content = new StringContent(JsonSerializer.Serialize(new { error }), Encoding.UTF8, "application/json") };

        var before = await api.ProjectDetails(id, default);
        Verify(await api.SaveProject(before, " Garden ", "Beds and pots", "Answer briefly.\r\nUse °C.", default) == before && writes.Count == 0, "nothing changed, nothing sent");
        await api.SaveProject(before, "Garden", "Beds and pots", "Answer briefly.\r\nUse °F.", default);
        Verify(writes.Single() is { Line: "PATCH " + path } patch && JsonDocument.Parse(patch.Body).RootElement is var sent &&
            sent.EnumerateObject().Count() == 1 && sent.GetProperty("instructions").GetString() == "Answer briefly.\nUse °F.", "only what was changed");
        stored = Stored(instructions: "Written on the phone.");
        await Reject<Notice>(() => api.SaveProject(before, "Garden", "Beds and pots", "Mine", default), "another device's text is never overwritten");
        await api.SaveProject(before, "Balcony", "Beds and pots", before.Instructions, default);
        Verify(writes.Count == 2 && writes[1].Body == """{"name":"Balcony"}""", "a name changes beside it");
        foreach (var (name, about, text) in new[] { ("", "", ""), (new string('x', 201), "", ""), ("x", new string('x', 2001), ""), ("x", "", new string('x', 200_001)) })
            await Reject<Notice>(() => api.SaveProject(before, name, about, text, default), "too long or empty");
        Verify(writes.Count == 2, "refused before anything is sent");
        writes.Clear();

        var folder = Directory.CreateTempSubdirectory("oracle-files-");
        try
        {
            string note = Path.Combine(folder.FullName, "Été.txt");
            await File.WriteAllTextAsync(note, "Bed 1");
            answer = () => Reply($$"""{"id":"{{file}}","name":"Été.txt","kind":"text","sizeBytes":5,"status":"processing"}""");
            var added = await api.AddProjectFile(id, note, default);
            var body = JsonDocument.Parse(writes.Single().Body).RootElement;
            Verify(added.Reading && writes[0].Line == "POST " + path + "/files" && writes[0].Length > 20 && body.GetProperty("name").GetString() == "Été.txt" &&
                Encoding.UTF8.GetString(body.GetProperty("data").GetBytesFromBase64()) == "Bed 1", "a file goes with its name and its size announced");
            answer = () => Refused(HttpStatusCode.Conflict, "This file is already in the project.");
            Verify(await Message(() => api.AddProjectFile(id, note, default)) == "This file is already in the project.", "the service's own reason");
            answer = () => Refused(HttpStatusCode.InternalServerError, "token = abcdef0123456789abcdef0123456789");
            Verify(!(await Message(() => api.AddProjectFile(id, note, default))).Contains("abcdef0123"), "never a credential");
            writes.Clear();
            string empty = Path.Combine(folder.FullName, "empty.txt"), large = Path.Combine(folder.FullName, "large.bin");
            await File.WriteAllTextAsync(empty, "");
            using (var big = File.Create(large)) big.SetLength(ProjectFiles.MaxBytes + 1);
            Verify((await Message(() => api.AddProjectFile(id, empty, default))).EndsWith(ProjectFiles.Empty) &&
                (await Message(() => api.AddProjectFile(id, large, default))).EndsWith(ProjectFiles.TooLarge) &&
                (await Message(() => api.AddProjectFile(id, Path.Combine(folder.FullName, "gone.txt"), default))).EndsWith(ProjectFiles.Unreadable) && writes.Count == 0, "refused without a transfer");

            var part = await api.ProjectFileText(id, file, 0, default);
            Verify(part is { Text: "Bed 1 🌱🌱", Next: 8, Total: 9 }, "an emoji counts as one character, as on the service");
            string copy = Path.Combine(folder.FullName, "copy.pdf");
            await File.WriteAllTextAsync(copy, "older");
            await api.SaveProjectFile(id, file, copy, default);
            Verify(await File.ReadAllTextAsync(copy) == "%PDF original" && folder.GetFiles("*.partial").Length == 0, "the original, whole");
            await Reject<Notice>(() => api.SaveProjectFile(id, file, Path.Combine(folder.FullName, "missing", "copy.pdf"), default), "a folder that isn't there");

            answer = () => Reply("""{"ok":true}""");
            await api.RemoveProjectFile(id, file, default);
            Verify(writes.Single().Line == "DELETE " + path + "/files/" + file, "one file is removed");
            answer = () => Reply("""{"ok":false}""");
            await Reject<Notice>(() => api.RemoveProjectFile(id, file, default), "an unconfirmed removal is reported");
            await Reject<Notice>(() => api.RemoveProjectFile(id, "../../chats", default), "made-up file");
        }
        finally { folder.Delete(true); }
        Console.WriteLine("Project files passed.");

        static async Task<string> Message(Func<Task> work)
        {
            try { await work(); return ""; } catch (Notice reason) { return reason.Message; }
        }
    }
}
