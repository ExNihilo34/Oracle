using OracleWindows;

// Inspect argument vectors only. Never read weights or launch an engine.
internal static class SpeedProfileTests
{
    internal static void Run()
    {
        int checks = 0;
        void Check(bool ok, string detail)
        {
            if (!ok) throw new Exception("Speed profile check failed: " + detail);
            checks++;
        }

        const string program = "llama-server.exe", model = "text model.gguf", image = "vision model.gguf";
        const int port = 19483;
        string[] common = ["--host", "127.0.0.1", "--port", "19483", "--offline", "--no-webui",
            "--log-disable", "--parallel", "1", "--ctx-size", "8192", "--model", model, "--alias", "oracle-local"];
        string[] Eco(string threads, string batch) =>
            ["--poll", "0", "--threads", threads, "--threads-batch", batch, "--ubatch-size", "128", "--cache-ram", "128"];
        string[] Speculative(string lookup, string draft) =>
            ["--cache-prompt", "--spec-type", "ngram-simple", "--spec-ngram-simple-size-n", lookup,
                "--spec-ngram-simple-size-m", draft, "--spec-draft-n-max", draft];

        foreach (var (cpus, threads, batch) in new[] { (1, "1", "1"), (6, "1", "2"), (12, "3", "4"), (96, "4", "4") })
            Check(SpeedProfiles.Arguments(SpeedMode.Eco, cpus).SequenceEqual(Eco(threads, batch)),
                $"bounded Eco settings on {cpus} logical processors");

        foreach (string? projector in new string?[] { null, image })
        {
            string[] vision = projector == null ? ["--no-mmproj"] : ["--mmproj", image, "--no-mmproj-offload"];
            string[] baseline = [.. common, .. vision];
            Check(LocalServer.Command(program, model, port, projector).ArgumentList.SequenceEqual(baseline),
                "existing caller keeps original launch arguments");
            (SpeedMode Mode, string[] Extra)[] profiles =
            [
                (SpeedMode.Standard, []),
                (SpeedMode.Eco, SpeedProfiles.Arguments(SpeedMode.Eco, Environment.ProcessorCount)),
                (SpeedMode.Fast, Speculative("8", "6")),
                (SpeedMode.Turbo, Speculative("4", "12"))
            ];
            foreach (var (mode, extra) in profiles)
            {
                var launch = LocalServer.Command(program, model, port, projector, mode);
                Check(launch.FileName == program && launch.CreateNoWindow && !launch.UseShellExecute &&
                    launch.Arguments == "" && launch.ArgumentList.SequenceEqual(baseline.Concat(extra)),
                    $"{mode} with {(projector == null ? "text" : "vision")} keeps isolated model and endpoint");
            }
        }

        foreach (var invalid in new[] { SpeedMode.Adaptive, (SpeedMode)(-1), (SpeedMode)int.MaxValue })
        {
            bool refused = false;
            try { LocalServer.Command(program, model, port, mode: invalid); }
            catch (Notice) { refused = true; }
            Check(refused, "never launch an unresolved or unknown mode");
        }
        Console.WriteLine($"Passed {checks} local speed profile checks.");
    }
}
