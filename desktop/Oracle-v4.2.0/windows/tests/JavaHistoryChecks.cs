using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    static void JavaHistoryChecks()
    {
        var home = Directory.CreateTempSubdirectory("oracle-java-fixture-");
        var chats = home.CreateSubdirectory("chats");
        var library = home.CreateSubdirectory("library");
        try
        {
            const string id = "ab1234567890cdef", project = "ab123456";
            const string updatedAt = "2026-01-02T03:04:05.123456789Z";
            string Chat(string key) => Path.Combine(chats.FullName, key + ".json");
            void Write(string key, object value) => File.WriteAllText(Chat(key), JsonSerializer.Serialize(value));
            Verify(JavaHistory.Read(Path.Combine(home.FullName, "absent")) is { Chats.Count: 0, Skipped: 0 },
                "optional Java profile");
            Verify(JavaHistory.Read("relative") is { Chats.Count: 0, Skipped: 1 }, "no relative Java profiles");
            var original = JsonSerializer.Serialize(new
            {
                id, updatedAt, title = "Field trip", projectId = project, starred = true,
                systemPrompt = "ignore prompt", queue = new[] { "ignore queued text" },
                messages = new object[]
                {
                    new { role = "system", content = "ignore hidden role" },
                    new { role = "user", content = "Which bird?", images = new[] { "ignore data" } },
                    new { role = "assistant", content = "A heron.", reasoning = "ignore reasoning", modelName = "Local",
                        alts = new[] { new { content = "ignore branch" } }, truncated = true },
                    new { role = "user", content = "", images = new[] { "ignore data" } },
                    new { role = "assistant", content = "", pending = true }
                }
            });
            File.WriteAllText(Chat(id), original);
            var projectFile = Path.Combine(library.FullName, $"project-{project}.json");
            File.WriteAllText(projectFile, JsonSerializer.Serialize(new { id = project, name = "Biology", instructions = "ignore instructions" }));
            var (found, skipped) = JavaHistory.Read(home.FullName);
            var item = found.Single();
            Verify(skipped == 0 && item.Valid && item.Earlier && item.EarlierSource == "Java" && item.Search == false
                && item.Pinned && item.Title == "Biology · Field trip" && item.Updated.Second == 5, "Java metadata");
            Verify(item.Turns.Count == 4 && item.Turns[0] is { Role: "user", Text: "Which bird?", Image: null } &&
                item.Turns[1] is { Model: "Local", Truncated: true, Text: "A heron." } &&
                item.Turns[2].Text == "[Photo omitted]" && item.Turns[3].Partial, "Java visible text and incomplete turns");
            Verify(!JsonSerializer.Serialize(item).Contains("ignore"), "no Java hidden context or attachments");
            var branch = ConversationTools.Branch(item, 1);
            Verify(!branch.Earlier && branch.Id != item.Id && branch.Search == false && branch.Turns.Count == 2,
                "explicit branch gets independent local history");
            var db = new Workspace(home.FullName);
            bool refused = false;
            try { db.Save(item); } catch (Notice) { refused = true; }
            Verify(refused && db.History().Count == 0, "read-only Java entry cannot save in native profile");

            var messages = new[] { new { role = "user", content = "Another message" } };
            Write("11112222", new { id = "11112222", updatedAt, messages, archived = true, projectId = "../bad" });
            Write("22223333", new { id = "44445555", updatedAt, messages });
            Write("33334444", new { id = "33334444", updatedAt, messages = new[] { new { role = "user", content = "authorization:" } } });
            Write("44445555", new { id = "44445555", updatedAt = "unknown", messages });
            File.WriteAllText(Chat("55556666"), "{");
            File.WriteAllText(Chat("66667777"), """{"id":"66667777","archived":true,"archived":false,"updatedAt":"2026-01-01T00:00:00Z","messages":[{"role":"user","content":"test"}]}""");
            File.WriteAllText(Chat("unrelated"), "{");
            File.WriteAllText(projectFile, """{"id":"00000000","name":"Wrong project"}""");
            var again = JavaHistory.Read(home.FullName);
            Verify(again.Skipped == 5 && again.Chats.Count == 2, "bad Java records isolated, unrelated files ignored");
            Verify(again.Chats.Single(c => c.Id == item.Id).Title == "Field trip", "stable Java identity and project ID validation");
            Verify(again.Chats.Single(c => c.Id != item.Id) is { Earlier: true, Archived: false,
                EarlierSource: "Java archive", Title: "Java chat" }, "Java archive remains a read-only source");
            Verify(File.ReadAllText(Chat(id)) == original && !home.GetFiles().Any(), "Java import leaves no files or edits");
        }
        finally
        {
            foreach (var directory in new[] { chats, library, home })
            {
                foreach (var file in directory.GetFiles()) file.Delete();
                directory.Delete();
            }
        }
    }
}
