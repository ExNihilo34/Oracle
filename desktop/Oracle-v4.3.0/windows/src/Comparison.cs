namespace OracleWindows;

internal static class Comparison
{
    internal static async Task<SpeedReport> Measure(
        LocalServer server, string engine, string model, string? vision,
        Action<string> progress, CancellationToken token)
    {
        List<SpeedRow> rows = [];
        foreach (var mode in new[] { SpeedMode.Standard, SpeedMode.Eco, SpeedMode.Fast, SpeedMode.Turbo })
        {
            token.ThrowIfCancellationRequested();
            progress($"Loading {mode} for comparison…");
            try
            {
                using var client = await server.Start(engine, model, token, vision, mode);
                progress($"Warming up {mode}…");
                await SpeedProbe.Measure(server, 1, token);
                var samples = new List<SpeedSample>();
                foreach (int workload in new[] { 0, 2, 1 })
                {
                    progress($"{mode}   ·   Measuring reply {samples.Count + 1} of 3");
                    samples.Add(await SpeedProbe.Measure(server, workload, token));
                }
                rows.Add(SpeedRow.Summarize(mode, samples));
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
