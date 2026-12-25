using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Reflection;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Threading;
using OracleWindows;

// A single, never-shown window keeps its dispatcher, search timer, draft and
// project index for the entire session. No profile or service is required.
internal static class Endurance
{
    const BindingFlags Private = BindingFlags.Instance | BindingFlags.NonPublic;

    static void Check(bool ok, string detail)
    {
        if (!ok) throw new InvalidOperationException("Endurance failed: " + detail);
    }

    static FieldInfo Field(object target, string name) => target.GetType().GetField(name, Private)
        ?? throw new MissingFieldException(target.GetType().Name, name);

    static T Read<T>(object target, string name) => Field(target, name).GetValue(target) is T value ? value
        : throw new InvalidOperationException($"Expected {target.GetType().Name}.{name} to contain {typeof(T).Name}");

    static void Call(MainWindow window, string name, params object[] args) =>
        (typeof(MainWindow).GetMethod(name, Private) ?? throw new MissingMethodException(nameof(MainWindow), name))
            .Invoke(window, args);

    static void Click(Button button)
    {
        Check(button.IsEnabled && button.Visibility == Visibility.Visible, $"unavailable button {button.Content}");
        button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent, button));
    }

    // The only request a cycle can make is a deliberately slow chat read.
    // A successful test requires the application's Stop action to cancel it.
    sealed class DelayedRead : HttpMessageHandler
    {
        internal string ExpectedPath = "";
        internal int Started, Cancelled, Unexpected, Failed;
        internal TaskCompletionSource? NextFailure;
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            if (request.Method != HttpMethod.Get || request.RequestUri?.PathAndQuery != ExpectedPath)
            {
                Interlocked.Increment(ref Unexpected);
                throw new InvalidOperationException("Unexpected request in offscreen session");
            }
            if (NextFailure is { } failure)
            {
                await failure.Task.WaitAsync(TimeSpan.FromSeconds(10), token).ConfigureAwait(false);
                Interlocked.Increment(ref Failed);
                return new HttpResponseMessage(System.Net.HttpStatusCode.ServiceUnavailable);
            }
            Interlocked.Increment(ref Started);
            try { await Task.Delay(Timeout.Infinite, token).ConfigureAwait(false); }
            catch (OperationCanceledException)
            {
                Interlocked.Increment(ref Cancelled);
                throw;
            }
            throw new InvalidOperationException("Delayed read unexpectedly completed");
        }
    }

    internal static void Run(int minutes)
    {
        ArgumentOutOfRangeException.ThrowIfNegative(minutes);
        Check(Application.Current is App { LayoutOnly: true }, "offscreen application required");
        var frame = new DispatcherFrame();
        Exception? failure = null;
        Dispatcher.CurrentDispatcher.BeginInvoke(new Action(async () =>
        {
            try { await Exercise(minutes); }
            catch (Exception error) { failure = error; }
            finally { frame.Continue = false; }
        }));
        Dispatcher.PushFrame(frame);
        if (failure != null) throw new InvalidOperationException("Offscreen session failed", failure);
        Check(!frame.Continue, "dispatcher stopped prematurely");
    }

    static DirectoryInfo CreateProfile()
    {
        foreach (string start in new[] { Environment.CurrentDirectory, AppContext.BaseDirectory })
            for (var root = new DirectoryInfo(start); root != null; root = root.Parent)
                if (File.Exists(Path.Combine(root.FullName, "Oracle.Windows.csproj")))
                {
                    var build = root.CreateSubdirectory(".build");
                    Check(!build.Attributes.HasFlag(FileAttributes.ReparsePoint), "unsafe build folder");
                    return build.CreateSubdirectory("endurance-" + Guid.NewGuid().ToString("N"));
                }
        throw new DirectoryNotFoundException("Run Endurance from the folder containing Oracle.Windows.csproj.");
    }

    static async Task Exercise(int minutes)
    {
        var profile = CreateProfile();
        using var http = new DelayedRead();
        try
        {
            var w = new MainWindow(new Workspace(profile.FullName), 19483, http);
            var now = DateTimeOffset.Now;
            var projects = Enumerable.Range(1, 12).Select(i => new OracleProject(i.ToString("x16"),
                $"Atlas {i:00}", "Field notes and observations", i, i <= 3 ? 74 : 7, now.AddHours(-i), i == 1)).ToArray();
            var chats = projects.SelectMany((p, index) => Enumerable.Range(1, p.Chats).Select(i =>
                new OracleChatSummary((1000 + index * 100 + i).ToString("x16"), $"Observation {i:000}",
                    p.Id, now.AddMinutes(-i), i == 1, "chat"))).Concat(Enumerable.Range(1, 10).Select(i =>
                new OracleChatSummary((5000 + i).ToString("x16"), $"Personal note {i}", "", now.AddHours(-i), false, "chat"))).ToArray();
            foreach (var flag in new[] { "loaded", "connected", "projectsAvailable", "chatsAvailable" })
                Field(w, flag).SetValue(w, true);
            Field(w, "projects").SetValue(w, projects);
            Field(w, "summaries").SetValue(w, chats);
            Call(w, "IndexChats");
            Call(w, "OpenConversation", new Conversation { ServiceId = "", Search = false });

            var session = new Session(w, http, projects, chats, minutes == 0);
            var clock = Stopwatch.StartNew();
            var target = TimeSpan.FromMinutes(minutes);
            var nextSample = TimeSpan.FromSeconds(30);
            int cycles = 0;
            Console.WriteLine($"Project endurance started ({minutes} min, 0 means one smoke cycle).");
            try
            {
                do
                {
                    await session.Cycle(cycles++);
                    if (clock.Elapsed >= nextSample)
                    {
                        session.Sample(clock.Elapsed, cycles);
                        nextSample = clock.Elapsed + TimeSpan.FromMinutes(1);
                    }
                } while (clock.Elapsed < target);
                session.Finish(clock.Elapsed, cycles);
                Check(!profile.EnumerateFileSystemInfos().Any(), "unexpected profile writes");
                w.Draft.Clear();
                w.Close();
            }
            catch (Exception ex)
            {
                throw new InvalidOperationException($"Cycle {cycles}, {clock.Elapsed:g}, {session.Step}", ex);
            }
        }
        finally { profile.Delete(); } // Nonrecursive, must be empty.
    }

    sealed class Session(MainWindow w, DelayedRead http, OracleProject[] projects, OracleChatSummary[] chats, bool smoke)
    {
        internal string Step = "startup";
        readonly Queue<WeakReference> detached = new();
        readonly DispatcherTimer pace = new(DispatcherPriority.Background);

        // Yield to WPF between actions. In smoke mode skip the human-scale
        // pauses but still wait for the actual debounce and cancellation.
        Task Pause(int milliseconds = 420)
        {
            var tick = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            void Resume(object? sender, EventArgs args)
            {
                pace.Stop();
                pace.Tick -= Resume;
                tick.SetResult();
            }
            pace.Tick += Resume;
            pace.Interval = TimeSpan.FromMilliseconds(smoke ? 15 : milliseconds);
            pace.Start();
            return tick.Task;
        }

        async Task Until(Func<bool> ready)
        {
            var timeout = Stopwatch.StartNew();
            while (!ready())
            {
                Check(timeout.Elapsed < TimeSpan.FromSeconds(12), "timeout during " + Step);
                await Pause(50);
            }
        }

        void Resize(int width, int height)
        {
            w.Surface.Measure(new Size(width, height));
            w.Surface.Arrange(new Rect(0, 0, width, height));
            w.Surface.UpdateLayout();
            Check(!w.IsVisible && !w.IsLoaded && w.Surface.ActualWidth == width && w.Surface.ActualHeight == height,
                $"offscreen layout at {width} x {height}");
        }

        ProjectPage Browse()
        {
            w.Navigate("projects");
            var page = w.Pages.Content as ProjectPage ?? throw new InvalidOperationException("Project library did not open");
            Check(page.SelectedId == "" && Read<TextBox>(page, "filter").Text == "" &&
                Read<UniformGrid>(page, "results").Children.Count == projects.Length, "state carried into fresh library");
            detached.Enqueue(new WeakReference(page));
            while (detached.Count > 96) detached.Dequeue();
            return page;
        }

        internal async Task Cycle(int cycle)
        {
            Step = "sidebar search";
            var project = projects[cycle % 3];
            string draft = $"Unsent note {cycle}";
            w.Draft.Text = draft;
            Resize(1366, 768);
            w.Filter.Text = "Discard this query";
            w.Filter.Text = project.Name;
            var debounce = Read<DispatcherTimer>(w, "filterDelay");
            Check(debounce.IsEnabled, "history debounce never started");
            await Until(() => !debounce.IsEnabled);
            Check(w.History.Items.Count == project.Chats &&
                w.History.Items.Cast<HistoryRow>().All(r => r.Chat.ProjectId == project.Id), "stale or mixed search results");
            w.Filter.Clear();
            Check(w.History.Items.Count == 10 && w.History.Items.Cast<HistoryRow>().All(r => r.Chat.ProjectId == ""),
                "project chats leaked into general history");
            await Pause();

            Step = "library and paging";
            var page = Browse();
            var results = Read<UniformGrid>(page, "results");
            var filter = Read<TextBox>(page, "filter");
            var back = Read<Button>(page, "returnButton");
            var more = Read<Button>(page, "more");
            var start = Read<Button>(page, "start");
            Button OnlyRow() => results.Children.Count == 1 && results.Children[0] is Button button
                ? button : throw new InvalidOperationException($"Expected one filtered result, found {results.Children.Count}");
            Resize(3440, 1440);
            Check(results.Columns == 3, "ultrawide library layout");
            await Pause();
            filter.Text = project.Name;
            Click(OnlyRow());
            Check(page.SelectedId == project.Id && filter.Text == "" && results.Children.Count == 36, "first chat page");
            Resize(1366, 768);
            await Pause();
            Click(more);
            Check(results.Children.Count == 72, "second chat page");
            Click(more);
            Check(results.Children.Count == project.Chats && more.Visibility == Visibility.Collapsed, "last chat page");
            await Pause();

            Step = "refresh and recovery";
            filter.Text = "Observation 074";
            var target = chats.Single(c => c.ProjectId == project.Id && c.Title == filter.Text);
            Check(Equals(OnlyRow().Tag, target.Id), "wrong chat after filtering");
            page.RefreshData(projects, chats, true, true, true);
            Check(!OnlyRow().IsEnabled && !start.IsEnabled, "actions still available mid-refresh");
            await Pause();
            page.RefreshData(projects, chats, false, false, false);
            Check(!OnlyRow().IsEnabled && !start.IsEnabled, "stale chat available after failed refresh");
            page.RefreshData(projects.Where(p => p.Id != project.Id).ToArray(), chats, true, true, false);
            Check(page.SelectedId == project.Id && Equals(OnlyRow().Tag, target.Id) && !start.IsEnabled,
                "missing metadata lost project identity");
            await Pause();
            var recovered = chats.Select(c => c == target ? c with { Title = c.Title + " revised" } : c).ToArray();
            page.RefreshData(projects, recovered, true, true, false);
            Check(page.SelectedId == project.Id && filter.Text == target.Title && start.IsEnabled && OnlyRow().IsEnabled &&
                AutomationProperties.GetName(OnlyRow()).Contains("revised"), "recovery did not apply refreshed title in place");
            Click(back);
            Check(page.SelectedId == "" && filter.Text == project.Name && Equals(OnlyRow().Tag, project.Id), "lost library filter");
            Resize(488, 610);
            Check(results.Columns == 1, "compact library layout");
            await Pause();

            Step = "replace project view";
            var replacement = Browse();
            Check(replacement != page, "library was not replaced");
            Resize(1366, 768);
            Read<TextBox>(replacement, "filter").Text = project.Name;
            var grid = Read<UniformGrid>(replacement, "results");
            Click(grid.Children.OfType<Button>().Single());
            Read<TextBox>(replacement, "filter").Text = target.Title;
            await Pause();

            Step = "cancel chat navigation";
            http.ExpectedPath = "/api/chats/" + target.Id;
            Click(grid.Children.OfType<Button>().Single());
            Check(http.Started == cycle + 1, "expected a single pending chat read");
            await Pause();
            w.Navigate("projects");
            Check(w.Pages.Content == replacement, "navigation replaced a busy page");
            Call(w, "StopOperation");
            var operation = Field(w, "operation");
            await Until(() => operation.GetValue(w) == null);
            Check(http.Unexpected == 0 && http.Cancelled == cycle + 1 && w.Draft.Text == draft,
                "unexpected request, cancelled read did not reach transport or draft was lost");
            Check(w.Pages.Content == replacement && replacement.SelectedId == project.Id &&
                Read<TextBox>(replacement, "filter").Text == target.Title, "Stop lost project or search");
            Check(Read<TextBlock>(replacement, "notice").Text.Contains("Stopped."), "missing stop reminder");

            Step = "retry interrupted chat";
            http.NextFailure = new(TaskCreationOptions.RunContinuationsAsynchronously);
            Click(grid.Children.OfType<Button>().Single());
            Check(operation.GetValue(w) != null, "retry never started");
            bool leave = cycle % 2 == 1;
            if (leave) Click(Read<Button>(replacement, "returnButton"));
            await Pause();
            http.NextFailure.SetResult();
            await Until(() => operation.GetValue(w) == null);
            http.NextFailure = null;
            Check(http.Failed == cycle + 1 && w.Pages.Content == replacement && w.Draft.Text == draft,
                "failed read closed the project or discarded a draft");
            if (leave)
                Check(replacement.SelectedId == "" && !Read<TextBlock>(replacement, "notice").Text.Contains("F5"),
                    "late failure disrupted the project list");
            else
                Check(replacement.SelectedId == project.Id && Read<TextBox>(replacement, "filter").Text == target.Title &&
                    Read<TextBlock>(replacement, "notice").Text.Contains("F5"), "retry lost filter or failed silently");
            Call(w, "Back");
            Check(w.Pages.Content == null && w.Stage.Visibility == Visibility.Visible, "chat surface did not recover");
            var fresh = Browse();
            Click(Read<Button>(fresh, "returnButton"));
            Check(w.Pages.Content == null && w.Draft.Text == draft, "back from replacement lost draft");
            Resize(1366, 768);
            await Pause();
        }

        // Compare steady-state samples after warmup, outside the async cycle
        // that held the previous page tree. A single peak is not a leak.
        const long MiB = 1L << 20;
        long baseline, privateBaseline;
        int samples, highMemory, highPrivate, retained, privateSamples;

        internal void Sample(TimeSpan elapsed, int cycles)
        {
            long live = GC.GetTotalMemory(forceFullCollection: true);
            if (++samples == 1) baseline = live;
            int old = detached.Take(Math.Max(0, detached.Count - 6)).Count(reference => reference.IsAlive);
            highMemory = live > baseline + 64 * MiB ? highMemory + 1 : 0;
            retained = old > 3 ? retained + 1 : 0;
            string processReading = "private memory unavailable";
            try
            {
                using var process = Process.GetCurrentProcess();
                long bytes = process.PrivateMemorySize64;
                if (bytes > 0)
                {
                    if (++privateSamples == 1) privateBaseline = bytes;
                    highPrivate = bytes > privateBaseline + 256 * MiB ? highPrivate + 1 : 0;
                    processReading = $"private {bytes / MiB} MiB";
                }
            }
            catch (Exception ex) when (ex is InvalidOperationException or System.ComponentModel.Win32Exception
                or NotSupportedException) { /* Report a missing sample, never a zero-byte success. */ }
            Console.WriteLine($"Project endurance {elapsed:g}, cycles {cycles}, managed {live / MiB} MiB, " +
                $"growth {(live - baseline) / MiB} MiB, {processReading}, older pages still reachable {old}, sample {samples}.");
            Check(retained < 2, "detached project views stayed reachable across collections");
            Check(highMemory < 3, "managed memory remained more than 64 MiB above warmup for three samples");
            Check(highPrivate < 3, "private memory remained more than 256 MiB above warmup for three samples");
        }

        internal void Finish(TimeSpan elapsed, int cycles)
        {
            string memory = samples < 4 || privateSamples != samples || highMemory != 0 || highPrivate != 0 || retained != 0
                ? "Memory inconclusive (need four samples and a stable final reading)."
                : "Managed memory, process memory and detached-page checks passed.";
            Console.WriteLine($"Completed {cycles} project cycles in {elapsed:g}, {http.Cancelled} cancelled reads, {http.Failed} handled outages. {memory}");
        }
    }
}
