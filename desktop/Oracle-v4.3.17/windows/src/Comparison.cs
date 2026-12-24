namespace OracleWindows;

internal static class Comparison
{
    internal static async Task<SpeedReport> Measure(
        LocalServer server, string engine, string model, string? vision,
        Action<string> progress, CancellationToken token, int contextSize = 0)
    {
        List<SpeedRow> rows = [];
        List<SpeedSample>? baseline = null;
        foreach (var mode in new[] { SpeedMode.Standard, SpeedMode.Eco, SpeedMode.Fast, SpeedMode.Turbo })
        {
            token.ThrowIfCancellationRequested();
            progress($"Loading {mode} for comparison…");
            try
            {
                using var client = await server.Start(engine, model, token, vision, mode, contextSize);
                progress($"Warming up {mode}…");
                await SpeedProbe.Measure(server, 3, token);
                var samples = new List<SpeedSample>();
                // Two sets with different topics, reversing the order of the editing
                // and writing tasks. Only the two related prompts share a prefix.
                foreach (int workload in new[] { 0, 2, 1, 4, 5, 6 })
                {
                    progress($"{mode}   ·   Measuring reply {samples.Count + 1} of 6");
                    samples.Add(await SpeedProbe.Measure(server, workload, token));
                }
                var summary = SpeedRow.Summarize(mode, samples);
                if (mode == SpeedMode.Standard) baseline = samples;
                rows.Add(summary with { ConservativeGain = SpeedRow.PairedGain(samples, baseline!) });
            }
            catch (Exception e) when (mode != SpeedMode.Standard && !token.IsCancellationRequested &&
                e is Notice or System.Net.Http.HttpRequestException or System.IO.IOException or System.Text.Json.JsonException)
            {
                // An unsupported preset earns no score. Never promote a partial sample.
            }
            finally { await Task.Run(server.Dispose); }
        }
        token.ThrowIfCancellationRequested();
        var report = new SpeedReport(rows.ToArray());
        if (!report.Valid || report.Rows.Length < 2)
            throw new Notice("The engine couldn’t compare these modes. The previous settings were kept.");
        return report;
    }
}
