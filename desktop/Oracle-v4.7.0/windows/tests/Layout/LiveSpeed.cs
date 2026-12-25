using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using System.Windows;
using System.Windows.Threading;
using OracleWindows;

// Opt-in only. No existing chats, settings, server, web search or desktop window.
internal static class LiveSpeed
{
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;

    static void Check(bool ok, string reason)
    {
        if (!ok) throw new InvalidOperationException("Live speed check failed: " + reason);
    }

    static FieldInfo Field(object owner, string name) => owner.GetType().GetField(name, Private)
        ?? throw new MissingFieldException(owner.GetType().Name, name);

    internal static void Run(bool qwen = false)
    {
        Check(Application.Current is App { LayoutOnly: true }, "offscreen application required");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(qwen); }
            catch (Exception error) { failure = error; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw failure;
    }

    // Retain a separate handle to each observed child, never a process found
    // by name. LocalServer disposes its own Process object between modes.
    sealed class Children : IDisposable
    {
        readonly LocalServer server;
        readonly Lock lifecycle;
        readonly FieldInfo child;
        readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromMilliseconds(200) };
        readonly List<Process> observed = [];
        readonly HashSet<int> ports = [];
        Process? previous;
        Exception? failure;
        internal int Count => observed.Count;

        internal Children(LocalServer owner)
        {
            server = owner;
            lifecycle = (Lock)Field(owner, "lifecycle").GetValue(owner)!;
            child = Field(owner, "child");
            timer.Tick += (_, _) =>
            {
                try { Sample(); }
                catch (Exception error) { failure = error; timer.Stop(); }
            };
            timer.Start();
        }

        internal void Sample()
        {
            if (failure != null) throw failure;
            lock (lifecycle)
            {
                if (child.GetValue(server) is not Process current || ReferenceEquals(current, previous)) return;
                Check(observed.All(p => p.HasExited), "overlapping model processes");
                Check(!current.HasExited && server.Port > 0, "child exited before loading");
                var handle = Process.GetProcessById(current.Id);
                observed.Add(handle);
                _ = handle.SafeHandle; // Bind to this child before Windows can reuse its ID.
                ports.Add(server.Port);
                previous = current;
            }
        }

        internal async Task VerifyStopped()
        {
            timer.Stop();
            Check(!server.Running && server.Port == 0 && !server.CrashCleanupEnabled, "model still active after close");
            Check(observed.All(p => p.HasExited), "an earlier child survived shutdown");
            foreach (int port in ports)
            {
                var endpoint = new OracleService(port);
                for (int n = 0; n < 30 && endpoint.Listening() == true; n++) await Task.Delay(100);
                Check(endpoint.Listening() == false, "an engine port was not released");
            }
            if (failure != null) throw failure;
        }

        public void Dispose()
        {
            timer.Stop();
            foreach (var process in observed) process.Dispose();
        }
    }

    static DirectoryInfo Scratch()
    {
        foreach (string start in new[] { Environment.CurrentDirectory, AppContext.BaseDirectory })
            for (var root = new DirectoryInfo(start); root != null; root = root.Parent)
                if (File.Exists(Path.Combine(root.FullName, "Oracle.Windows.csproj")))
                {
                    var build = root.CreateSubdirectory(".build");
                    Check(!build.Attributes.HasFlag(FileAttributes.ReparsePoint), "unsafe build directory");
                    return build.CreateSubdirectory("live-speed-" + Guid.NewGuid().ToString("N"));
                }
        throw new DirectoryNotFoundException("Run the speed check from the Windows project folder.");
    }

    static async Task Exercise(bool qwen)
    {
        var catalog = ModelLibrary.Installed();
        if (catalog.Engine == null) throw new InvalidOperationException("Missing qualified engine.");
        using (var engine = File.OpenRead(catalog.Engine))
            Check(Convert.ToHexString(SHA256.HashData(engine)) == "BB0D9ECFC7AA81C6CF2E8C8E2DE4982B784339835B062EFA1BEBE75396380264",
                "expected the qualified b13560-cuda engine");
        LocalModel? model;
        if (qwen)
        {
            var file = new FileInfo(Path.Combine(Environment.CurrentDirectory, ".build", "speed-fixture",
                "qwen2.5-1.5b-instruct-q4_k_m.gguf"));
            using var input = file.OpenRead();
            Check(Convert.ToHexString(SHA256.HashData(input)) == "6A1A2EB6D15622BF3C96857206351BA97E1AF16C30D7A74EE38970E434E9407E",
                "expected the official Qwen 2.5 1.5B test model");
            model = new(file.FullName, file.Length, null);
        }
        else
        {
            model = catalog.Files.FirstOrDefault(m => Path.GetFileName(m.Path) == "gemma-4-E4B-it-Q4_K_M.gguf");
            if (model?.Projector == null) throw new InvalidOperationException("Missing Gemma E4B or vision projector.");
        }
        string key = Workspace.SpeedKey(catalog.Engine, model.Path, model.Projector);
        var root = Scratch();
        try
        {
            var db = new Workspace(root.FullName);
            var w = new MainWindow(db);
            using var server = (LocalServer)Field(w, "owned").GetValue(w)!;
            using var children = new Children(server);
            Field(w, "loaded").SetValue(w, true);
            Field(w, "options").SetValue(w, new Options(SearchDefault: false, Temperature: 0, Limit: 512));
            var chat = new Conversation { Search = false };
            typeof(MainWindow).GetMethod("OpenConversation", Private)!.Invoke(w, [chat]);

            void Ready(SpeedMode preference, SpeedMode active)
            {
                children.Sample();
                Check(!w.IsVisible && !w.IsLoaded && server.OwnsEndpoint() && w.Web.IsChecked == false &&
                    w.Models.SelectedItem is Model { Id: "oracle-local" } && (bool)Field(w, "sessionVision").GetValue(w)! == !qwen,
                    "expected the selected local model and correct vision state");
                Check(w.Performance.Preference == preference && w.ActiveSpeed == active && w.Performance.Effective == active,
                    $"expected {preference} running {active}");
            }

            await w.StartLocal(catalog.Engine, model, model.Projector);
            Ready(SpeedMode.Standard, SpeedMode.Standard);
            Check(w.Performance.Report == null, "new workspace inherited a benchmark");
            await w.ApplySpeed(SpeedMode.Turbo);
            Ready(SpeedMode.Standard, SpeedMode.Standard);
            await w.ApplySpeed(SpeedMode.Adaptive);
            Ready(SpeedMode.Adaptive, SpeedMode.Standard);
            await w.ApplySpeed(SpeedMode.Standard);
            Ready(SpeedMode.Standard, SpeedMode.Standard);
            Check(children.Count == 1, "unmeasured fallback needlessly reloaded the engine");

            await w.CompareSpeed();
            Ready(SpeedMode.Standard, SpeedMode.Standard);
            var report = w.Performance.Report ?? throw new InvalidOperationException("No completed speed comparison.");
            foreach (var row in report.Rows.OrderBy(r => r.Mode))
                Console.WriteLine(FormattableString.Invariant(
                    $"{row.Mode}: runs={row.Runs} tokens/s={row.TokensPerSecond:F2} first_ms={row.FirstMs:F1} total_ms={row.TotalMs:F1} peak_MiB={row.PeakBytes / 1048576.0:F1} lower_gain={row.ConservativeGain:P1}"));
            Check(report.Valid && report.Rows.Select(r => r.Mode).Order().SequenceEqual(
                new[] { SpeedMode.Standard, SpeedMode.Eco, SpeedMode.Fast, SpeedMode.Turbo }) &&
                report.Rows.All(r => r.ConservativeGain.HasValue && r.Runs == 6 && r.PeakBytes > 0 && r.FirstMs > 0 && r.TotalMs >= r.FirstMs &&
                    r.TokensPerSecond > 0 && double.IsFinite(r.FirstMs + r.TotalMs + r.TokensPerSecond)),
                "four complete benchmark rows required");
            Check(children.Count >= 6 && chat.Turns.Count == 0 && db.History().Count == 0,
                "comparison did not isolate all modes and restore the model");

            await w.ApplySpeed(SpeedMode.Fast);
            Ready(SpeedMode.Fast, SpeedMode.Fast);
            w.Draft.Text = "What is 13 plus 9? Reply with the number only.";
            await w.Ask(false);
            Check(chat.Turns.Count == 2 && chat.Turns[1].Role == "assistant" &&
                chat.Turns[1].Text.Trim().Trim('*', '.', ' ', '\u0060') == "22", "incorrect Fast reply");
            const string draft = "Keep this synthetic draft across model switches.";
            w.Draft.Text = draft;
            await w.ApplySpeed(SpeedMode.Adaptive);
            Ready(SpeedMode.Adaptive, report.Winner);

            void CheckSaved()
            {
                var stored = new Workspace(root.FullName).LoadSpeed(key);
                Check(stored.Preference == SpeedMode.Adaptive && stored.Effective == report.Winner &&
                    stored.Report != null && stored.Report.Rows.SequenceEqual(report.Rows),
                    "saved recommendation or measurements changed");
                Check(w.Performance.Report?.Rows.SequenceEqual(report.Rows) == true &&
                    w.Draft.Text == draft && chat.Draft == draft && chat.Turns.Count == 2,
                    "switching lost the draft, conversation or comparison");
                string path = Path.Combine(root.FullName, "speed-" + key + ".json");
                Check(File.ReadAllBytes(path).SequenceEqual(JsonSerializer.SerializeToUtf8Bytes(stored)),
                    "unexpected data in speed record");
            }
            CheckSaved();

            // Cancel once the benchmark has replaced the current engine.
            // Restoration must keep the previous complete report and draft.
            int before = children.Count;
            var comparison = w.CompareSpeed();
            var timeout = Stopwatch.StartNew();
            while (!comparison.IsCompleted && children.Count == before && timeout.Elapsed < TimeSpan.FromSeconds(45))
            {
                await Task.Delay(100);
                children.Sample();
            }
            bool replaced = !comparison.IsCompleted && children.Count > before;
            if (!comparison.IsCompleted) typeof(MainWindow).GetMethod("StopOperation", Private)!.Invoke(w, null);
            await comparison;
            Check(replaced, "comparison did not reach a cancellable replacement");
            Ready(SpeedMode.Adaptive, report.Winner);
            CheckSaved();

            int prior = children.Count;
            await w.StartLocal(catalog.Engine, model, model.Projector);
            Ready(SpeedMode.Adaptive, report.Winner);
            Check(children.Count > prior, "persisted profile was not exercised on reload");
            CheckSaved();
            w.Draft.Clear();
            w.Close();
            await children.VerifyStopped();
            Console.WriteLine($"Adaptive={report.Winner} TurboReady={report.TurboReady} released_children={children.Count}");
        }
        finally
        {
            foreach (var file in root.GetFiles()) file.Delete();
            root.Delete();
        }
    }
}
