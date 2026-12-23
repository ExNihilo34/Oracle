using System.Text;
using OracleWindows;

internal static class TextImportTests
{
    public static async Task Run()
    {
        int checks = 0;
        void Verify(bool passed, string label)
        {
            if (!passed) throw new Exception("Plain text import check failed: " + label);
            checks++;
        }
        var root = Directory.CreateTempSubdirectory("oracle-text-");
        string FileAt(string name) => Path.Combine(root.FullName, name);
        async Task Reject(string path, string label)
        {
            try { await TextImport.Read(path, default); }
            catch (Notice notice)
            {
                Verify(!notice.Message.Contains(root.FullName) && !notice.Message.Contains("SYNTHETIC"), label);
                return;
            }
            throw new Exception("Expected rejected text import: " + label);
        }
        try
        {
            var text = "First\tcolumn\nExample café\r\nEmoji 🪴";
            foreach (var extension in new[] { "txt", "MD", "csv", "log" })
            {
                var path = FileAt("sample." + extension);
                File.WriteAllText(path, text, new UTF8Encoding(extension == "MD"));
                var result = await TextImport.Read(path, default);
                Verify(result == text, "UTF-8 text and optional BOM");
                var block = TextImport.Quote(result);
                Verify(block.StartsWith(TextImport.Start) && block.EndsWith(TextImport.End) &&
                    block.Contains("\r\n> Example café\r\n> Emoji 🪴") &&
                    !block.Contains(root.FullName) && !block.Contains("sample."), "quoted lines without path");
                Verify(File.ReadAllText(path) == text, "source unchanged");
            }
            Verify(TextImport.DisplayName(FileAt("sample.txt")) == "sample.txt", "file name only");
            Verify(TextImport.DisplayName("receipt\u202etxt.md") == "Selected file", "hidden controls in name");
            foreach (var name in new[] { "receipt.exe", "settings.txt", ".env.txt", "credentials.csv", "notes.config.md" })
            {
                var path = FileAt(name);
                File.WriteAllText(path, "SYNTHETIC");
                await Reject(path, "disallowed file type or name");
            }
            var file = FileAt("input.txt");
            var separator = new string('-', 60);
            File.WriteAllText(file, separator);
            Verify(await TextImport.Read(file, default) == separator, "ordinary Markdown separators");
            foreach (var content in new[]{"   \n","abc\0def","\u001b[31mSYNTHETIC","SYNTHETIC\u202e",
                "password=", "Authorization\r\n", "export EXAMPLE=SYNTHETIC","[Example]\nvalue = 1",new string('界',32001)})
            {
                File.WriteAllText(file, content);
                await Reject(file, "invalid content");
            }
            File.WriteAllBytes(file, [0xc3, 0x28]);
            await Reject(file, "malformed UTF-8");
            File.WriteAllBytes(file, new byte[100_000]);
            await Reject(file, "bounded bytes");
            File.WriteAllText(file, new string('界', 32000), new UTF8Encoding(true));
            Verify((await TextImport.Read(file, default)).Length == 32000, "maximum valid UTF-8 with BOM");
            await Reject("relative.txt", "relative path");
            await Reject(file + ":part.txt", "alternate data stream");
            await Reject(@"\\local.invalid\share\notes.txt", "UNC rejected before I/O");
            await Reject(@"\\?\C:\local\notes.txt", "device path rejected before I/O");
            using var cancelled = new CancellationTokenSource();
            cancelled.Cancel();
            try { await TextImport.Read(file, cancelled.Token); throw new Exception("Expected text import cancellation."); }
            catch (OperationCanceledException) { Verify(true, "cancellation"); }
            Verify(root.GetFiles().Length == 10, "no cached files");
            Console.WriteLine($"Passed {checks} plain text import checks.");
        }
        finally
        {
            foreach (var file in root.GetFiles()) file.Delete();
            root.Delete();
        }
    }
}
