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
        var news = System.Threading.Channels.Channel.CreateUnbounded<ServiceNews>();
        ServiceNews? newest = null;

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
                    return new { done.Reply!.Text, done.Pending, done.Status, Previews = previews.Count };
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
                case "listen": _ = chats.Listen(now => news.Writer.TryWrite(now), token); newest = await news.Reader.ReadAsync(token); return true;
                case "heard": // until the marks named are others than before
                    for (var before = newest!; ;)
                    {
                        newest = await news.Reader.ReadAsync(token);
                        if (id == "chats" ? newest.Chats != before.Chats : id == "model" ? newest.Model != before.Model : id == "reminders" ? newest.Reminders != before.Reminders : newest.Permissions != before.Permissions) return true;
                    }
                case "unload": return await tools.Unload(token);
                case "context": return await tools.SetContext((await tools.Load(token)).Current!, int.Parse(id), token);
                case "sizes": return (await tools.Load(token)).Current is { } sized ? new { sized.State, sized.Setting, sized.Context, sized.Maximum } : null;
                case "home": return (await tools.Load(token)).Home;
                case "sit":
                    // Another seat for this style, on the named model.
                    var setup = await chats.CouncilSettings(token);
                    var lineup = setup.Lineups[id];
                    var seat = CouncilSeats.Another(lineup.Seats) with { Model = line[2], Instructions = line[3] };
                    var kept = await chats.SaveCouncilSeats(setup, lineup with { Seats = [.. lineup.Seats, seat] }, setup.Pace, token);
                    return kept.Lineups[id].Seats;
                case "made": return (await chats.Chat(id, token)).Turns[^1].Made;
                case "documents": return await chats.ListArtifacts(id, line[2], token);
                case "document": return await chats.Artifact(id, token);
                case "delete-document": await chats.DeleteArtifact(id, token); return true;
                case "knows": return (await tools.Load(token)).Knows;
                case "memory": return await chats.Memory(token);
                case "note": return await chats.MemoryNote(id, token);
                case "save-note": return await chats.SaveMemoryNote(id == "" ? null : await chats.MemoryNote(id, token), line[2], line[3], token);
                case "delete-note": await chats.DeleteMemoryNote(id, token); return true;
                case "lessons": return await chats.Lessons(token);
                case "add-lesson": await chats.AddLesson(id, token); return true;
                case "reword-lesson": await chats.RewordLesson(id, line[2], token); return true;
                case "follow-lesson": await chats.FollowLesson(id, line[2] == "on", token); return true;
                case "delete-lesson": await chats.DeleteLesson(id, token); return true;
                case "undo-lesson": await chats.UndoLesson(id, token); return true;
                case "reminders": return await chats.Reminders(token);
                case "due": return Knowledge.Due(await chats.Reminders(token)).Select(r => new { r.Id, r.Message, r.ChatId, r.Late });
                case "close-reminder": await chats.CloseReminder(id, token); return true;
                case "delete-reminder": await chats.DeleteReminder(id, token); return true;
                case "personality": return await chats.Personality(token);
                case "save-personality": return await chats.SavePersonality(await chats.Personality(token), id, line[2] == "on", token);
                case "set-knowledge": await chats.SetKnowledge(id, id == "selfImprove" ? line[2] : line[2] == "on", token); return true;
                case "programs": return (await tools.Load(token)).Commands ? await chats.Programs(token) : null;
                case "stop-program": await chats.StopProgram(id, token); return true;
                case "devices": return await chats.PairedDevices(token);
                case "rename-device": await chats.RenameDevice(id, line[2], token); return true;
                case "remove-device": await chats.RemoveDevice(id, token); return true;
                case "remote": return await chats.Remote(token);
                case "phone-code": var made = await chats.NewPhoneCode(token); return new { made.Code, made.Server, Picture = made.Picture.Length };
                case "catalog": return await chats.Catalog(token);
                case "kept": return await chats.KeptModels(token);
                case "downloads": return await chats.Downloads(token);
                case "download": await chats.DownloadModel(id, token); return true;
                case "cancel-download": await chats.CancelDownload(id, token); return true;
                case "delete-model": await chats.DeleteModel(id, token); return true;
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
