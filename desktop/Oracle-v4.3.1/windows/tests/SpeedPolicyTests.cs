using OracleWindows;

static partial class Tests
{
    static void SpeedPolicyChecks()
    {
        var baseline = new SpeedRow(SpeedMode.Standard, 40, 200, 2000, 2L << 30, 3);
        var fast = baseline with { Mode = SpeedMode.Fast, TokensPerSecond = 51, TotalMs = 1630 };
        var turbo = baseline with { Mode = SpeedMode.Turbo, TokensPerSecond = 61, TotalMs = 1400 };
        var eco = baseline with { Mode = SpeedMode.Eco, TokensPerSecond = 34 };
        var report = new SpeedReport([baseline, fast, turbo, eco]);
        Verify(report.Valid && report.TurboReady && report.Winner == SpeedMode.Turbo, "qualified Turbo");
        Verify(new SpeedChoice(SpeedMode.Adaptive, report).Effective == SpeedMode.Turbo, "choose measured fastest");
        Verify(new SpeedChoice(SpeedMode.Adaptive).Effective == SpeedMode.Standard &&
            new SpeedChoice(SpeedMode.Turbo).Effective == SpeedMode.Standard, "no unproven automatic acceleration");
        Verify(new SpeedReport([baseline, fast, turbo with { FirstMs = 600 }]) is { Winner: SpeedMode.Fast, TurboReady: false },
            "first text regression");
        Verify(new SpeedReport([baseline, turbo with { TotalMs = 3000 }]).Winner == SpeedMode.Standard, "wall time regression");
        Verify(new SpeedReport([baseline, turbo with { TokensPerSecond = 41 }]).Winner == SpeedMode.Standard, "ignore small gains");
        Verify(new SpeedReport([baseline, fast, fast]).Winner == SpeedMode.Standard &&
            !new SpeedReport([baseline, fast with { FirstMs = double.NaN }]).Valid &&
            !new SpeedReport([baseline, fast with { Runs = 1 }]).Valid, "invalid or insufficient results");
        var row = SpeedRow.Summarize(SpeedMode.Fast, [
            new(50, 120, 1800, 40000, 90), new(52, 100, 1750, 42000, 91), new(2, 800, 45000, 41000, 90)]);
        Verify(row is { Runs: 3, FirstMs: 120, TokensPerSecond: 50, TotalMs: 1800, PeakBytes: 42000 }, "robust median and peak");
        var dir = Directory.CreateTempSubdirectory("oracle-measure-");
        try
        {
            var store = new Workspace(dir.FullName);
            string file = Path.Combine(dir.FullName, "speed-fixture.gguf");
            File.WriteAllText(file, "fixture");
            var key = Workspace.SpeedKey(file, file, null);
            Verify(store.LoadSpeed(key).Effective == SpeedMode.Standard, "existing users keep default");
            store.SaveSpeed(key, new(SpeedMode.Adaptive, report));
            Verify(store.LoadSpeed(key) == new SpeedChoice(SpeedMode.Adaptive), "legacy results need a new comparison");
            static SpeedSample Reading(int rate) => new(rate, 40, 800, 30000, 60);
            var standardTask = Enumerable.Repeat(Reading(100), 6).ToArray();
            var spikes = new[] { 90, 101, 270, 180, 108, 125 }.Select(Reading).ToArray();
            var good = new[] { 115, 145, 93, 95, 110, 120 }.Select(Reading).ToArray();
            var measured = new SpeedReport(report.Rows.Select(r => r with
            {
                Runs = 6, ConservativeGain = r.Mode == SpeedMode.Standard ? 0 : SpeedRow.PairedGain(good, standardTask)
            }).ToArray());
            var inconsistent = new SpeedReport(measured.Rows.Select(r => r.Mode == SpeedMode.Turbo ?
                r with { ConservativeGain = SpeedRow.PairedGain(spikes, standardTask) } : r).ToArray());
            Verify(!inconsistent.TurboReady && inconsistent.Winner == SpeedMode.Fast && measured.TurboReady,
                "a spike in one round cannot unlock Turbo");
            store.SaveSpeed(key, new(SpeedMode.Adaptive, measured));
            string path = dir.GetFiles("*.json").Single().FullName;
            Verify(new Workspace(dir.FullName).LoadSpeed(key).Effective == SpeedMode.Turbo &&
                store.History().Count == 0 && !File.ReadAllText(path).Contains("speed-fixture"), "profile round trip and separation");
            File.AppendAllText(file, " v2");
            Verify(store.LoadSpeed(Workspace.SpeedKey(file, file, null)).Effective == SpeedMode.Standard, "changed model resets calibration");
            foreach (string bad in new[] { "null", "{", "{\"Preference\":4,\"Preference\":1}", "{\"Preference\":999}", "{\"Report\":{\"Rows\":[null]}}" })
            {
                File.WriteAllText(path, bad);
                Verify(store.LoadSpeed(key) == new SpeedChoice(), "damage falls back to defaults");
            }
        }
        finally
        {
            foreach (var item in dir.GetFiles()) item.Delete();
            dir.Delete();
        }
    }
}
