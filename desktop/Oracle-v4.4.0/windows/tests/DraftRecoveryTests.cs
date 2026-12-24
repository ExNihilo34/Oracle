using System.Text;
using OracleWindows;

internal static class DraftRecoveryTests
{
    static void Check(bool ok, string detail)
    {
        if (!ok) throw new Exception("Draft check failed: " + detail);
    }

    public static async Task Run()
    {
        var root = Directory.CreateTempSubdirectory("oracle-recovery-");
        try
        {
            var first = new Workspace(root.FullName);
            var direct = new Conversation { Draft = "Unsent draft on this PC 🍐", PendingImage = Privacy.ImagePrefix + "/9j/AAAB/9k=" };
            var service = new Conversation { ServiceId = "abcdef123456", ProjectId = "aabbccdd", Draft = "Changes from the laptop" };
            var ignored = new[]
            {
                new Conversation { Temporary = true, Draft = "Never save me" },
                new Conversation { Earlier = true, Draft = "Never save older history" },
                new Conversation { Draft = "password = " + new string('q', 15) + "2" },
                new Conversation { Draft = "", PendingImage = "file:///private" },
                new Conversation { Draft = " " }
            };
            Check(ignored.All(c => RecoveryDraft.Capture(c) == null), "exclude temporary, invalid and sensitive drafts");
            Check(first.OpenDrafts().Length == 0, "empty profile");
            var a = RecoveryDraft.Capture(direct)!;
            var b = RecoveryDraft.Capture(service)!;
            await Task.Run(() => first.StoreDrafts([a, b]));
            var file = root.GetFiles().Single();
            var bytes = File.ReadAllBytes(file.FullName);
            Check(!Encoding.UTF8.GetString(bytes).Contains(direct.Draft) && !Encoding.UTF8.GetString(bytes).Contains(service.Draft),
                "no readable draft text on disk");

            // Re-open without any close or recovery callback, as after a process exit.
            var afterExit = new Workspace(root.FullName);
            var recovered = afterExit.OpenDrafts();
            Check(recovered.SequenceEqual(new[] { a, b }), "recover text, photo and remote identity");
            var blank = new Conversation { Id = a.Id };
            Check(a.Restore(blank) && blank.Draft == direct.Draft && blank.PendingImage == direct.PendingImage,
                "restore unsent local text and image");
            blank.Draft = "More recent copy";
            Check(!a.Restore(blank) && blank.Draft == "More recent copy", "never replace text already being edited");
            Check(!b.Restore(new Conversation { ServiceId = service.ServiceId, ProjectId = "11223344" }) &&
                !b.Restore(new Conversation { Id = b.Id }), "never switch origin or project");
            var shared = new Conversation { ServiceId = service.ServiceId, ProjectId = service.ProjectId };
            Check(b.Restore(shared) && shared.Draft == b.Text, "restore only exact service destination");

            direct.Turns.Add(new("user", direct.Draft, Image: direct.PendingImage));
            first.Save(direct);
            Check(!a.Restore(first.History().Single()), "new conversation already sent");
            var persisted = first.History().Single();
            persisted.Draft = "Follow-up for tomorrow";
            var next = RecoveryDraft.Capture(persisted)!;
            Check(next.Restore(first.History().Single()), "existing local draft");
            persisted.Turns.Add(new("user", persisted.Draft));
            first.Save(persisted);
            Check(!next.Restore(first.History().Single()), "do not restore an already sent follow-up");
            afterExit.StoreDrafts([b]);
            Check(new Workspace(root.FullName).OpenDrafts().Single() == b, "local clear leaves offline service draft available");
            bool conflict = false;
            try { first.StoreDrafts([]); } catch (Notice) { conflict = true; }
            Check(conflict, "stale windows cannot overwrite more recent drafts");
            afterExit.StoreDrafts([]);
            Check(new Workspace(root.FullName).OpenDrafts().Length == 0 && !File.Exists(file.FullName),
                "cleared drafts are removed");
            File.WriteAllBytes(file.FullName, [1, 2, 3, 4]);
            bool bad = false;
            try { new Workspace(root.FullName).OpenDrafts(); } catch (InvalidDataException) { bad = true; }
            Check(bad && File.ReadAllBytes(file.FullName).Length == 4, "damaged recovery file is left untouched");
            Console.WriteLine("Draft recovery passed local, service, photo, privacy, interrupted exit and conflict checks.");
        }
        finally { root.Delete(true); }
    }
}
