using System.Text.Json;
using OracleWindows;

internal static class ModelFixTests
{
    internal static void Run()
    {
        int count = 0;
        void Check(bool ok, string detail)
        {
            if (!ok) throw new Exception("Model review failed: " + detail);
            count++;
        }
        void Refused(Action action, string detail)
        {
            try { action(); }
            catch (Notice) { count++; return; }
            throw new Exception("Model safety check failed: " + detail);
        }
        var root = Directory.CreateTempSubdirectory("oracle-model-folder-");
        var folder = root.CreateSubdirectory("Chosen folder");
        var path = Path.Combine(folder.FullName, "My model.gguf");
        try
        {
            using (var file = new BinaryWriter(File.Create(path)))
            {
                file.Write("GGUF"u8);
                file.Write(3u);
                file.Write(1L);
                file.Write(1L);
                file.BaseStream.SetLength(256);
            }
            string confirmed = ModelLibrary.ValidateFolder(folder.FullName + Path.DirectorySeparatorChar);
            Check(confirmed == folder.FullName, "folder normalized");
            var data = ModelLibrary.Discover(root.FullName, [confirmed, folder.FullName], verify: true);
            Check(data.Files.Count == 1 && data.Files[0].Path == path && data.LinkedFolders == 0, "chosen model found once");
            Refused(() => ModelLibrary.ValidateFolder(@"\\server\share"), "network folder");
            Refused(() => ModelLibrary.ValidateFolder(Path.GetPathRoot(root.FullName)!), "whole drive");
            Refused(() => ModelLibrary.ValidateFolder(Path.Combine(root.FullName, "missing")), "missing location");
            Refused(() => ModelLibrary.ValidateFolder(path), "file instead of folder");
            Refused(() => ModelLibrary.ValidateFolder("relative"), "relative folder");
        }
        finally
        {
            File.Delete(path);
            folder.Delete();
            root.Delete();
        }

        var status = JsonSerializer.SerializeToElement(new
        {
            model = new { id = "selected", state = "loaded" },
            screen = new { enabled = false, active = false, @checked = false, available = "" }
        });
        var web = JsonSerializer.SerializeToElement(new { enabled = true });
        object Good(string id) => new { id, name = "Sample", source = "folder", usable = true };
        ServiceToolsState Read(params object?[] models) => ServiceToolsApi.Parse(
            JsonSerializer.SerializeToElement(new { current = "selected", models }), status, web);
        var current = Good("selected");
        foreach (var invalid in new object?[]
        {
            null, 12, new { id = 8 }, new { id = "other", name = "", source = "cache", usable = true },
            new { id = "other", name = "Other", source = "folder", usable = true, where = 1 },
            new { id = "other", name = "Other", source = "folder", usable = true, poolText = "bad\nrow" },
            new { id = "other", name = "Other", source = "folder", usable = "yes" }
        })
        {
            var result = Read(current, invalid, Good("safe"));
            Check(result is { SkippedModels: 1, Current.Id: "selected", Models.Count: 2 } &&
                result.Models[1].Id == "safe", "one malformed row skipped");
        }
        var duplicates = Read(Good("same"), current, Good("same"));
        Check(duplicates is { SkippedModels: 2, Models.Count: 1, Current.Id: "selected" }, "ambiguous choices withheld");
        Refused(() => Read(current, current), "ambiguous selected model");
        Refused(() => Read(Good("other")), "missing selected row");
        Refused(() => Read(new { id = "selected", name = "Selected", source = "cache", usable = true, where = 1 }),
            "bad selected destination");
        Refused(() => Read(new { id = "selected", name = "Selected", source = "folder", usable = 1 }),
            "bad selected usability");
        Console.WriteLine($"Passed {count} custom folder and service catalog checks.");
    }
}
