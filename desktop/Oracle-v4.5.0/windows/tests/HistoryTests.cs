using System.Text;
using OracleWindows;

internal static class HistoryTests
{
    static void Check(bool ok, string name)
    {
        if (!ok) throw new Exception("History check failed: " + name);
    }
    static async Task Reject<T>(Func<Task> action, string name) where T : Exception
    {
        try { await action(); }
        catch (T) { return; }
        throw new Exception("Expected rejection: " + name);
    }
    static Task Block(Action action, string name) => Reject<Notice>(() => { action(); return Task.CompletedTask; }, name);

    static async Task RevisionChecks(DirectoryInfo folder)
    {
        var a = new Workspace(folder.FullName);
        var b = new Workspace(folder.FullName);
        var version = new Conversation { Title = "Draft A", Turns = [new("user", "First question")] };
        a.Save(version);
        var file = folder.GetFiles("*.json").Single().FullName;
        Check(!File.ReadAllText(file).Contains("Revision"), "the legacy file schema is unchanged");
        var stale = b.History().Single();
        stale.Draft = "Not yet sent";
        stale.PendingImage = Privacy.ImagePrefix + "/9j/AAAAAAAAAAAA";
        var savedAt = stale.Updated;
        version.Title = "Draft B";
        await a.SaveAsync(version, default);
        version.Pinned = true;
        a.Save(version);
        var winner = File.ReadAllBytes(file);
        await Block(() => b.Save(stale), "stale synchronous save");
        await Reject<Notice>(() => b.SaveAsync(stale, default), "stale background save");
        await Block(() => b.Delete(stale), "stale delete");
        Check(stale.Updated == savedAt && stale.Draft == "Not yet sent" && stale.PendingImage != null &&
            File.ReadAllBytes(file).SequenceEqual(winner), "conflicts preserve prior bytes, timestamp and draft");

        var collision = new Conversation { Id = version.Id, Title = "Existing id" };
        await Block(() => b.Save(collision), "an untracked chat cannot replace saved history");
        await Block(() => b.Delete(collision), "an untracked chat cannot delete saved history");
        var fresh = b.History().Single();
        // A replaced file may keep its size and timestamps. Detect the changed contents.
        var stamp = File.GetLastWriteTimeUtc(file);
        File.WriteAllText(file, File.ReadAllText(file).Replace("Draft B", "Draft C"));
        File.SetLastWriteTimeUtc(file, stamp);
        await Block(() => b.Save(fresh), "same-size change with identical timestamps");
        Check(new FileInfo(file).Length == winner.Length && a.History().Single().Title == "Draft C",
            "same-sized external edit survived");

        var left = a.History().Single();
        var right = b.History().Single();
        left.Title = "First writer";
        right.Title = "Second writer";
        static async Task<bool> TrySave(Workspace store, Conversation item)
        {
            try { await store.SaveAsync(item, default); return true; }
            catch (Notice) { return false; }
        }
        var results = await Task.WhenAll(TrySave(a, left), TrySave(b, right));
        Check(results[0] != results[1] && a.History().Single().Title == (results[0] ? left.Title : right.Title),
            "only one writer can commit the same revision");
        var removed = b.History().Single();
        a.Delete(a.History().Single());
        await Reject<Notice>(() => b.SaveAsync(removed, default), "a stale update cannot resurrect a deleted chat");
        await Block(() => b.Delete(removed), "a missing chat is not a successful delete");
        Check(folder.GetFiles().Length == 0, "conflicts leave no locks or scratch files");
    }

    internal static async Task Run()
    {
        var root = Directory.CreateTempSubdirectory("oracle-history-");
        try
        {
            var prior = root.CreateSubdirectory("previous");
            var current = root.CreateSubdirectory("current");
            var db = new Workspace(current.FullName, prior.FullName);
            const string photo = Privacy.ImagePrefix + "/9j/AAAAAAAAAAAA";
            var source = new Citation("Sample reference", "https://example.org/notes", "Omitted search excerpt");
            var chat = new Conversation
            {
                Title = "Résumé 🍐",
                Search = false,
                Draft = "Unsent words",
                PendingImage = photo,
                Turns = [new("user","What fruit is this?",Image:photo),
                    new("assistant","A pear.","Fixture model",Partial:true,Sources:[source]),
                    new("user","Any other guesses?"),new("assistant","Perhaps","Fixture model",Truncated:true)]
            };
            var transcript = ConversationTools.Transcript(chat);
            Check(transcript.StartsWith(chat.Title) && transcript.Contains(chat.Turns[0].Text) &&
                transcript.Contains("Fixture model") && transcript.Contains("A pear.") &&
                transcript.Contains(source.Title) && transcript.Contains(source.Address), "messages and references exported");
            Check(transcript.Contains("[Photo omitted]") && !transcript.Contains(photo) &&
                !transcript.Contains(chat.Draft) && !transcript.Contains(source.Excerpt) &&
                transcript.Split("[Incomplete reply]").Length == 3, "photos and drafts omitted, incomplete replies marked");
            string target = Path.Combine(root.FullName, "sample.TXT");
            File.WriteAllText(target, "Original");
            var cancelled = new CancellationToken(true);
            await Reject<OperationCanceledException>(() => ConversationTools.Export(target, transcript, cancelled), "cancel export");
            await Reject<Notice>(() => ConversationTools.Export(target, "authorization:", default), "unsafe content");
            string invalid = Path.ChangeExtension(target, ".json");
            File.WriteAllText(invalid, "Keep this");
            await Reject<Notice>(() => ConversationTools.Export(invalid, transcript, default), "invalid file extension");
            string relative = Path.GetRelativePath(Environment.CurrentDirectory, target);
            if (!Path.IsPathFullyQualified(relative))
                await Reject<Notice>(() => ConversationTools.Export(relative, transcript, default), "relative target");
            if (OperatingSystem.IsWindows())
            {
                using var held = File.Open(target, FileMode.Open, FileAccess.Read, FileShare.Read);
                try
                {
                    await ConversationTools.Export(target, transcript, default);
                    throw new Exception("Replaced a locked destination.");
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { }
            }
            Check(File.ReadAllText(target) == "Original" && File.ReadAllText(invalid) == "Keep this" &&
                root.GetFiles("*.tmp").Length == 0, "failed export preserves existing files and removes staging files");
            await ConversationTools.Export(target, transcript, default);
            Check(File.ReadAllBytes(target).SequenceEqual(Encoding.UTF8.GetBytes(transcript)), "exact UTF-8 replacement");

            new Workspace(prior.FullName).Save(chat);
            var oldFile = prior.GetFiles("*.json").Single();
            var original = File.ReadAllBytes(oldFile.FullName);
            var earlier = db.Previous().Single();
            Check(earlier.Earlier && ConversationTools.Transcript(earlier) == transcript, "earlier history opens read-only");
            var temporary = new Conversation { Temporary = true, Turns = chat.Turns.ToList() };
            await Block(() => ConversationTools.Transcript(temporary), "temporary transcript");
            await Block(() => ConversationTools.Branch(temporary, 1), "temporary branch");
            foreach (var restricted in new[] { temporary, earlier })
            {
                await Block(() => db.Save(restricted), "save restricted chat");
                await Reject<Notice>(() => db.SaveAsync(restricted, default), "async save restricted chat");
                await Block(() => db.Delete(restricted), "delete restricted chat");
            }
            Check(current.GetFiles().Length == 0, "restricted chats never copied");
            var branch = ConversationTools.Branch(earlier, 1);
            Check(!branch.Earlier && branch.Id != earlier.Id && branch.Turns.Count == 2 && earlier.Turns.Count == 4,
                "branch is an independent prefix");
            branch.Pinned = true;
            branch.Draft = "Unsent change";
            branch.PendingImage = photo;
            var save = db.SaveAsync(branch, default);
            branch.Turns.Add(new Turn("user", "Later change"));
            await save;
            var restored = db.History().Single();
            Check(restored is { Pinned: true, Search: false, Draft: "", PendingImage: null } &&
                restored.Turns.Count == 2 && restored.Turns[0].Image == photo && restored.Turns[1].Partial &&
                restored.Turns[1].Sources?.Single() == source, "durable snapshot excludes unsent and later changes");
            var saved = current.GetFiles("*.json").Single();
            var bytes = File.ReadAllBytes(saved.FullName);
            var date = branch.Updated;
            await Reject<OperationCanceledException>(() => db.SaveAsync(branch, cancelled), "cancel save");
            branch.Turns.Add(new Turn("invalid", "Invalid role"));
            await Reject<Notice>(() => db.SaveAsync(branch, default), "invalid update");
            await Block(() => ConversationTools.Transcript(branch), "invalid transcript");
            Check(branch.Updated == date && File.ReadAllBytes(saved.FullName).SequenceEqual(bytes) &&
                current.GetFiles("*.tmp").Length == 0, "failed saves preserve prior chat and timestamp");
            db.Delete(restored);
            Check(db.History().Count == 0 && File.ReadAllBytes(oldFile.FullName).SequenceEqual(original),
                "deleting branch leaves earlier source unchanged");
            await RevisionChecks(root.CreateSubdirectory("conflicts"));
            Console.WriteLine("Transcript export, protected histories, conflicting writers and saved snapshots passed.");
        }
        finally
        {
            foreach (var file in root.GetFiles("*", SearchOption.AllDirectories)) file.Delete();
            foreach (var folder in root.GetDirectories()) folder.Delete();
            root.Delete();
        }
    }
}
