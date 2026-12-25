using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    // The Windows app's own service client, driven line by line by test_together.py against real
    // temporary Oracle services. One command per line: a JSON array. One JSON answer per line.
    static async Task Together(int port)
    {
        if (!Console.IsInputRedirected || port == OracleService.DefaultPort)
            throw new InvalidOperationException("Use the isolated service test.");
        var service = new OracleService(port);
        using var chats = new OracleChats(service);
        using var tools = new ServiceToolsApi(service);
        using var limit = new CancellationTokenSource(TimeSpan.FromSeconds(120));
        var token = limit.Token;
        Task<OracleChat>? sending = null;
        var previews = new List<string>();

        async Task<object?> Do(string[] line)
        {
            string id = line.Length > 1 ? line[1] : "";
            switch (line[0])
            {
                case "probe": return await service.Probe(token);
                case "titles": return (await chats.Chats(token)).Select(c => c.Title).ToArray();
                case "create": return (await chats.CreateChat("", line[1..], token)).Id;
                case "folders": return (await chats.SharedFolders(token)).Select(f => new { f.Id, f.Name, f.Edit, f.Machine }).ToArray();
                case "chat-folders": return await chats.ChatFolders(id, token);
                case "set-folders": return (await chats.SetFolders(id, await chats.ChatFolders(id, token), line[2..], token)).Folders;
                case "add-folder":
                    using (var links = new MachineLinks(service)) return await links.AddFolder(id, line[2] == "edit", true, token) is { Shared: true } added ? added.Added : "";
                case "think": return await chats.SetEffort(id, line[2], token);
                case "undo":
                    await chats.Undo((await chats.Chat(id, token)).Turns[^1].Activity!.Steps.Single(s => s.Change != "").Change, token);
                    return (await chats.Chat(id, token)).Turns[^1].Activity!.Steps.Select(s => s.Outcome).ToArray();
                case "version":
                    var last = (await chats.Chat(id, token)).Turns[^1];
                    var other = (await chats.ShowVersion(id, last.Version!, int.Parse(line[2]), token)).Turns[^1];
                    return new { last.Version!.Count, Was = last.Version.Index, Now = other.Version!.Index, other.Text };
                case "again": await chats.Regenerate(id, (await tools.Load(token)).Current?.Id, null, token); return true;
                case "mode":
                    var state = await tools.Load(token);
                    return new { state.Approvals, state.AlwaysAsk, Model = state.Current?.Id ?? "", state.Linked };
                case "permissions": // a mode, a list, or both ("" keeps what is there)
                    var (chosen, listed) = await tools.SetApprovals(id == "" ? null : id, line.Length > 2 ? line[2] : null, token);
                    return new { Mode = chosen, AlwaysAsk = listed };
                case "send":
                    previews.Clear();
                    var accepted = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
                    sending = chats.Send(id, line[2], false, false, _ => accepted.TrySetResult(), token, null, null, null, null, previews.Add);
                    if (await Task.WhenAny(accepted.Task, sending) == sending) await sending;
                    return true;
                case "sent":
                    var done = await sending!;
                    return new { done.Turns[^1].Text, done.Pending, done.Status, Previews = previews.Count };
                case "wait": // until something needs the person, or the reply is complete
                    while (true)
                    {
                        var now = await chats.Chat(id, token);
                        if (now.NeedsApproval || !now.Pending)
                            return new { now.NeedsApproval, Can = now.Approval?.CanAllow, All = now.Approval?.CanAllowReply,
                                now.Approval?.Detail, now.Approval?.Why, now.Approval?.Question, now.Status };
                        await Task.Delay(40, token);
                    }
                case "answer":
                    var asked = (await chats.Chat(id, token)).Approval ?? throw new Notice("Nothing is waiting.");
                    await chats.Answer(asked, line[2] != "deny", token, line[2] == "allow-all");
                    return true;
                case "queue": return await chats.Queue(id, line[2], null, token);
                case "waiting": return (await chats.Chat(id, token)).Waiting;
                case "take-back": return await chats.TakeBack(id, (await chats.Chat(id, token)).Waiting[0], token);
                case "send-waiting": await chats.SendWaiting(id, (await chats.Chat(id, token)).Waiting[0], token); return true;
                case "stop": await chats.Stop(id, token); return true;
                case "read":
                    var chat = await chats.Chat(id, token);
                    return new { chat.Pending, chat.Folders, Texts = chat.Turns.Select(t => t.Role + ": " + t.Text).ToArray(),
                        Auto = chat.Turns[^1].Activity?.Steps.Count(s => s.Auto) ?? 0 };
                case "council": return await chats.SetCouncil(id, line[2], token);
                case "seats":
                    var council = (await chats.Chat(id, token)).Turns[^1].Council;
                    return council == null ? null : new { council.Style, council.Live, council.Label, Turns = council.Turns.Select(t => t.Title).ToArray() };
                case "home": return (await tools.Load(token)).Home;
                case "sit":
                    // Another seat for this style, on the named model.
                    var setup = await chats.CouncilSettings(token);
                    var lineup = setup.Lineups[id];
                    var seat = CouncilSeats.Another(lineup.Seats) with { Model = line[2], Instructions = line[3] };
                    var kept = await chats.SaveCouncilSeats(setup, lineup with { Seats = [.. lineup.Seats, seat] }, setup.Pace, token);
                    return kept.Lineups[id].Seats;
                case "new-project": return (await chats.CreateProject(id, token)).Id;
                case "project": return await chats.ProjectDetails(id, token);
                case "add-file": return await chats.AddProjectFile(id, line[2], token);
                case "file-text": var part = await chats.ProjectFileText(id, line[2], 0, token); return new { part.Text, part.Next, part.Total };
                case "save-file": await chats.SaveProjectFile(id, line[2], line[3], token); return true;
                case "remove-file": await chats.RemoveProjectFile(id, line[2], token); return true;
                case "save-project": return await chats.SaveProject(await chats.ProjectDetails(id, token), line[2], line[3], line[4], token);
                default: throw new InvalidOperationException("Unknown command.");
            }
        }

        while (await Console.In.ReadLineAsync(token) is { Length: > 0 } line)
        {
            string answer;
            try { answer = JsonSerializer.Serialize(new { ok = await Do(JsonSerializer.Deserialize<string[]>(line)!) }); }
            catch (Notice refused) { answer = JsonSerializer.Serialize(new { refused = refused.Message }); }
            Console.WriteLine(answer);
        }
    }
}
