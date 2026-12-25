using System.Net;
using System.Text.Json;
using System.Text.Json.Nodes;
using OracleWindows;

static partial class Tests
{
    static async Task OracleChatsChecks()
    {
        const string chat = "1234abcd1234abcd", project = "a100abcd1234abcd";
        const string path = "/api/chats/" + chat;
        const string ping = """{"app":"oracle","version":"3.6.1"}""";
        const string auth = """{"authenticated":true,"local":true,"pairingRequired":false}""";
        const string status = """{"model":{"id":"sample"},"sync":{"state":"off"},"screen":{"enabled":true,"checked":true,"model":"pass","active":false},"reach":{"screens":{},"running":{}}}""";
        var service = new OracleService(19483);
        string Json(object item) => JsonSerializer.Serialize(item);
        string Empty(bool web = false, bool screen = false, string projectId = "") =>
            Json(new { id = chat, messages = Array.Empty<object>(), projectId, tools = new { web, screen } });
        var requests = new List<(string Verb, string Route, string Body)>();
        OracleChats Client(Func<string, string, string, HttpResponseMessage> reply, string login = auth, string current = status) =>
            new(service, new Fake(async (req, ct) =>
            {
                var route = req.RequestUri!.PathAndQuery;
                string body = req.Content == null ? "" : await req.Content.ReadAsStringAsync(ct);
                var verb = req.Method.Method;
                Verify(req.RequestUri.GetLeftPart(UriPartial.Authority) == "http://127.0.0.1:19483" &&
                       req.Headers.GetValues("Origin").Single() == "http://127.0.0.1:19483" &&
                       !req.Headers.Contains("Cookie") && req.Headers.Authorization == null, "trusted local service request");
                Verify(verb == "GET" ? body == "" : req.Content?.Headers.ContentType?.MediaType == "application/json",
                    "same-origin JSON writes only");
                requests.Add((verb, route, body));
                if (verb == "GET") switch (route)
                {
                    case "/api/ping": return Reply(ping);
                    case "/api/auth": return Reply(login);
                    case "/api/status": return Reply(current);
                    case "/api/web/status": return Reply("""{"enabled":true}""");
                }
                return reply(verb, route, body);
            }));
        using (var api = Client((verb, route, body) => throw new Exception("Unexpected service call.")))
        {
            foreach (var invalid in new[] { "x", "../other", "ABCDEF0123456789", chat + "?key", chat + "/send", chat + "\n" })
                await Reject<Notice>(() => api.Chat(invalid, default), "untrusted service path");
            await Reject<Notice>(() => api.CreateChat("/projects/path", default), "untrusted project");
            await Reject<Notice>(() => api.ClearTools(chat + "?other", default), "untrusted permission reset");
            await Reject<Notice>(() => api.CreateProject("", default), "missing name");
            await Reject<Notice>(() => api.UpdateChat(chat, "bad\ntitle", null, default), "invalid title");
            foreach (var bad in new[] { "bad", "../other", "ABCDEF0123456789", project + "\n" })
            {
                await Reject<Notice>(() => api.MoveChat(bad, "", project, default), "invalid move chat");
                await Reject<Notice>(() => api.MoveChat(chat, bad, project, default), "invalid move origin");
                await Reject<Notice>(() => api.MoveChat(chat, "", bad, default), "invalid move destination");
            }
            await Reject<Notice>(() => api.MoveChat(chat, project, project, default), "same project");
            await Reject<Notice>(() => api.MoveChat(chat, "", "", default), "already in General");
            await Reject<Notice>(() => api.Search(new string('x', 201), default), "query limit");
            await Reject<Notice>(() => api.Send(chat, "hello", true, true, null, default), "web cannot drive screen");
            await Reject<Notice>(() => api.Send(chat, "photo", false, false, null, default, "file:///example.jpg"), "local file URI");
            await Reject<Notice>(() => api.Send(chat, "", false, false, null, default), "empty message");
            Verify((await api.Search("", default)).Count == 0 && requests.Count == 0, "invalid service input never leaves client");
        }

        var projectRow = new { id = project, name = "A sample", description = "Notes", chats = 2, files = 1, starred = true };
        var chatRow = new { id = chat, projectId = project, title = "Original", generating = true, updatedAt = "2026-01-01T00:00:00Z" };
        using (var api = Client((verb, route, body) => (verb, route) switch
        {
            ("GET", "/api/chats") => Reply(Json(new[] { chatRow })),
            ("GET", "/api/projects") => Reply(Json(new[] { projectRow })),
            ("GET", "/api/chats/search?q=two%20words%26") => Reply(Json(new[] { new { chatId = chat, snippet = "Omitted" } })),
            ("POST", "/api/projects") => Reply(Json(new { id = project, name = "Test project", files = Array.Empty<object>() })),
            ("POST", "/api/chats") => Reply(Empty(projectId: JsonDocument.Parse(body).RootElement.GetProperty("projectId").GetString()!)),
            ("PATCH", path) => Reply(Json(new { id = chat, title = "Changed", starred = true })),
            ("GET", path) => Reply(Json(new
            {
                id = chat, systemPrompt = "Omitted", projectId = project,
                messages = new object[]
                {
                    new { role = "system", content = "Omitted" },
                    new { role = "user", content = "Question" },
                    new { role = "assistant", modelName = "Example", content = "Answer", reasoning = "Omitted",
                        truncated = true, sources = new[] {
                            new { kind = "web", title = "Example", url = "https://example.org/read?tracking=1#id" },
                            new { kind = "web", title = "Local", url = "file:///sample" } } }
                }
            })),
            _ => throw new Exception("Unexpected route")
        }))
        {
            Verify((await api.Chats(default)).Single() is { Id: chat, ProjectId: project, Updated.Year: 2026, Generating: true }, "service chat metadata");
            Verify((await api.Projects(default)).Single() is { Name: "A sample", Files: 1, Chats: 2, Starred: true }, "project metadata");
            Verify((await api.Search("two words&", default)).SetEquals([chat]), "search escapes terms and returns only ids");
            Verify((await api.CreateProject(" Test project ", default)).Files == 0 &&
                requests.Last().Body == """{"name":"Test project"}""", "minimized project creation");
            foreach (var id in new[] { "", project })
            {
                var created = await api.CreateChat(id, default);
                using var payload = JsonDocument.Parse(requests.Last().Body);
                var tools = payload.RootElement.GetProperty("tools");
                Verify(created.ProjectId == id && !created.Web && !created.Screen &&
                    !tools.GetProperty("web").GetBoolean() && !tools.GetProperty("screen").GetBoolean(), "new service chat keeps tools off");
            }
            await api.UpdateChat(chat, null, true, default);
            Verify(requests.Last().Body == """{"starred":true}""", "pin leaves other settings intact");
            await api.UpdateChat(chat, "Changed", null, default);
            Verify(requests.Last().Body == """{"title":"Changed"}""", "rename leaves pin intact");
            var selected = await api.Chat(chat, default);
            Verify(selected.Turns.Length == 2 && selected.Turns[1] is { Model: "Example", Truncated: true } &&
                !Json(selected).Contains("Omitted") && selected.Turns[1].Sources?.Single().Address == "https://example.org/read",
                "exclude hidden fields and strip citation parameters");
        }
        foreach (var (error, content, notices, ended, shown) in new (string, string, object, string, string[])[]
        {
            ("Oracle can't reach llama.cpp. It may still be starting.", "", Array.Empty<string>(), "Oracle can't reach llama.cpp. It may still be starting.", []),
            ("Interrupted", "Half an answer", new[] { "First." }, "Oracle was closed or restarted while it wrote this reply. Send your message again to go on.", ["First."]),
            ("Stopped", "Half", new[] { "a", "b", "c", "d", "e", "f" }, "You stopped this reply.", ["a", "b", "c", "d", "e"]),
            ("", "Done", new object[] { "No program was run for this reply, although it says so.", 7, "", "bad\u0007", "password = 'abcdefg12'" }, "",
                ["No program was run for this reply, although it says so."]),
            ("line\nbreak", "", "not a list", "Oracle couldn’t finish this reply. Check the selected service model.", [])
        })
            using (var api = Client((verb, route, body) => Reply(Json(new { id = chat, messages = new object[] {
                new { role = "user", content = "Question" }, new { role = "assistant", content, error, notices } } }))))
            {
                var turn = (await api.Chat(chat, default)).Turns[1];
                Verify(turn.Ended == ended && turn.Notes.SequenceEqual(shown) && turn.Text.Length > 0 && !Json(turn).Contains("Ended"),
                    "why a reply ended and the service's own lines: " + error);
            }
        await Decisions();
        async Task Decisions()
        {
            const string ask = "0011223344556677", route = path + "/steps/s1/answer";
            const string python = "total = 2 + 2\nprint(total)";
            const string file = "Notes/todo.txt";
            const string diff = "--- Notes/todo.txt (before)\n+++ Notes/todo.txt (after)\n@@ -1 +1 @@\n-old\n+new";
            JsonObject Code() => new()
            {
                ["id"] = "s1", ["kind"] = "code", ["tool"] = "run_python", ["status"] = "waiting",
                ["ask"] = "Run this program on the PC?", ["askId"] = ask, ["askOnce"] = true,
                ["title"] = "Running a program", ["detail"] = "total = 2 + 2", ["code"] = python
            };
            JsonObject Edit() => new()
            {
                ["id"] = "s1", ["kind"] = "folder", ["tool"] = "edit_file", ["status"] = "waiting",
                ["ask"] = "Change Notes/todo.txt?", ["askId"] = ask, ["detail"] = file, ["diff"] = diff
            };
            string Document(JsonObject step, string message = "a1", bool pending = true,
                string folder = "0123456789ab", bool duplicate = false, bool newer = false)
            {
                var steps = new JsonArray(step.DeepClone());
                if (duplicate) steps.Add(Code());
                var messages = new JsonArray(new JsonObject
                {
                    ["id"] = message, ["role"] = "assistant", ["pending"] = pending, ["steps"] = steps
                });
                if (newer) messages.Add(new JsonObject { ["id"] = "a2", ["role"] = "assistant", ["pending"] = true });
                return Json(new { id = chat, messages, folders = folder == "" ? Array.Empty<string>() : new[] { folder } });
            }
            OracleChats Fixture(string before, string? fresh = null, string login = auth, string state = status,
                Func<HttpResponseMessage>? result = null)
            {
                requests.Clear();
                int reads = 0;
                return Client((verb, url, _) => (verb, url) switch
                {
                    ("GET", path) => Reply(reads++ == 0 ? before : fresh ?? before),
                    ("POST", route) => result?.Invoke() ?? Reply("""{"ok":true}"""),
                    _ => throw new Exception("Unexpected approval route")
                }, login, state);
            }
            async Task Decide(string source, bool allow, bool reply = false)
            {
                using var api = Fixture(source);
                var snapshot = await api.Chat(chat, default);
                Verify(snapshot is { NeedsApproval: true, Approval.CanAllow: true } && snapshot.ToolStatus.Length > 0,
                    "readable pending approval");
                var request = snapshot.Approval!;
                if (request.Kind == "code")
                {
                    Verify(request.Preview == python && !request.CanAllowReply && !Json(snapshot.Turns).Contains("print"),
                        "preserve exact program only in the pending review");
                    await Reject<Notice>(() => api.Answer(request, true, default, true), "no blanket permission for code");
                }
                if (reply)
                {
                    Verify(request.CanAllowReply && request.Preview == diff, "complete local file change");
                    await Reject<Notice>(() => api.Answer(request, false, default, true), "denial cannot permit future steps");
                }
                await api.Answer(request, allow, default, reply);
                string answer = reply ? "allow-all" : allow ? "allow" : "deny";
                Verify(requests[1].Route == "/api/ping" && requests[2].Route == "/api/auth" &&
                    requests[^2] == ("GET", path, "") && requests.Single(r => r.Verb != "GET") ==
                    ("POST", route, Json(new { answer, askId = ask })), "one precise answer after a fresh read");
                await Reject<Notice>(() => api.Answer(request, allow, default, reply), "do not replay a decision");
                Verify(requests.Count(r => r.Verb == "POST") == 1, "repeated clicks never repeat a POST");
            }
            await Decide(Document(Code()), true);
            await Decide(Document(Code()), false);
            foreach (var example in new[] { "print('Done 🎉')", "print('…')", "token = 'a'" })
            {
                var safe = Code(); safe["code"] = example; safe["detail"] = example;
                using var api = Fixture(Document(safe));
                var request = (await api.Chat(chat, default)).Approval!;
                Verify(request.CanAllow && !request.CanAllowReply && request.Preview == example, "readable Unicode or code literal");
                await api.Answer(request, true, default);
            }
            var calendar = Edit();
            calendar["tool"] = "create_event"; calendar["askOnce"] = true;
            calendar["ask"] = "Add this to your calendar?"; calendar["detail"] = "Planning";
            calendar["diff"] = " Planning\n Tomorrow at noon";
            await Decide(Document(calendar), true);
            await Block(Document(calendar), true);
            calendar["askOnce"] = false; await Block(Document(calendar));
            calendar["askOnce"] = true; calendar["diff"] = " Planning\n-no"; await Block(Document(calendar));
            calendar["diff"] = " Planning\u202E";
            using (var api = Fixture(Document(calendar)))
                Verify((await api.Chat(chat, default)).Approval is { CanAllow: true, Kind: "google", Preview: " Planning⟦U+202E⟧", Note.Length: > 0 },
                    "an invisible character of an invitation is written out");
            calendar["diff"] = " Planning" + string.Concat(Enumerable.Repeat("\u200B", 9)); await Block(Document(calendar));
            var future = Code(); future["extraField"] = "do not show";
            using (var api = Fixture(Document(future)))
            {
                var decision = (await api.Chat(chat, default)).Approval!;
                Verify(!decision.CanAllow && decision.Question.Contains("extraField") &&
                    !decision.Question.Contains("do not show"), "unknown field name only");
            }
            await Block(Document(future));
            // Service 3.7: why Auto asks. The reason is shown and changes nothing about the decision.
            var asked = Code(); asked["autoWhy"] = "it runs a program"; asked["auto"] = false;
            using (var api = Fixture(Document(asked)))
                Verify((await api.Chat(chat, default)).Approval is { CanAllow: true, Why: "it runs a program" }, "Auto's reason");
            await Decide(Document(asked), true);
            asked["autoWhy"] = "hidden \u202E text";
            using (var api = Fixture(Document(asked)))
                Verify((await api.Chat(chat, default)).Approval is { CanAllow: true, Why: "hidden ⟦U+202E⟧ text" }, "a reason never hides a program");
            asked["autoWhy"] = 7; await Block(Document(asked));
            // Service 3.7: commands. The question names the computer and the folder.
            JsonObject Command(string question, string tool = "run_command")
            {
                var step = Code();
                step["tool"] = tool; step["ask"] = question; step["title"] = "Running a command";
                return step;
            }
            foreach (var question in new[] { @"Run this command on my-pc, in C:\Work\Notes?",
                "Start this program on Mac mini, in /Users/alex/Notes, and keep it running?" })
                await Decide(Document(Command(question)), true);
            await Decide(Document(Command("Stop this program on Mac mini, in /Users/alex/Notes?", "running_programs")), false);
            foreach (var step in new[]
            {
                Command("Run this command?"), Command("Run this command on my-pc?"),
                Command("Stop this program on my-pc, in C:\\Work?"), Command("Run this command on my-pc, in C:\\Work?", "running_programs"),
                Command("Run this command on my-pc, in C:\\Work?", "run_python"), Command("Run this command on my-pc, in C:\\Work?\nReally")
            }) await Block(Document(step));
            var unseen = Command("Run this command on my-pc, in C:\\Work?"); unseen["code"] = "echo a\u202Eb";
            using (var api = Fixture(Document(unseen)))
                Verify((await api.Chat(chat, default)).Approval is { CanAllow: true, Preview: "echo a⟦U+202E⟧b", Uncovered: "" }, "reading order cannot be faked");
            await Readable();
            unseen["code"] = "echo a"; unseen["askOnce"] = false; await Block(Document(unseen));
            await Decide(Document(Edit()), true, true);
            var write = Edit();
            write["tool"] = "write_file"; write["ask"] = $"Replace all the text of {file}?"; write["askOnce"] = false;
            await Decide(Document(write), true, true);

            async Task Block(string source, bool onceAllowed = false)
            {
                using var api = Fixture(source);
                var snapshot = await api.Chat(chat, default);
                Verify(snapshot.NeedsApproval && snapshot.Approval?.CanAllowReply != true, "withhold reply-wide action");
                if (snapshot.Approval is not { } request) return;
                Verify(request.CanAllow == onceAllowed, "limit approval to fully described actions");
                await Reject<Notice>(() => api.Answer(request, true, default, true), "not eligible for this reply");
                if (!onceAllowed)
                {
                    Verify(request.Preview == "" && request.Detail == "", "unverified text stays hidden");
                    await Reject<Notice>(() => api.Answer(request, true, default), "unverified action");
                }
                Verify(requests.All(r => r.Verb == "GET"), "ineligible permission never leaves the app");
                await api.Answer(request, false, default);
                Verify(requests.Last().Body == Json(new { answer = "deny", askId = ask }), "safe one-step denial");
            }
            // A question is never a dead end because of one word: the part is covered, the rest is read.
            async Task Readable()
            {
                string word = "Bearer " + "not-real", value = new string('Q', 30) + "7", spaced = "one two; three 4";
                foreach (var (source, shown, uncover) in new[]
                {
                    ($"headers = {{'Authorization': '{word}'}}\nprint(headers)", "headers = {'Authorization': 'Bearer [covered]'}\nprint(headers)", false),
                    ($"api_key = '{value}'\nprint(1)", "api_key = '[covered]'\nprint(1)", false),
                    ($"password = \"{spaced}\"\nprint(2)", "password = \"[covered]\"\nprint(2)", true),
                    ("# -----BEGIN " + "PRIVATE KEY-----\nimport shutil\nshutil.rmtree('x')", "# [covered]", true),
                    ("print('✔️ 👩‍💻 1️⃣')", "print('✔️ 👩‍💻 1️⃣')", false),
                    ("print(1)\r\nprint(2)", "print(1)\r\nprint(2)", false),
                    ("print('a\u200bb')", "print('a⟦U+200B⟧b')", false),
                    ("x = 1 \ufe0f", "x = 1 ⟦U+FE0F⟧", false),
                    ("password =", "password =", false)
                })
                {
                    var step = Code(); step["code"] = source;
                    using var api = Fixture(Document(step));
                    var request = (await api.Chat(chat, default)).Approval!;
                    Verify(request.CanAllow && !request.CanAllowReply && request.Preview == shown &&
                        (request.Uncovered == source) == uncover && (uncover || request.Uncovered == ""), "covered request: " + shown);
                    Verify(!request.Preview.Contains(value) && !request.Note.Contains(value) && !request.ToString().Contains("print") &&
                        (request.Note != "") == (shown.Contains("[covered]") || shown.Contains('⟦')), "say what is covered, never the value");
                    await api.Answer(request, true, default);
                    Verify(requests.Last().Body == Json(new { answer = "allow", askId = ask }), "a yes for exactly this request");
                }
                var changedValue = Code(); changedValue["code"] = $"api_key = '{value}'";
                var otherValue = Code(); otherValue["code"] = $"api_key = '{value}8'";
                using var stale = Fixture(Document(changedValue), Document(otherValue));
                var seen = (await stale.Chat(chat, default)).Approval!;
                await Reject<Notice>(() => stale.Answer(seen, true, default), "a covered value that changed is a new request");
                foreach (var (name, value2, reason) in new[] { ("code", new string('x', 10001), "10,001 characters"),
                    ("code", string.Concat(Enumerable.Repeat("x\n", 300)), "301 lines"), ("code", "a" + new string('\u2063', 40), "40 invisible") })
                {
                    var step = Code(); step[name] = value2;
                    using var api = Fixture(Document(step));
                    Verify((await api.Chat(chat, default)).Approval is { CanAllow: false } request && request.Question.Contains(reason), "a plain reason: " + reason);
                }
            }
            await Block(Document(Code(), duplicate: true));
            await Block(Document(Code(), message: "../a1"));
            foreach (var (name, value) in new[] { ("id", "s1/answer"), ("askId", ""), ("askId", "bad"),
                ("tool", "unrecognized"), ("code", ""), ("code", "print(1)" + new string('\u200b', 9)), ("code", new string('x', 10001)),
                ("code", string.Concat(Enumerable.Repeat("x\n", 300))), ("detail", "password = 'one two 3'"),
                ("ask", "Wrong question"), ("kind", "screen") })
            {
                var step = Code(); step[name] = value;
                await Block(Document(step));
            }
            var incomplete = Code(); incomplete.Remove("askOnce"); await Block(Document(incomplete));
            var shortPath = Edit(); shortPath["detail"] = "todo.txt";
            await Decide(Document(shortPath), true, true);
            var windowsPath = Edit(); windowsPath["detail"] = @"Notes\todo.txt";
            await Decide(Document(windowsPath), true, true);
            await Block(Document(shortPath, folder: ""));
            var multipleRoots = JsonNode.Parse(Document(shortPath))!.AsObject();
            multipleRoots["folders"]!.AsArray().Add("123456789abc");
            await Block(multipleRoots.ToJsonString());
            var inProject = JsonNode.Parse(Document(shortPath))!.AsObject();
            inProject["projectId"] = project;
            await Block(inProject.ToJsonString());
            foreach (string ambiguous in new[] { "", "../todo.txt", "wrong.txt", "Notes//todo.txt", "/todo.txt",
                @"C:\Notes\todo.txt", @"\Notes\todo.txt", "./todo.txt", "todo.txt ", "sub/todo.txt" })
            {
                var unsafePath = Edit(); unsafePath["detail"] = ambiguous;
                await Block(Document(unsafePath));
            }
            var wrongQuestion = Edit(); wrongQuestion["detail"] = "todo.txt"; wrongQuestion["ask"] = "Change Other/todo.txt?";
            await Block(Document(wrongQuestion));
            var hidden = Edit(); hidden["diff"] = diff + new string('x', 495) + "…"; await Block(Document(hidden));
            hidden["diff"] = diff + "\n… 12 more lines"; await Block(Document(hidden));
            hidden["diff"] = diff + " and so on…"; await Decide(Document(Edit()), true, true);
            using (var api = Fixture(Document(hidden)))
                Verify((await api.Chat(chat, default)).Approval is { CanAllow: true, Preview: var whole } && whole.EndsWith("so on…"),
                    "an ellipsis in a file is ordinary text");
            hidden["diff"] = diff.Replace("+new", ""); await Block(Document(hidden));
            hidden["diff"] = diff.Replace("todo", "other"); await Block(Document(hidden));
            var once = Edit(); once["askOnce"] = true; await Block(Document(once), true);
            var google = Edit(); google["tool"] = "google_drive"; await Block(Document(google));
            var remove = Edit(); remove["tool"] = "delete_file"; remove.Remove("diff");
            remove["ask"] = $"Delete {file} (30 B)?"; await Block(Document(remove), true);
            var move = Edit(); move["tool"] = "move_file"; move.Remove("diff");
            move["detail"] = $"{file} → Notes/done.txt"; move["ask"] = $"Move {file} to Notes/done.txt?";
            await Block(Document(move), true);
            await Block(Document(Edit(), folder: ""), true);
            await Block(Document(Edit(), folder: "00112233445566778899aabbccddeeff.0123456789ab"), true);
            foreach (string old in new[] { Document(Code(), pending: false), Document(Code(), newer: true) })
            {
                using var api = Fixture(old);
                Verify((await api.Chat(chat, default)).Approval == null, "ignore old assistant requests");
            }
            var running = Code(); running["status"] = "running";
            using (var api = Fixture(Document(running)))
            {
                var working = await api.Chat(chat, default);
                Verify(!working.NeedsApproval && working.ToolStatus.Contains("program") && !working.ToolStatus.Contains("total"),
                    "plain tool progress has no code or step details");
            }

            var changed = Code(); changed["code"] = python + "\nprint(9)";
            var newId = Code(); newId["askId"] = "abcdef0123456789";
            foreach (string newer in new[] { Document(changed), Document(newId), Document(Code(), message: "a2"),
                Document(Code(), pending: false), Document(Code(), duplicate: true) })
            {
                using var api = Fixture(Document(Code()), newer);
                var request = (await api.Chat(chat, default)).Approval!;
                await Reject<Notice>(() => api.Answer(request, true, default), "stale request");
                Verify(requests.All(r => r.Verb == "GET"), "stale decision is read-only");
            }
            foreach (var (login, state, fresh) in new[]
            {
                (auth.Replace("true", "false"), status, Document(Edit())),
                (auth, status.Replace("\"off\"", "\"linked\""), Document(Edit())),
                (auth, status, Document(Edit(), folder: "9876543210ab"))
            })
            {
                using var api = Fixture(Document(Edit()), fresh, login, state);
                var request = (await api.Chat(chat, default)).Approval!;
                await Reject<Notice>(() => api.Answer(request, true, default, true), "unsafe reply-wide access");
                Verify(requests.All(r => r.Verb == "GET"), "no permission after scope or access changes");
            }
            Func<HttpResponseMessage>[] failures =
            [
                () => Reply("""{"ok":false}"""),
                () => new HttpResponseMessage(HttpStatusCode.Conflict),
                () => throw new HttpRequestException()
            ];
            foreach (var response in failures)
            {
                using var api = Fixture(Document(Code()), result: response);
                var request = (await api.Chat(chat, default)).Approval!;
                await Reject<Notice>(() => api.Answer(request, true, default), "decision not confirmed");
                await Reject<Notice>(() => api.Answer(request, true, default), "do not retry uncertain decision");
                Verify(requests.Count(r => r.Verb == "POST") == 1, "uncertain approval never replays");
            }
        }
        await ProjectMoves();
        async Task ProjectMoves()
        {
            const string other = "bcde0123456789ab";
            string ChatDocument(string location, Action<JsonObject>? change = null)
            {
                var data = JsonNode.Parse(Json(new
                {
                    id = chat, title = "Original", starred = true, updatedAt = "2026-01-01T00:00:00Z",
                    messages = new[] { new { id = "m1", role = "user", content = "Keep this message" } }
                }))!.AsObject();
                if (location != "") data["projectId"] = location; // Server omits it for General.
                change?.Invoke(data);
                return data.ToJsonString();
            }
            string available = Json(new[] { projectRow });
            OracleChats Fixture(string before, Func<HttpResponseMessage> after, string? projects = null,
                string local = auth, string screen = status)
            {
                requests.Clear();
                return Client((verb, route, _) => (verb, route) switch
                {
                    ("GET", "/api/projects") => Reply(projects ?? available),
                    ("GET", path) => Reply(before),
                    ("PATCH", path) => after(),
                    _ => throw new Exception("Unexpected project move request")
                }, local, screen);
            }

            foreach (var (from, to) in new[] { ("", project), (other, project), (project, "") })
            {
                using var api = Fixture(ChatDocument(from), () => Reply(ChatDocument(to)));
                var moved = await api.MoveChat(chat, from, to, default);
                Verify(moved.Id == chat && moved.ProjectId == to && moved.Title == "Original" &&
                    moved.Turns.Single().Text == "Keep this message", "confirmed move preserves the conversation");
                Verify(requests[0] == ("GET", "/api/ping", "") && requests[1] == ("GET", "/api/auth", "") &&
                    requests.Any(r => r.Route == "/api/projects") == (to != "") &&
                    requests[^2] == ("GET", path, "") && requests.Single(r => r.Verb != "GET") ==
                    ("PATCH", path, Json(new { projectId = to })), "one membership change after final origin check");
            }

            async Task Refuse(string reason, string? before = null, string? projects = null,
                string local = auth, string screen = status)
            {
                using var api = Fixture(before ?? ChatDocument(""), () => throw new Exception("Unexpected move"),
                    projects, local, screen);
                await Reject<Notice>(() => api.MoveChat(chat, "", project, default), reason);
                Verify(requests.All(r => r.Verb == "GET"), "read-only refusal: " + reason);
            }
            await Refuse("local access denied", local: """{"authenticated":true,"local":false,"pairingRequired":false}""");
            Verify(requests.Count == 2, "access checked before looking up projects or chats");
            await Refuse("destination disappeared", projects: "[]");
            await Refuse("ambiguous destination", projects: Json(new[] { projectRow, projectRow }));
            await Refuse("stale origin", ChatDocument(other));
            await Refuse("wrong chat", ChatDocument("", row => row["id"] = other));
            await Refuse("malformed origin", ChatDocument("", row => row["projectId"] = null));
            await Refuse("reply running", ChatDocument("", row => row["generating"] = true));
            await Refuse("message pending", ChatDocument("", row => row["messages"]![0]!["pending"] = true));
            await Refuse("queued message", ChatDocument("", row => row["queue"] = new JsonArray(new JsonObject())));
            await Refuse("workspace access", ChatDocument("", row => row["folders"] = new JsonArray("folder")));
            await Refuse("thread metadata", ChatDocument("", row => row["thread"] = new JsonObject()));
            foreach (string kind in new[] { "thread", "project-chat", "future-kind" })
                await Refuse("special conversation " + kind, ChatDocument("", row => row["kind"] = kind));
            foreach (string tool in new[] { "web", "screen" })
                await Refuse("armed " + tool, ChatDocument("", row => row["tools"] = new JsonObject { [tool] = true }));
            await Refuse("active screen", screen: status.Replace("\"active\":false", "\"active\":true"));
            foreach (string field in new[] { "screens", "running" })
                await Refuse("remote screen " + field, screen: status.Replace($"\"{field}\":{{}}",
                    $"\"{field}\":{{\"{chat}\":true}}"));

            Func<HttpResponseMessage>[] failures =
            [
                () => Reply(ChatDocument(other)),
                () => Reply(ChatDocument(project, row => row["id"] = other)),
                () => Reply(ChatDocument(project, row => row["messages"] = new JsonArray())),
                () => Reply(ChatDocument(project, row => row["generating"] = true)),
                () => Reply("""{"ok":true}"""),
                () => new HttpResponseMessage(HttpStatusCode.Conflict),
                () => throw new HttpRequestException()
            ];
            foreach (var response in failures)
            {
                using var api = Fixture(ChatDocument(""), response);
                await Reject<Notice>(() => api.MoveChat(chat, "", project, default), "unconfirmed move");
                Verify(requests.Count(r => r.Verb != "GET") == 1, "never retry or undo an uncertain move");
            }
            using (var api = Fixture(ChatDocument(project), () => Reply(ChatDocument("", row => row["projectId"] = null))))
                await Reject<Notice>(() => api.MoveChat(chat, project, "", default), "null is not General");

            // Hold the first request open while a second action targets the same chat.
            int calls = 0;
            using var held = new OracleChats(service, new Fake(async (_, token) =>
            {
                if (++calls != 1) throw new Exception("Overlapping request escaped the chat guard");
                await Task.Delay(Timeout.Infinite, token);
                throw new Exception("Expected cancellation");
            }));
            var moving = held.MoveChat(chat, "", project, default);
            await Reject<Notice>(() => held.MoveChat(chat, "", other, default), "overlapping moves");
            await Reject<Notice>(() => held.Send(chat, "Question", false, false, null, default), "send during move");
            await held.Stop(chat, default);
            await Reject<OperationCanceledException>(() => moving.WaitAsync(TimeSpan.FromSeconds(5)), "stop cancels local move");
            Verify(calls == 1, "cancelling a move never sends a remote stop");
        }
        const string ack = """{"message":{"role":"user","id":"user01","content":"Question"},"assistantId":"reply01"}""";
        string ReplyChat(bool pending, string assistant = "reply01") => Json(new
        {
            id = chat, generating = pending, messages = new object[] {
                new { role = "user", id = "user01", content = "Question" },
                new { role = "assistant", id = assistant, content = pending ? "Draft" : "Done", pending } }
        });
        await ReopenedStops();
        async Task ReopenedStops()
        {
            OracleChats Reopened(string snapshot, bool accepted = true, string login = auth)
            {
                requests.Clear();
                return Client((verb, url, _) => (verb, url) switch
                {
                    ("GET", path) => Reply(snapshot),
                    ("POST", path + "/stop") => Reply(Json(new { ok = accepted })),
                    _ => throw new Exception("Unexpected reopened Stop request")
                }, login);
            }

            using (var api = Reopened(ReplyChat(true)))
            {
                foreach (string invalid in new[] { "", "../reply", "reply01\n", new string('x', 65) })
                    await Reject<Notice>(() => api.Stop(chat, default, invalid), "invalid Stop target");
                Verify(requests.Count == 0, "invalid IDs never fall back to an unguarded Stop");
                var pending = await api.Chat(chat, default);
                Verify(pending.PendingMessageId == "reply01", "capture the latest pending assistant ID");
                requests.Clear();
                await api.Stop(chat, default, pending.PendingMessageId);
                Verify(requests.SequenceEqual(new[]
                {
                    ("GET", "/api/ping", ""), ("GET", "/api/auth", ""), ("GET", path, ""),
                    ("POST", path + "/stop", "{}")
                }), "confirm local access and the exact pending reply immediately before Stop");
            }

            string Snapshot(params object[] messages) => Json(new { id = chat, messages });
            var reply = new { role = "assistant", id = "reply01", pending = true };
            foreach (string invalid in new[]
            {
                ReplyChat(false), ReplyChat(true, "reply01/other"), ReplyChat(true, ""),
                ReplyChat(true, new string('x', 65)), ReplyChat(true, "user01"),
                Snapshot(new { role = "assistant", pending = true }),
                Snapshot(new { role = "assistant", id = 2, pending = true }),
                Snapshot(new { role = "user", id = "reply01", pending = true }),
                Snapshot(new { role = "assistant", id = "older", pending = true }, reply),
                Snapshot(new { role = "assistant", id = "reply01", pending = false }, reply),
                Snapshot(reply, new { role = "user", id = "next" }),
                Snapshot(reply, new { role = "assistant", id = "newer", pending = false }),
                Json(new { id = chat, generating = false, messages = new[] { reply } })
            })
            {
                using var api = Reopened(invalid);
                Verify((await api.Chat(chat, default)).PendingMessageId == "", "no ambiguous pending message identity");
                await Reject<Notice>(() => api.Stop(chat, default, "reply01"), "no pending target");
                Verify(requests.All(r => r.Verb == "GET"), "invalid pending state never stops a reply");
            }

            using (var api = Reopened(ReplyChat(true, "next-reply")))
            {
                Verify((await api.Chat(chat, default)).PendingMessageId == "next-reply", "new reply replaces previous ID");
                await Reject<Notice>(() => api.Stop(chat, default, "reply01"), "the old reply was replaced");
                Verify(requests.All(r => r.Verb == "GET"), "a replacement reply is left alone");
            }
            using (var api = Reopened(ReplyChat(true), login: auth.Replace("true", "false")))
            {
                await Reject<Notice>(() => api.Stop(chat, default, "reply01"), "no local permission to stop");
                Verify(requests.Count == 2 && requests.All(r => r.Verb == "GET"), "authorization before Stop or history read");
            }
            using (var api = Reopened(ReplyChat(true), accepted: false))
            {
                await Reject<Notice>(() => api.Stop(chat, default, "reply01"), "unconfirmed Stop");
                Verify(requests.Count(r => r.Verb == "POST") == 1, "no retry of a refused Stop");
            }
        }
        int polls = 0;
        requests.Clear();
        using (var api = Client((verb, route, body) => (verb, route) switch
        {
            ("GET", path) => Reply(++polls <= 2 ? Empty() : ReplyChat(polls == 3)),
            ("POST", path + "/send") => Reply(ack),
            ("POST", path + "/stop") => Reply("""{"ok":true}"""),
            _ => throw new Exception("Unplanned route")
        }))
        {
            var changes = new List<OracleChat>();
            var result = await api.Send(chat, "Question", false, false, changes.Add, default);
            Verify(!result.Pending && changes.Count == 3 && changes[1].Turns.Last().Text == "Draft" &&
                result.Turns.Last().Text == "Done" && changes.All(x => x.Id == chat), "follow exact reply through completion");
            Verify(changes.Select(c => c.PendingMessageId).SequenceEqual(new[] { "reply01", "reply01", "" }),
                "receipt and first poll identify the same pending reply, completion clears it");
            Verify(requests.Single(x => x.Verb == "POST") == ("POST", path + "/send", """{"content":"Question"}"""),
                "one send, no hidden model selection, history or tools");
            await api.Stop(chat, default);
            Verify(requests.Last() == ("POST", path + "/stop", "{}"), "stop exact conversation");
        }
        // A message waited, so another reply has begun when this one is complete.
        bool sentOne = false;
        using (var api = Client((verb, route, _) => (verb, route) switch
        {
            ("GET", path) => Reply(!sentOne ? Empty() : Json(new
            {
                id = chat, generating = true, messages = new object[] {
                    new { role = "user", id = "user01", content = "Question" }, new { role = "assistant", id = "reply01", content = "Done" },
                    new { role = "user", id = "user02", content = "From the phone" }, new { role = "assistant", id = "reply02", content = "", pending = true } }
            })),
            ("POST", path + "/send") => (sentOne = true) ? Reply(ack) : throw new Exception("Unplanned"),
            _ => throw new Exception("Unplanned route")
        }))
        {
            var changes = new List<OracleChat>();
            var result = await api.Send(chat, "Question", false, false, changes.Add, default);
            Verify(changes[0].Reply == null && !result.Pending && result.Reply is { Text: "Done" } && result.Turns.Last() is { InProgress: true, Text: "" }, "the reply to this message, not the one that has begun after it");
            Verify((await api.Chat(chat, default)).Reply is { InProgress: true }, "a chat that is only shown: its last reply");
        }
        foreach (bool screen in new[] { true, false })
        {
            int sends = 0, patches = 0;
            using var api = Client((verb, route, body) => (verb, route) switch
            {
                ("GET", path) => Reply(sends == 1 ? ReplyChat(false) : patches == 0 ? Empty() : Empty(!screen, screen)),
                ("PATCH", path) => Reply(++patches == 1 ? Empty(!screen, screen) : Empty()),
                ("POST", path + "/send") => Reply(++sends == 1 ? ack : throw new Exception("Repeated send")),
                _ => throw new Exception("Unexpected action")
            });
            requests.Clear();
            int checks = 0;
            Task VerifyDestination(CancellationToken token)
            {
                Verify(token.CanBeCanceled && requests.Count(x => x.Verb == "GET" && x.Route == path) == 2 &&
                    requests.Last() == ("GET", path, "") && patches == 1 && sends == 0,
                    "recheck the selected destination after reading the armed chat, before submission");
                checks++;
                return Task.CompletedTask;
            }
            var finished = await api.Send(chat, "Question", !screen, screen, null, default, null, "sample", VerifyDestination);
            Verify(checks == 1, "verify the confirmed destination exactly once");
            Verify(requests.First(x => x.Verb == "PATCH").Body == Json(new { tools = new { web = !screen, screen } }),
                "only explicitly selected tools");
            Verify(patches == 2 && !finished.Screen && !finished.Web && requests.Last().Verb == "PATCH" &&
                requests.Last().Body == (screen ? """{"tools":{"screen":false}}""" : """{"tools":{"web":false}}"""),
                "release the selected tool after this reply");
        }
        {
            int reads = 0, patches = 0, checks = 0;
            using var api = Client((verb, route, _) => (verb, route) switch
            {
                ("GET", path) => Reply(Empty(screen: ++reads > 1)),
                ("PATCH", path) => Reply(Empty(screen: ++patches == 1)),
                _ => throw new Exception("Submitted after a destination change")
            });
            await Reject<Notice>(() => api.Send(chat, "Question", false, true, null, default, null, "sample", _ =>
            {
                checks++;
                Verify(reads == 2 && patches == 1, "last destination check follows the final chat read");
                throw new Notice("Destination changed");
            }), "changed destination despite unchanged model id");
            Verify(checks == 1 && patches == 2 && requests.Last().Body == """{"tools":{"screen":false}}""",
                "release screen permission without submitting to the changed destination");
        }
        foreach (string bad in new[]
        {
            Json(new { id = chat, messages = Array.Empty<object>(), folders = new[] { "work" }, tools = new { screen = true } }),
            Json(new { id = chat, messages = Array.Empty<object>(), queue = new[] { new { id = "waiting" } }, tools = new { screen = true } }),
            Json(new { id = chat, messages = Array.Empty<object>(), generating = true, tools = new { screen = true } }),
            Json(new { id = chat, messages = new[] { new { role = "assistant", pending = true } }, tools = new { screen = true } }),
            Json(new { id = chat, messages = Array.Empty<object>(), updatedAt = "2026-03-08T10:00:00Z", tools = new { screen = true } }),
            Empty(screen: true, projectId: project),
            Empty(web: true)
        })
        {
            foreach (bool changeDuringPatch in new[] { true, false })
            {
                int patches = 0;
                using var api = Client((verb, route, _) => (verb, route) switch
                {
                    ("GET", path) => Reply(patches == 0 ? Empty() : bad),
                    ("PATCH", path) => Reply(++patches == 2 ? Empty() : changeDuringPatch ? bad : Empty(screen: true)),
                    _ => throw new Exception("Sent to a chat after its state changed")
                });
                await Reject<Notice>(() => api.Send(chat, "Question", false, true, null, default), "changed before submission");
                Verify(patches == 2, "one tool change and one cleanup on a stale chat");
            }
        }
        foreach (var blocked in new[]
        {
            Json(new { id = chat, messages = Array.Empty<object>(), queue = new[] { new { id = "waiting" } } }),
            Json(new { id = chat, messages = Array.Empty<object>(), kind = "thread" }),
            ReplyChat(true)
        })
        {
            using var api = Client((verb, route, _) => verb == "GET" && route == path
                ? Reply(blocked) : throw new Exception("Armed a busy or autonomous chat"));
            await Reject<Notice>(() => api.Send(chat, "Question", false, true, null, default), "unsafe screen context");
        }
        string folderChat = Json(new { id = chat, messages = Array.Empty<object>(), folders = new[] { "work" } });
        using (var api = Client((verb, route, _) => verb == "GET" && route == path
            ? Reply(folderChat) : throw new Exception("Armed a folder chat")))
        {
            Verify((await api.Chat(chat, default)) is { Id: chat, Folders: 1 }, "folder chats are readable");
            await Reject<Notice>(() => api.Send(chat, "Question", false, true, null, default), "no screen control beside folders");
        }
        foreach (bool ownReply in new[] { false, true })
        {
            int reads = 0, stops = 0;
            using var api = Client((verb, route, _) => (verb, route) switch
            {
                ("GET", path) => Reply(++reads switch
                {
                    <= 2 => Empty(),
                    3 => ReplyChat(true),
                    4 => ReplyChat(true, ownReply ? "reply01" : "other"),
                    _ => ReplyChat(false)
                }),
                ("POST", path + "/send") => Reply(ack),
                ("POST", path + "/stop") => Reply(++stops == 1 ? """{"ok":true}""" : throw new Exception("Repeated stop")),
                _ => throw new Exception("Unexpected stop route")
            });
            Task? stop = null;
            await api.Send(chat, "Question", false, false, snapshot =>
            {
                if (snapshot.Pending && snapshot.Turns.Last().Text == "Draft")
                    stop ??= api.Stop(chat, default);
            }, default);
            await (stop ?? throw new Exception("Expected a pending reply."));
            Verify(stops == (ownReply ? 1 : 0), "stop only the pending assistant from the acknowledged send");
        }
        using (var api = Client((verb, route, _) => verb == "PATCH" && route == path
                   ? Reply(Empty()) : throw new Exception("Unexpected permission request")))
        {
            await api.ClearTools(chat, default);
            Verify(requests.Last().Body == """{"tools":{"web":false,"screen":false}}""", "only the two chat switches reset");
        }
        using (var api = Client((_, _, _) => throw new Exception("Unauthorized permission reset"),
            """{"authenticated":true,"local":false,"pairingRequired":false}"""))
            await Reject<Notice>(() => api.ClearTools(chat, default), "requires local trust to reset permissions");
        foreach (var result in new[] { 200, 409, 423 })
        {
            int attempts = 0;
            using var api = Client((_, _, _) =>
            {
                attempts++;
                return result == 200 ? Reply(Empty(screen: true)) : new HttpResponseMessage((HttpStatusCode)result);
            });
            await Reject<Notice>(() => api.ClearTools(chat, default), "permission reset not verified");
            Verify(attempts == 1, "never retry a permission reset");
        }
        foreach (bool interrupted in new[] { true, false })
        foreach (bool screen in new[] { true, false })
        {
            int patches = 0, sends = 0;
            var changes = new List<OracleChat>();
            using var api = Client((verb, route, body) => (verb, route) switch
            {
                ("GET", path) => Reply(sends == 1 ? ReplyChat(false) : patches == 0 ? Empty() : Empty(!screen, screen)),
                ("PATCH", path) => ++patches == 1 ? Reply(Empty(!screen, screen)) : new HttpResponseMessage((HttpStatusCode)423),
                ("POST", path + "/send") => ++sends == 1 && interrupted ? new HttpResponseMessage(HttpStatusCode.Conflict) : Reply(ack),
                _ => throw new Exception("Unexpected action")
            });
            try
            {
                await api.Send(chat, "Question", !screen, screen, changes.Add, default);
                throw new Exception("Expected the switch-off warning.");
            }
            catch (Notice ex)
            {
                Verify(ex.Message.Contains("permissions") && sends == 1 && patches == 2,
                    "warn when release fails after a successful or interrupted send");
                Verify(interrupted ? changes.Count == 0 :
                    changes.Count == 2 && changes[0].Pending && !changes[1].Pending &&
                    changes[1].Turns.Last().Text == "Done" && changes[1].Status == ex.Message &&
                    changes[1].Screen == screen && changes[1].Web == !screen,
                    "preserve a completed answer and its permission warning without inventing an answer after rejection");
            }
        }
        int photoSends = 0;
        using (var api = Client((verb, route, body) => (verb, route) switch
        {
            ("GET", path) => Reply(photoSends == 0 ? Empty() : ReplyChat(false)),
            ("POST", path + "/send") => Reply(++photoSends == 1 ? ack : throw new Exception("Repeated attachment")),
            _ => throw new Exception("Unexpected photo request")
        }))
        {
            string jpeg = Privacy.ImagePrefix + "/9j/AAAAAA==";
            await Reject<Notice>(() => api.Send(chat, "Question", true, false, null, default, jpeg), "photos exclude web");
            await Reject<Notice>(() => api.Send(chat, "Question", false, false, null, default, jpeg, "old"), "stale model");
            await api.Send(chat, "Question", false, false, null, default, jpeg, "sample");
            var upload = requests.Last(req => req.Route == path + "/send");
            using var json = JsonDocument.Parse(upload.Body);
            Verify(json.RootElement.GetProperty("images")[0].GetString() == jpeg && photoSends == 1,
                "only the chosen photo is sent to this chat");
        }

        int sent = 0;
        using (var api = Client((verb, route, body) => verb == "GET" ? Reply(sent == 0 ? Empty() : ReplyChat(false, "wrong"))
            : Reply(++sent == 1 ? ack : throw new Exception("Duplicate message"))))
        {
            await Reject<Notice>(() => api.Send(chat, "Question", false, false, null, default), "unrelated reply rejected");
            Verify(sent == 1, "no automatic retry on uncertain outcome");
        }
        using (var api = Client((_, _, _) => throw new Exception("Access denied"), """{"authenticated":false,"local":true,"pairingRequired":true}"""))
            await Reject<Notice>(() => api.CreateChat("", default), "pairing settings honored");
        using (var api = Client((verb, route, _) => verb == "GET" && route == path ? Reply(Empty()) : throw new Exception("Remote action"),
            current: Json(new { reach = new { screens = new Dictionary<string, string> { [chat] = "other" }, running = new { } } })))
            await Reject<Notice>(() => api.Send(chat, "Question", false, false, null, default), "remote screen cannot inherit a send");
        foreach (string invalid in new[] { "{}", "[]", "not json", """{"id":"1234abcd1234abcd","id":"0000000000000001","messages":[]}""",
            """{"id":"0000000000000001","messages":[]}""" })
        {
            using var api = Client((_, _, _) => Reply(invalid));
            await Reject<Notice>(() => api.Chat(chat, default), "malformed or mismatched service chat");
        }
        foreach (int code in new[] { 302, 401, 403, 409, 423, 503 })
        {
            using var api = Client((_, _, _) => new HttpResponseMessage((HttpStatusCode)code));
            await Reject<Notice>(() => api.Chat(chat, default), "service failure " + code);
        }
        using var stalled = new OracleChats(service, new Fake(async (_, token) =>
        {
            await Task.Delay(Timeout.InfiniteTimeSpan, token);
            throw new Exception("Request never cancelled.");
        }));
        var waiting = stalled.Chats(default);
        stalled.Dispose();
        await Reject<OperationCanceledException>(() => waiting.WaitAsync(TimeSpan.FromSeconds(2)), "closing cancels pending reads");
    }
}
