using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;

namespace OracleWindows;

public partial class MainWindow
{
    async Task ReadModels()
    {
        if (!loaded || Busy) return;
        if (UsingService) { await RefreshIndex(true); return; }
        var last = session != null ? "oracle-local" : Selected?.Id ?? options.Model;
        var run = Begin("Checking local models…");
        readingModels = true;
        try
        {
            Models.ItemsSource = null;
            Intro.Text = "Checking the connection…";
            if (session == null && new OracleService(api.Port).Listening() == false)
                throw new Notice($"No server on port {api.Port}. Start a local model or check Connection settings.");
            var list = await api.Models(run.Token);
            run.Token.ThrowIfCancellationRequested();
            if (exiting) return;
            if (!options.AllowHelpers || !api.Java) list.RemoveAll(m => m.Remote);
            if (session != null) list = list.Where(m => m.Id == "oracle-local").Select(m => m with { Label = session.Label }).ToList();
            Models.ItemsSource = list;
            ModelSuggestions(list);
            Models.SelectedItem = Model.Resolve(list, last);
            if (list.Count == 0) throw new Notice("No available models. Open Local models or Connection settings.");
            if (Selected == null)
            {
                Lamp.Fill = B("Warn");
                Intro.Text = "Select a model for this conversation. You can switch later.";
                SetStatus(last.Length > 0 ? "Your previous model is unavailable. Choose another to continue." : "Select a model before sending.", last.Length > 0);
            }
            else
            {
                if (!current.Temporary && session == null) options = options with { Model = Selected.Id };
                Ready();
            }
        }
        catch (Exception ex)
        {
            Lamp.Fill = B("Warn");
            Intro.Text = library.Files.Count > 0 && library.Engine != null ? "Choose an installed model to chat offline on this PC." : "Choose a local model or connect to a running server.";
            bool first = ex is Notice && session == null && !db.Configured && !api.Java && api.Port == 8080 && !run.IsCancellationRequested;
            SetStatus(first ? "Chats stay on this PC   ·   Review web searches before sharing" : run.IsCancellationRequested ? "Stopped." : Friendly(ex), !first);
        }
        finally { readingModels = false; Finish(); }
    }
    void Ready()
    {
        Lamp.Fill = B("Mint");
        Connection.Text = session != null ? "This PC" : Selected?.Remote == true ? "Paired model" :
            api.Java && options.AllowHelpers ? "Java + helpers" : api.Java ? "Oracle Java" :
            api.Port == workspacePort ? "Oracle API" : "Local server";
        if (session != null) Connection.Text += " · " + SpeedLabel;
        Models.ToolTip = Selected == null ? "Choose the model for direct replies" : $"{Selected.Label}   ·   {Connection.Text}";
        Intro.Text = session != null ? session.Label + (sessionVision && Selected?.Vision != false ? "   ·   Text and photos" : "   ·   Text only") :
            Selected?.Remote == true ? "Paired model   ·   " + Selected.Label : Selected?.Label + "   ·   " + (api.Java ? "Oracle Java" : api.Port == workspacePort ? "Oracle service" : "Local server");
        SetStatus(current.Temporary ? "Temporary chat   ·   No local history. Your server may keep records." :
            session == null && api.Port == workspacePort ? "Oracle may share computation with paired machines. Choose Local models for PC-only inference." :
            api.Java && options.AllowHelpers ? "Paired models may receive messages and photos. Check Machines before sharing." :
            Selected?.Remote == true ? "This model is on a paired machine." : "Saved locally   ·   Enter to send   ·   Shift+Enter for a new line");
    }
    async void Reload(object? sender, RoutedEventArgs? e)
    {
        if (Busy) return;
        var requested = current;
        await RefreshIndex(true);
        // Refresh may finish after the user opened a project, model picker or another chat.
        if (exiting || Busy || current != requested || OnPage) return;
        if (UsingService && connected && current.ServiceId is { Length: > 0 } id) OpenShared(id);
        else if (!UsingService) await ReadModels();
    }
    void ModelChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!loaded || UsingService) return;
        Models.ToolTip = Selected?.Label;
        if (!readingModels && Selected != null && session == null && !current.Temporary)
        {
            Ready(); options = options with { Model = Selected.Id };
            if (!SaveSettings(options)) SetStatus("This model choice is temporary. Check your local storage.", true);
        }
        else if (!readingModels && current.Temporary && Selected != null) Ready();
        Controls();
    }
    bool SaveSettings(Options value)
    {
        try { db.Save(value); return true; }
        catch { SetStatus("Settings could not be saved. No changes applied. Check your local storage.", true); return false; }
    }
    // Global appearance can change from any conversation. A direct-chat preference
    // must never grant web access to the service or change a reviewed draft.
    internal static bool UpdateDirectSearch(Conversation chat, Options before, Options after) =>
        chat.ServiceId == null && !chat.Temporary && !chat.Earlier && !chat.Archived &&
        chat.Turns.Count == 0 && chat.Draft.Length == 0 && chat.PendingImage == null &&
        chat.Search == null && before.SearchDefault != after.SearchDefault;

    void DescribeSettings(object sender, ToolTipEventArgs e) =>
        ConnectionSettings.ToolTip = $"Connection, privacy and reading  ·  Ctrl+,\nLocal connection   {Endpoint.Text}";

    async void Settings(object? sender, RoutedEventArgs? e)
    {
        if (Busy || !loaded) { SetStatus("Stop the current operation before changing the server."); return; }
        var persisted = savedTextSize is int baseline ? options with { TextSize = baseline } : options;
        var window = new OptionsSheet(this, persisted, session != null, UsingService);
        if (window.ShowDialog() != true) return;
        if (!SaveSettings(window.Result)) return;
        if (UpdateDirectSearch(current, options, window.Result))
            Web.IsChecked = window.Result.SearchDefault;
        bool changeDirect = !window.KeepChild && (session != null || window.Result.Port != options.Port ||
            window.Result.Java != options.Java || window.Result.AllowHelpers != options.AllowHelpers);
        bool resize = options.TextSize != window.Result.TextSize;
        savedTextSize = null;
        bool scanAgain = !(options.ModelFolders ?? []).SequenceEqual(window.Result.ModelFolders ?? [], StringComparer.OrdinalIgnoreCase);
        options = window.Result;
        if (scanAgain) _ = ReadLocalCatalog();
        if (resize) RenderMessages(follow ? null : Reader.VerticalOffset);
        else ApplyAtmosphere();
        if (window.Engine != null && window.Model != null)
        {
            await StartLocal(window.Engine, new LocalModel(window.Model, 0, null), null);
            return;
        }
        if (changeDirect && !ReleaseLocal()) return;
        if (UsingService)
        {
            // ChangeApi updates the direct endpoint's controls. Restore the route
            // actually used by this chat even when the service is disconnected.
            ServiceReady();
            Controls();
            if (connected && toolsState?.Current != null)
                SetStatus("Settings saved. This Oracle chat still uses " + Connection.Text + ".");
            return;
        }
        if (changeDirect || Selected == null) await ReadModels();
        else SetStatus("Settings saved. The selected model is unchanged.");
    }
    async void Library(object? sender, RoutedEventArgs? e)
    {
        if (Busy || !loaded) return;
        var scan = Begin("Checking local model folders…");
        try
        {
            var roots = options.ModelFolders;
            library = await Task.Run(() => ModelLibrary.Installed(roots));
            if (exiting || scan.IsCancellationRequested) return;
        }
        catch { SetStatus("Could not read the model folders. Choose files in Settings.", true); return; }
        finally { Finish(); }
        if (UsingService) ServiceReady();
        else SetStatus(Selected == null ? "Choose a model to get started." : "Connected   ·   " + Selected.Label);
        var sheet = new LibrarySheet(this, library, session != null, session, sessionVision, session != null && owned.OwnsEndpoint());
        if (sheet.ShowDialog() != true) return;
        if (sheet.UseSettings) { Settings(null, null); return; }
        if (sheet.Unload) { if (ReleaseLocal()) await ReadModels(); return; }
        if (sheet.Selection != null && library.Engine != null)
            await StartLocal(library.Engine, sheet.Selection, sheet.Projector);
    }
    bool ReleaseLocal()
    {
        try { owned.Dispose(); } catch { SetStatus("The local model could not be stopped.", true); return false; }
        session = null; sessionVision = false;
        speedEngine = speedKey = null; speedProjector = null;
        Performance = new(); ActiveSpeed = SpeedMode.Standard;
        ChangeApi(new(options.Port, options.Java));
        return true;
    }
    bool startingLocal;
    internal Task StartLocal(string engine, LocalModel file, string? projector) =>
        LoadLocal(engine, file, projector, null);

    async Task LoadLocal(string engine, LocalModel file, string? projector, SpeedChoice? requested)
    {
        if (!loaded || Busy) return;
        if (UsingService)
        {
            var local = new Conversation();
            startingLocal = true;
            try { OpenConversation(local); } finally { startingLocal = false; }
            if (current != local || Busy) return;
        }
        if (session != null && owned.OwnsEndpoint())
        {
            var check = Begin("Checking the replacement files before unloading…");
            try
            {
                await LocalServer.ValidateFilesAsync(engine, file.Path, projector, check.Token);
                if (exiting || check.IsCancellationRequested) return;
            }
            catch (Exception error)
            {
                SetStatus(check.IsCancellationRequested ? "Stopped. Kept the current model." :
                    Friendly(error) + " The current model was kept.", true);
                return;
            }
            finally { Finish(); }
        }
        if (!ReleaseLocal()) return;
        var run = Begin("Loading " + file.Label + " on this PC   ·   Esc to stop");
        Intro.Text = "Loading your local model…";
        bool fallback = false;
        try
        {
            int context = options.ContextSize;
            var key = await Task.Run(() => Workspace.SpeedKey(engine, file.Path, projector, context), run.Token);
            var choice = requested ?? (current.Temporary ? new SpeedChoice() : db.LoadSpeed(key));
            Gateway child;
            try { child = await owned.Start(engine, file.Path, run.Token, projector, choice.Effective, context); }
            catch (Notice) when (choice.Effective != SpeedMode.Standard && !run.IsCancellationRequested && !exiting)
            {
                choice = new SpeedChoice();
                fallback = true;
                SetStatus("Speed option unavailable. Loading Standard…");
                child = await owned.Start(engine, file.Path, run.Token, projector, contextSize: context);
            }
            if (exiting || run.IsCancellationRequested) { child.Dispose(); owned.Dispose(); return; }
            session = file; sessionVision = projector != null;
            speedEngine = engine; speedProjector = projector; speedKey = key; speedContext = context;
            Performance = choice; ActiveSpeed = choice.Effective;
            ChangeApi(child);
        }
        catch (Exception ex)
        {
            Intro.Text = "Choose a local model or another connection.";
            SetStatus(run.IsCancellationRequested ? "Loading stopped." : Friendly(ex), true); return;
        }
        finally { Finish(); }
        await ReadModels();
        if (!exiting)
        {
            if (fallback) SetStatus("The selected speed mode couldn’t load. Standard is running. Check + → Speed.", true);
            Draft.Focus();
        }
    }
    void Full(object? sender, RoutedEventArgs? e) =>
        Navigate(sender is Button { Tag: string page } ? page : "tools");
    void ChooseChatRoute(object sender, RoutedEventArgs e)
    {
        if (!loaded || Busy || sender is not Button button) return;
        var menu = new ContextMenu
        {
            Style = (Style)FindResource("Commands"),
            PlacementTarget = button,
            Placement = System.Windows.Controls.Primitives.PlacementMode.Bottom,
            Background = B("Panel"), Foreground = B("Ink"), BorderBrush = B("Edge"),
            Padding = new Thickness(5)
        };
        void Route(string title, string detail, string page)
        {
            var item = new MenuItem { Header = title, ToolTip = detail, Padding = new Thickness(8) };
            System.Windows.Automation.AutomationProperties.SetHelpText(item, detail);
            item.Click += (_, _) => Navigate(page);
            menu.Items.Add(item);
        }
        Route("New Oracle chat", "Use the Oracle service and its model selection.", "service");
        Route("New direct chat", "Use the local model or server from Direct chats in Settings.", "local");
        menu.IsOpen = true;
    }
    void MonitorSession(object? sender, RoutedEventArgs? e)
    {
        if (!loaded) return;
        SessionInfo Snapshot() => new((UsingService ? toolsState?.Current?.Name : Selected?.Label) ?? "No model selected", Connection.Text + "   ·   " + Endpoint.Text,
            Busy ? "Working" : (UsingService ? toolsState?.Current != null : Selected != null) ? "Ready" : "Idle", Activity.Text, owned.MemoryBytes,
            UsingService ? "Oracle service   ·   " + (toolsState?.Current?.Destination ?? "No model") :
            session != null ? sessionVision ? "Text and photos   ·   Offline engine" : "Text only   ·   Offline engine" :
            api.Java && options.AllowHelpers ? "Paired helper routing allowed" : "Server managed separately");
        var monitor = new SessionSheet(this, Snapshot);
        if (monitor.ShowDialog() == true) Navigate("machines");
    }
    void Sample(object? sender, EventArgs e)
    {
        if (!IsVisible || WindowState == WindowState.Minimized) return;
        try
        {
            using var process = Process.GetCurrentProcess();
            long now = Stopwatch.GetTimestamp();
            var time = process.TotalProcessorTime;
            if (previousSample != 0)
            {
                var pct = Math.Clamp(100 * (time - previousTime).TotalSeconds / (Stopwatch.GetElapsedTime(previousSample, now).TotalSeconds * Environment.ProcessorCount), 0, 100);
                samples.Enqueue(pct);
                if (samples.Count > 25) samples.Dequeue();
                LoadGraph.Points = new PointCollection(samples.Select((v, i) => new Point(72 - (samples.Count - 1 - i) * 3, 20 - 1.85 * Math.Sqrt(v))));
                Activity.Text = $"{(Busy ? "Working" : "Idle")}    ·    App CPU {pct:0.0}%";
            }
            previousTime = time; previousSample = now;
        }
        catch { activityTimer.Stop(); Activity.Text = "Open Monitor"; }
    }
    async void Machines(object? sender, RoutedEventArgs? e)
    {
        if (!loaded || Busy) { SetStatus("Finish the current operation before opening Machines."); return; }
        if (!api.Java || UsingService) { Navigate("machines"); return; }
        var sheet = new MachinesSheet(this, api); sheet.ShowDialog();
        if (sheet.Changed) await ReadModels();
    }
}
