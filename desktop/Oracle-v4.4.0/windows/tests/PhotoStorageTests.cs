using System.Text.Json;
using OracleWindows;

static partial class Tests
{
    static async Task PhotoStorageChecks()
    {
        var root = Directory.CreateTempSubdirectory("oracle-photo-storage-");
        try
        {
            var store = new Workspace(root.FullName);
            var item = new Conversation { Title = "Photo test" };
            var file = Path.Combine(root.FullName, item.Id.ToString("N") + ".json");
            var lease = file + ".lock";
            File.WriteAllText(lease, "interrupted write");
            await store.SaveAsync(item, default);
            Verify(File.Exists(file), "abandoned lease can be reclaimed");
            using (var held = File.Open(lease, FileMode.OpenOrCreate, FileAccess.Write, FileShare.None))
            {
                await Reject<Notice>(() => store.SaveAsync(item, default), "active writer still owns the lease");
                await Reject<Notice>(() => { store.Delete(item); return Task.CompletedTask; }, "active lease blocks deletion");
            }
            // Large enough to overflow the old inline format after a handful
            // of images. Synthetic JPEG headers only, no external photos.
            var data = new byte[3_000_000];
            data[0] = 255;
            data[1] = 216;
            data[2] = 255;
            for (int i = 0; i < 30; i++)
            {
                data[^1] = (byte)i;
                item.Turns.Add(new("user", $"Picture {i}", Image: Privacy.ImagePrefix + Convert.ToBase64String(data)));
            }
            await store.SaveAsync(item, default);
            Verify(new FileInfo(file).Length < 64_000 && !File.ReadAllText(file).Contains(Privacy.ImagePrefix) &&
                root.GetFiles("*.jpg").Length == 30, "thirty photos stay outside the transcript");
            var loaded = new Workspace(root.FullName).History().Single();
            Verify(loaded.Turns.Count == 30 && loaded.Turns.Zip(item.Turns).All(p => p.First.Image == p.Second.Image),
                "all thirty images round trip");
            var branch = ConversationTools.Branch(loaded, 0);
            await store.SaveAsync(branch, default);
            Verify(root.GetFiles("*.jpg").Length == 31, "branch stores its own photo");
            var stale = store.History().Single(c => c.Id == loaded.Id);
            loaded.Turns.RemoveAt(0);
            await store.SaveAsync(loaded, default);
            Verify(root.GetFiles("*.jpg").Length == 30, "successful edit cleans up its retired image");
            await Reject<Notice>(() => store.SaveAsync(stale, default), "photo snapshot checks stale writer");
            store.Delete(loaded);
            Verify(root.GetFiles("*.jpg").Length == 1 && store.History().Single().Turns[0].Image == item.Turns[0].Image,
                "deleting original leaves branch readable");
            var picture = root.GetFiles("*.jpg").Single();
            File.WriteAllBytes(picture.FullName, [255, 216, 255, 1, 2, 3, 4, 5]);
            var damaged = store.History().Single();
            Verify(damaged.Turns[0].Image == "" && damaged.Turns[0].Text == "Picture 0",
                "a changed image cannot be silently substituted");
            picture.Delete();
            Verify(store.History().Single().Turns[0].Image == "", "missing photo keeps transcript accessible");
            store.Delete(branch);
            var legacy = new Conversation { Turns = [new("user", "legacy", Image: Privacy.ImagePrefix + "/9j/AAAB/9k=")] };
            string oldPath = Path.Combine(root.FullName, legacy.Id.ToString("N") + ".json");
            byte[] old = JsonSerializer.SerializeToUtf8Bytes(legacy);
            File.WriteAllBytes(oldPath, old);
            var opened = store.History().Single();
            Verify(opened.Turns[0].Image == legacy.Turns[0].Image && File.ReadAllBytes(oldPath).SequenceEqual(old) &&
                root.GetFiles("*.jpg").Length == 0, "reading earlier inline images never migrates them");
            File.WriteAllText(oldPath, JsonSerializer.Serialize(new Conversation { Id = legacy.Id,
                Turns = [new("user", "local reference", Image: "photo-v1:../another/file")] }));
            Verify(store.History().Count == 0, "an arbitrary path cannot be a stored image");
            Console.WriteLine("Abandoned and active leases, thirty images, branches, tampering and old photos passed.");
        }
        finally { root.Delete(true); }
    }
}
