namespace OracleWindows;

public partial class MainWindow
{
    string? speedEngine, speedProjector, speedKey;
    int speedContext;
    internal SpeedChoice Performance { get; private set; } = new();
    internal SpeedMode ActiveSpeed { get; private set; }
    bool LocalSpeedAvailable => !UsingService && session != null && speedEngine != null && owned.OwnsEndpoint();
    string SpeedLabel => Performance.Preference == SpeedMode.Adaptive ? $"Adaptive · {ActiveSpeed}" : ActiveSpeed.ToString();

    async Task ChooseSpeed()
    {
        if (!loaded || Busy || exiting) return;
        while (!exiting && !Busy)
        {
            bool ready = LocalSpeedAvailable;
            var sheet = new SpeedSheet(this, ready ? session!.Label : null,
                ready ? Performance.Preference : SpeedMode.Standard, ready ? ActiveSpeed : SpeedMode.Standard,
                ready ? Performance.Report : null);
            if (sheet.ShowDialog() != true) return;
            if (sheet.ChooseModel) { Library(null, null); return; }
            if (!ready || !LocalSpeedAvailable)
            {
                SetStatus("Open Local models to load a model on this PC first.", true);
                return;
            }
            if (!sheet.Benchmark) { await ApplySpeed(sheet.Selection); return; }
            var previous = Performance.Report;
            await CompareSpeed();
            if (!LocalSpeedAvailable || ReferenceEquals(previous, Performance.Report)) return;
        }
    }

    void RememberSpeed()
    {
        if (exiting || !LocalSpeedAvailable || speedKey == null) return;
        if (current.Temporary)
        {
            SetStatus("Temporary chat   ·   Speed changes apply only to this session.");
            return;
        }
        try { db.SaveSpeed(speedKey, Performance); }
        catch (Exception error) when (error is System.IO.IOException or UnauthorizedAccessException or Notice)
        { SetStatus("Speed is set for this session. Check your storage to keep it after closing.", true); }
    }

    internal async Task ApplySpeed(SpeedMode mode)
    {
        if (Busy || exiting || !LocalSpeedAvailable || !Enum.IsDefined(mode)) return;
        if (mode == SpeedMode.Turbo && Performance.Report?.TurboReady != true)
        {
            SetStatus("Turbo needs a measured improvement on this model. Run Compare in Speed.", true);
            return;
        }
        var choice = Performance with { Preference = mode };
        if (choice.Effective == ActiveSpeed)
        {
            Performance = choice;
            Ready();
        }
        else await LoadLocal(speedEngine!, session!, speedProjector, choice);
        if (!LocalSpeedAvailable || Performance != choice) return;
        SetStatus($"Speed   ·   {SpeedLabel} on this PC.");
        RememberSpeed();
    }

    internal async Task CompareSpeed()
    {
        if (Busy || exiting || !LocalSpeedAvailable || session is not { } file || speedEngine is not { } engine) return;
        var projector = speedProjector;
        var previous = Performance;
        var next = previous;
        var key = speedKey;
        var run = Begin("Checking the local model before testing…");
        run.CancelAfter(TimeSpan.FromMinutes(25));
        string? error = null;
        bool restore = false;
        try
        {
            await LocalServer.ValidateFilesAsync(engine, file.Path, projector, run.Token);
            if (Workspace.SpeedKey(engine, file.Path, projector, speedContext) != key)
                throw new Notice("The model or engine changed. Reload it before comparing speeds.");
            run.Token.ThrowIfCancellationRequested();
            restore = true;
            await Task.Run(owned.Dispose);
            run.Token.ThrowIfCancellationRequested();
            var report = await Comparison.Measure(owned, engine, file.Path, projector, message =>
            {
                if (!exiting) SetStatus(message + "   ·   Esc stops the test");
            }, run.Token, speedContext);
            run.Token.ThrowIfCancellationRequested();
            if (Workspace.SpeedKey(engine, file.Path, projector, speedContext) != key)
                throw new Notice("Files changed during the test. The results were discarded.");
            next = new(previous.Preference == SpeedMode.Turbo && !report.TurboReady ?
                SpeedMode.Standard : previous.Preference, report);
        }
        catch (Exception failure)
        {
            error = run.IsCancellationRequested ? "Comparison stopped." : Friendly(failure);
        }
        finally { Finish(); }
        if (exiting) return;
        if (restore) await LoadLocal(engine, file, projector, next);
        if (exiting || !LocalSpeedAvailable) return;
        if (error != null) { SetStatus(error, true); return; }
        if (Performance != next) return;
        SetStatus($"Comparison complete   ·   Recommended {next.Report!.Winner}   ·   Running {SpeedLabel}");
        RememberSpeed();
    }
}
