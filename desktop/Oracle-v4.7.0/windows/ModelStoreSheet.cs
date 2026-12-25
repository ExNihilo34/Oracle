using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Threading;

namespace OracleWindows;

// Models to download to this PC, how far each download is, and the ones that can be deleted again.
internal sealed class ModelStoreSheet : LiveSheet
{
    readonly DispatcherTimer clock = new() { Interval = TimeSpan.FromSeconds(1.5) };
    readonly TextBox name = new() { MaxLength = 200 };
    readonly Dictionary<string, (ProgressBar Bar, TextBlock Text)> running = [];
    StoreDownload[] downloads = [];
    bool shown, looking;

    internal ModelStoreSheet(Window owner, OracleChats? chats) : base(owner, chats, "Get models", "Download", 780)
    {
        Body.Children.Add(page);
        Field("Download by name", name);
        Body.Children.Add(Note(ModelStore.ByName, 12));
        name.TextChanged += (_, _) => Enable();
        name.KeyDown += (_, e) => { if (e.Key == Key.Enter) { e.Handled = true; Commit(); } };
        Enable();
        clock.Tick += (_, _) => Look();
        Loaded += async (_, _) => { Dismiss.Focus(); await First(); if (!closed) clock.Start(); };
        Closed += (_, _) => clock.Stop();
    }

    protected override void Enable() { base.Enable(); Apply.IsEnabled = !busy && name.Text.Trim().Length > 0; }
    protected override void Commit()
    {
        string id = name.Text.Trim();
        if (busy || id.Length == 0) return;
        if (!ModelStore.Valid(id)) { Warn(ModelStore.BadName); return; }
        Change("The download has started.", async token => { await chats!.DownloadModel(id, token); if (!closed) name.Clear(); });
    }

    protected override async Task Load(CancellationToken token) => Present(await chats!.Catalog(token), await chats.KeptModels(token), await chats.Downloads(token));

    internal void Present(StoreModel[] offered, KeptModel[] here, StoreDownload[] now)
    {
        shown = true; downloads = now;
        // One that is still coming, or stopped halfway, is not a downloaded model yet.
        here = [.. here.Where(m => now.All(d => d.Id != m.Id))];
        page.Children.Clear();
        running.Clear();
        page.Children.Add(Note(ModelStore.Intro, 13));
        if (now.Length > 0) page.Children.Add(Heading("Downloads"));
        foreach (var download in now) page.Children.Add(Shown(download));

        page.Children.Add(Heading("Recommended for this PC"));
        foreach (var model in offered)
        {
            bool under = now.Any(d => d.Id == model.Id);
            string title = model.Name + (model.Params.Length > 0 && !model.Name.Contains(model.Params, StringComparison.OrdinalIgnoreCase) ? "   ·   " + model.Params : "");
            string line = model.About + "\n" + ModelStore.Line(model) + (model.Installed ? "   ·   On this PC" : "");
            page.Children.Add(model.Installed || under || !model.Fits ? Row(title, line, "Soft")
                : Row(title, line, "Soft", ("Download", "Download", () => Start(model.Id, model.Name))));
        }

        page.Children.Add(Heading("Downloaded models"));
        if (here.Length == 0) page.Children.Add(Note(ModelStore.NoneKept, 13));
        foreach (var model in here)
            page.Children.Add(Row(model.Name, string.Join("   ·   ", new[] { ModelStore.Size(model.Size), model.Current ? "Selected" : "" }.Where(t => t.Length > 0)), "Soft",
                ("\uE74D", "Delete", () => Delete(model))));
    }

    UIElement Shown(StoreDownload now)
    {
        if (now.State == "failed")
            return Row(now.Name, now.Error, "Warn", ("Continue", "Continue download", () => Start(now.Id, now.Name)), ("\uE74D", "Delete partial files", () => Cancel(now)));
        var row = Row(now.Name, ModelStore.Progress(now), "Soft", ("Cancel", "Cancel download", () => Cancel(now)));
        var texts = ((DockPanel)row.Child).Children.OfType<StackPanel>().Last();
        var bar = new ProgressBar
        {
            Maximum = 1, Value = ModelStore.Part(now), Height = 5, Margin = new Thickness(0, 6, 0, 3), BorderThickness = new Thickness(0),
            Foreground = ColorOf("Mint"), Background = ColorOf("Raised")
        };
        AutomationProperties.SetName(bar, "Download of " + now.Name);
        running[now.Id] = (bar, (TextBlock)texts.Children[1]);
        texts.Children.Add(bar);
        return row;
    }

    // Only the numbers change while a download runs, so nothing moves under the pointer or the keyboard.
    internal bool Follow(StoreDownload[] now)
    {
        static IEnumerable<(string, string, string)> Kind(StoreDownload[] all) => all.Select(d => (d.Id, d.State, d.Error));
        if (!Kind(now).SequenceEqual(Kind(downloads))) return false;
        downloads = now;
        foreach (var download in now)
            if (running.TryGetValue(download.Id, out var line)) (line.Bar.Value, line.Text.Text) = (ModelStore.Part(download), ModelStore.Progress(download));
        return true;
    }

    // Also what another device started or stopped.
    async void Look()
    {
        if (looking || busy || closed || !shown) return;
        looking = true;
        try
        {
            var now = await chats!.Downloads(lifetime.Token);
            if (busy || closed || Follow(now)) return;
            var (offered, here) = (await chats.Catalog(lifetime.Token), await chats.KeptModels(lifetime.Token));
            if (busy || closed) return;
            var arrived = downloads.Where(d => now.All(n => n.Id != d.Id) && here.Any(m => m.Id == d.Id)).ToArray();
            KeepFocus(() => Present(offered, here, now));
            if (arrived.Length > 0) Say($"{arrived[0].Name} is ready. Choose it in Models & tools.");
        }
        catch (Exception error) when (error is Notice or OperationCanceledException or ObjectDisposedException) { }
        finally { looking = false; }
    }

    void Start(string id, string title) => Change($"{title} is downloading. You can close this window.", token => chats!.DownloadModel(id, token));
    void Cancel(StoreDownload download)
    {
        if (download.Done == 0 || Confirm(this, $"Stop downloading {download.Name}?", $"The {ModelStore.Size(download.Done)} that are here already are deleted.", "Stop and delete"))
            Change("The download was stopped and its files deleted.", token => chats!.CancelDownload(download.Id, token));
    }
    void Delete(KeptModel model)
    {
        if (Confirm(this, $"Delete {model.Name}?", (model.Size > 0 ? $"This frees {ModelStore.Size(model.Size)}. " : "") + "You can download it again later. Your chats stay.", "Delete"))
            Change($"{model.Name} was deleted.", token => chats!.DeleteModel(model.Id, token));
    }
}

public partial class MainWindow
{
    // While another machine's chats are shown, its models are listed here too: those are looked after there.
    bool CanGetModels => CanManageDevices && toolsState is { Home: "" };
    void ShowModelStore() { if (CanGetModels) OpenModelStore(); }
    // Models & tools offers it too, whatever kind of chat is behind that page.
    void OpenModelStore()
    {
        if (exiting || chats == null) return;
        new ModelStoreSheet(this, chats).ShowDialog();
        if (exiting) return;
        if (Pages.Content is ServiceTools tools) tools.Resume();
        _ = RefreshIndex();
    }
}
