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
        await RefreshIndex(true);
        if (UsingService && current.ServiceId is { Length: > 0 } id) OpenShared(id);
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
    async void Settings(object? sender, RoutedEventArgs? e)
    {
        if (Busy || !loaded) { SetStatus("Stop the current operation before changing the server."); return; }
        var persisted = savedTextSize is int baseline ? options with { TextSize = baseline } : options;
        var window = new OptionsSheet(this, persisted, session != null);
        if (window.ShowDialog() != true) return;
        if (!SaveSettings(window.Result)) return;
        if (!current.Temporary && current.Turns.Count == 0 && current.Draft.Length == 0 && options.SearchDefault != window.Result.SearchDefault)
            Web.IsChecked = window.Result.SearchDefault;
        savedTextSize = null;
        options = window.Result;
        RenderChat();
        if (window.KeepChild) { SetStatus("Settings saved. The loaded model is unchanged."); return; }
        if (window.Engine != null && window.Model != null)
        {
            await StartLocal(window.Engine, new LocalModel(window.Model, 0, null), null);
        }
        else if (ReleaseLocal()) await ReadModels();
    }
    async void Library(object? sender, RoutedEventArgs? e)
    {
        if (Busy || !loaded) return;
        var scan = Begin("Checking local model folders…");
        try
        {
            library = await Task.Run(ModelLibrary.Installed);
            if (exiting || scan.IsCancellationRequested) return;
        }
        catch { SetStatus("Could not read the model folders. Choose files in Settings.", true); return; }
        finally { Finish(); }
        SetStatus(Selected == null ? "Choose a model to get started." : "Connected   ·   " + Selected.Label);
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
        ChangeApi(new(options.Port, options.Java));
        return true;
    }
    bool startingLocal;
    internal async Task StartLocal(string engine, LocalModel file, string? projector)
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
        try
        {
            var child = await owned.Start(engine, file.Path, run.Token, projector);
            if (exiting || run.IsCancellationRequested) { child.Dispose(); owned.Dispose(); return; }
            session = file; sessionVision = projector != null;
            ChangeApi(child);
        }
        catch (Exception ex)
        {
            Intro.Text = "Choose a local model or another connection.";
            SetStatus(run.IsCancellationRequested ? "Loading stopped." : Friendly(ex), true); return;
        }
        finally { Finish(); }
        await ReadModels();
        if (!exiting) Draft.Focus();
    }
    void Full(object? sender, RoutedEventArgs? e) =>
        Navigate(sender is Button { Tag: string page } ? page : "tools");
    void MonitorSession(object? sender, RoutedEventArgs? e)
    {
        if (!loaded) return;
        SessionInfo Snapshot() => new((UsingService ? toolsState?.Current?.Name : Selected?.Label) ?? "No model selected", Connection.Text + "   ·   " + Endpoint.Text,
            Busy ? "Working" : (UsingService ? toolsState?.Current != null : Selected != null) ? "Ready" : "Idle", Activity.Text, owned.MemoryBytes,
            UsingService ? "Oracle service   ·   " + (toolsState?.Current?.Destination ?? "No model") :
            session != null ? sessionVision ? "Text and photos   ·   Offline engine" : "Text only   ·   Offline engine" :
            api.Java && options.AllowHelpers ? "Paired helper routing allowed" : "Server managed separately");
        var monitor = new SessionSheet(this, Snapshot);
        if (monitor.ShowDialog() == true) Navigate("delphi");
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
        if (!api.Java || UsingService) { Navigate("delphi"); return; }
        var sheet = new MachinesSheet(this, api); sheet.ShowDialog();
        if (sheet.Changed) await ReadModels();
    }
}
