using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // Documents, pages and programs in a reply. The first cases are the ones the service and Oracle's page are held to.
    static async Task ArtifactTests()
    {
        using (var shared = JsonDocument.Parse(typeof(Tests).Assembly.GetManifestResourceStream("artifact_cases.json")!))
        {
            int count = 0;
            foreach (var one in shared.RootElement.EnumerateArray())
            {
                string name = one.GetProperty("name").GetString()!, text = ProjectFiles.Lines(one.GetProperty("text").GetString()!);
                var found = Artifacts.Parse(text);
                var expected = one.GetProperty("found").EnumerateArray().ToArray();
                Verify(found.Length == expected.Length, "how many: " + name);
                foreach (var (block, want) in found.Zip(expected))
                {
                    Verify(block.Title == want.GetProperty("title").GetString() && block.Language == want.GetProperty("language").GetString(), "title and language: " + name);
                    Verify(block.Content == want.GetProperty("content").GetString() && block.Closed == want.GetProperty("closed").GetBoolean(), "content: " + name);
                    Verify(Artifacts.KindOf(block.Language, block.Content) == want.GetProperty("kind").GetString(), "kind: " + name);
                    Verify(block.Start >= 0 && block.End <= text.Length && text[block.Start..block.End].Contains("rtifact", StringComparison.OrdinalIgnoreCase), "place: " + name);
                }
                count++;
            }
            Verify(count >= 19, "the shared cases were read");
        }
        const string two = "Before.\n\nArtifact: One\n```md\n# 1\n```\nBetween\nArtifact: Two\n~~~python\nprint(2)\n~~~\nAfter";
        var blocks = Artifacts.Parse(two);
        Verify(two[..blocks[0].Start] == "Before.\n\n" && two[blocks[0].End..blocks[1].Start] == "\nBetween\n" && two[blocks[1].End..] == "\nAfter", "what stands around them stays");
        Verify(Artifacts.Parse("Artifact: Empty\n```").Length == 1 && Artifacts.Parse("Artifact:").Length == 0 && Artifacts.Parse("artifact").Length == 0, "the last line");
        var watch = System.Diagnostics.Stopwatch.StartNew();
        foreach (string odd in new[] { "Artifact: " + new string(' ', 200_000) + "x", "Artifact: a\n" + new string('`', 200_000) + "x`", string.Concat(Enumerable.Repeat("Artifact: a\n```md\n```py\n", 8000)), "Artifact: a\n\n" + new string(' ', 200_000) + "```" })
            Artifacts.Parse(odd);
        Verify(watch.Elapsed < TimeSpan.FromSeconds(5), "odd text takes no time: " + watch.Elapsed);

        Verify(Artifacts.CleanTitle("  **My   plan** ") == "My plan" && Artifacts.CleanTitle("`snake_game.py`") == "snake_game.py" && Artifacts.CleanTitle("__Bold__") == "Bold" && Artifacts.CleanTitle("") == "Untitled" &&
            Artifacts.CleanTitle(new string('x', 300)).Length == Artifacts.MaxTitle && Artifacts.CleanTitle("a\u200bb\ac") == "abc", "titles as the service keeps them");
        Verify(Artifacts.SameTitle(" Landing  PAGE ", "landing page") && !Artifacts.SameTitle("Landing page", "Landing pages"), "the same title");
        foreach (var (title, language, kind, file) in new[]
        {
            ("Snake: the game?", "python", "code", "Snake- the game-.py"), ("con", "html", "html", "con-artifact.html"), ("Dockerfile", "dockerfile", "code", "Dockerfile"), ("notes.md", "md", "markdown", "notes.md"),
            ("", "", "text", "Untitled.txt"), ("../../etc/passwd", "sh", "code", "-..-etc-passwd.sh"), ("aux.backup", "", "text", "aux.backup-artifact.txt"), ("A.", "klingon", "code", "A.txt"), ("C:\\Windows\\x", "bat", "code", "C--Windows-x.bat")
        })
        {
            string made = Artifacts.FileName(title, language, kind);
            Verify(made == file && Path.GetFileName(made) == made, "file name: " + made);
        }

        static T Read<T>(string json, Func<JsonElement, T> read) { using var doc = JsonDocument.Parse(json); return read(doc.RootElement); }
        var links = Read("""
            {"artifacts":[{"id":"0123456789abcdef","version":2,"title":"Plan","kind":"markdown","language":"markdown","at":0},{"id":"../../x","version":1,"title":"x","kind":"text","at":1},
             {"id":"0123456789abcdee","version":0,"title":"x","at":1},{"id":"0123456789abcded","version":1,"title":"Other","kind":"exe","language":5,"at":1},{"id":"0123456789abcdec","version":1,"title":"No place"}]}
            """, Artifacts.Links);
        Verify(links is [{ Id: "0123456789abcdef", Version: 2, Title: "Plan", Kind: "markdown", At: 0 }, { Kind: "text", Language: "", At: 1 }], "what a reply made");
        Verify(Read("""{"artifacts":5}""", Artifacts.Links).Length == 0 && Read("{}", Artifacts.Links).Length == 0, "an older Oracle notes nothing");
        const string id = "0123456789abcdef";
        const string full = """
            {"id":"0123456789abcdef","title":"Plan","kind":"markdown","language":"markdown","versions":3,"history":[{"n":4,"content":"# New","createdAt":"2026-12-25T06:00:00Z","modelName":"Example"},
             {"n":2,"content":"# Old","createdAt":"soon"},{"n":3},{"content":"x"}]}
            """;
        var plan = Read(full, Artifacts.Read);
        Verify(plan is { Title: "Plan", Kind: "markdown", History: [{ Number: 2, Content: "# Old" }, { Number: 4, Content: "# New", Model: "Example" }] } && plan.History[0].At == default, "its versions, oldest first");
        foreach (string bad in new[] { "[]", "{}", """{"id":"x","history":[]}""", """{"id":"0123456789abcdef","history":[]}""", """{"id":"0123456789abcdef","history":[{"n":0,"content":"x"}]}""" })
            await Reject<JsonException>(() => Task.FromResult(Read(bad, Artifacts.Read)), "unreadable " + bad);

        var asked = new List<string>();
        using var api = new OracleChats(new OracleService(19488), new Fake((request, _) =>
        {
            string route = request.RequestUri!.PathAndQuery;
            asked.Add(request.Method + " " + route);
            return Task.FromResult(Reply(route switch
            {
                "/api/ping" => """{"app":"oracle","version":"3.9.0"}""",
                "/api/auth" => """{"authenticated":true,"local":true,"pairingRequired":false}""",
                "/api/artifacts" or "/api/artifacts?chat=00c1c1c1c1c1" or "/api/artifacts?project=00d1d1d1d1d1" => """{"artifacts":[{"id":"0123456789abcdef","title":"Plan","kind":"markdown","versions":3,"chatTitle":"Garden","updatedAt":"2026-12-25T06:00:00Z"},{"id":"no"}]}""",
                "/api/artifacts/" + id => request.Method == HttpMethod.Delete ? """{"ok":true}""" : full,
                _ => throw new Exception("Unexpected " + route)
            }));
        }));
        foreach (var (chat, project, route) in new[] { ("00c1c1c1c1c1", "00d1d1d1d1d1", "?chat=00c1c1c1c1c1"), ("", "00d1d1d1d1d1", "?project=00d1d1d1d1d1"), ("", "", "") })
            Verify(await api.ListArtifacts(chat, project, default) is [{ Id: id, Title: "Plan", Versions: 3, Chat: "Garden" }] && asked[^1] == "GET /api/artifacts" + route, "the list: " + asked[^1]);
        Verify((await api.Artifact(id, default)).History.Length == 2, "one of them");
        await api.DeleteArtifact(id, default);
        Verify(asked[^1] == "DELETE /api/artifacts/" + id, "deleted");
        asked.Clear();
        foreach (string bad in new[] { "", "../chats/c1", "0123456789ABCDEF", "0123456" })
        {
            await Reject<Notice>(() => api.Artifact(bad, default), "only a document");
            await Reject<Notice>(() => api.DeleteArtifact(bad, default), "only a document is deleted");
        }
        Verify(asked.Count == 0, "refused before anything is sent");
        Console.WriteLine("Documents in replies passed.");
    }
}
