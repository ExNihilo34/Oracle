using OracleWindows;

// No processes, installed model files or personal profiles are used here.
internal static class EngineTests
{
    public static async Task Run()
    {
        int checks = 0;
        void Check(bool ok, string label)
        {
            if (!ok) throw new Exception("Native engine check failed: " + label);
            checks++;
        }
        var root = Directory.CreateTempSubdirectory("oracle-engine-");
        try
        {
            string Weight(string folder, string name, uint version = 3, long tensors = 8)
            {
                var file = Path.Combine(root.CreateSubdirectory(folder).FullName, name);
                using var output = new BinaryWriter(File.Create(file));
                output.Write("GGUF"u8);
                output.Write(version);
                output.Write(tensors);
                output.Write(4L);
                output.BaseStream.SetLength(1024);
                return file;
            }
            ModelLibrary Scan() => ModelLibrary.Discover(root.FullName, [root.FullName, root.FullName], verify: true);
            const string snapshot = @"models--publisher--example\snapshots\revision";
            const string model = @"publisher\model";
            var projector = Weight(snapshot, "mmproj-BF16.gguf");
            var first = Weight(snapshot + @"\Q4", "Example-00001-of-00002.gguf");
            Weight(model, "Chat.gguf", version: 2);
            Weight(model, "tiny-lora.gguf");
            Weight(model, "model-mtp-Q4.gguf");
            Weight(model, "ggml-vocab-example.gguf");
            Weight(model, "bad-version.gguf", version: 99);
            Weight(model, "empty-tensors.gguf", tensors: 0);
            Weight(model, "oversized.gguf", tensors: long.MaxValue);
            File.WriteAllText(Path.Combine(root.FullName, "partial.gguf"), "Downloading");
            var catalog = Scan();
            Check(catalog.Files.Count == 1 && Path.GetFileName(catalog.Files[0].Path) == "Chat.gguf",
                "LM Studio folders, non-chat files, invalid headers and incomplete shards");
            Check(!catalog.Truncated && catalog.Engine == null, "complete index without any engine");
            var marker = Path.Combine(root.FullName, "llama-server.exe");
            File.WriteAllText(marker, "Synthetic fixture only. Never launched.");
            async Task RejectReplacement(string? vision, string label)
            {
                try { await LocalServer.ValidateFilesAsync(marker, first, vision, default); }
                catch (Notice e) { Check(!e.Message.Contains(root.FullName), label); return; }
                throw new Exception("Accepted invalid replacement " + label);
            }
            await RejectReplacement(null, "missing model part");
            Weight(snapshot + @"\Q4", "Example-00002-of-00002.gguf");
            await LocalServer.ValidateFilesAsync(marker, first, projector, default);
            await RejectReplacement(first, "same model and projector");
            await RejectReplacement(Path.Combine(root.FullName, "partial.gguf"), "bad projector header");
            await RejectReplacement(Path.Combine(root.FullName, "gone.gguf"), "missing projector");
            catalog = Scan();
            var pair = catalog.Files.Single(f => f.Path == first);
            Check(catalog.Files.Count == 2 && pair.PartCount == 2 && pair.Bytes == 2048, "complete split weights");
            Check(pair.Projector == projector && pair.ProjectorBytes == 1024, "matching projector at snapshot root");
            Check(pair.MemoryAdvice(false, 2500) != pair.MemoryAdvice(true, 2500), "vision memory budget");
            Check(pair.MemoryAdvice(true, null).Contains("2 model parts"), "memory guidance fallback");
            Weight(snapshot, "mmproj-Q8.gguf");
            Check(Scan().Files.All(f => f.Projector == null), "ambiguous projectors skipped");
            Weight(model, "Another.gguf");
            Weight(model, "mmproj.gguf");
            Check(Scan().Files.All(f => f.Projector == null), "unrelated models in one folder");
            var split = Weight(@"publisher\split", "MixedCase-00001-of-00002.gguf");
            Weight(@"publisher\split", "MixedCase-00002-of-00002.gguf");
            var auxiliary = Weight(@"publisher\split", "MixedCase-mmproj.gguf");
            Check(Scan().Files.Single(f => f.Path == split).Projector == auxiliary, "one projector for a split LM Studio model");
            File.WriteAllBytes(first, new byte[1024]);
            await RejectReplacement(null, "changed model header");
            Check(!EngineWeights.Measure(first, true, out _, out _), "incorrect GGUF magic");
            try { EngineWeights.Require(first, null, default); throw new Exception("Invalid weights accepted."); }
            catch (Notice) { Check(true, "revalidation before launch"); }
            Weight(@"level1\level2\level3\level4\level5", "excessive.gguf");
            Check(Scan().Truncated, "bounded depth");
            using var server = new LocalServer();
            using var cancelled = new CancellationTokenSource();
            cancelled.Cancel();
            try { await LocalServer.ValidateFilesAsync(marker, first, null, cancelled.Token); throw new Exception("Cancellation ignored."); }
            catch (OperationCanceledException) { Check(true, "cancel replacement preflight"); }
            try { await server.Start("", first, cancelled.Token); throw new Exception("Cancellation ignored."); }
            catch (OperationCanceledException) { Check(true, "cancel before launch"); }
            server.Dispose();
            Check(!server.Running && server.Port == 0 && !server.CrashCleanupEnabled && server.MemoryBytes == null, "idle cleanup");
            var args = LocalServer.Command("llama-server.exe", "chat.gguf", 3456).ArgumentList;
            Check(args.Contains("--no-mmproj") && !args.Contains("--mmproj"), "text-only launch");
            if (OperatingSystem.IsWindows())
            {
                using var emptyJob = EngineWindows.CreateGuard();
                Check(emptyJob is { IsInvalid: false, IsClosed: false }, "private Windows cleanup job");
                Check(EngineWindows.AvailableRam() is >= 0, "available RAM snapshot");
            }
            Console.WriteLine($"Passed {checks} engine and local model checks.");
        }
        finally
        {
            foreach (var file in root.GetFiles("*", SearchOption.AllDirectories)) file.Delete();
            foreach (var dir in root.GetDirectories("*", SearchOption.AllDirectories).OrderByDescending(dir => dir.FullName.Length)) dir.Delete();
            root.Delete();
        }
    }
}
