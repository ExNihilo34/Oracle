using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow
{
    readonly DispatcherTimer updatePulse = new() { Interval = TimeSpan.FromSeconds(90) };
    WindowsUpdates? updateClient;
    WindowsRelease? offered;
    bool updateOpen, checkingUpdates;
    static Version Running => Version.Parse(App.Build);

    void StartUpdateWatch()
    {
        updatePulse.Tick += CheckInBackground;
        updatePulse.Start();
    }

    void StopUpdateWatch()
    {
        updatePulse.Stop();
        updatePulse.Tick -= CheckInBackground;
        updateClient?.Dispose();
    }

    async void CheckInBackground(object? sender, EventArgs e)
    {
        if (exiting || updateOpen || checkingUpdates || Busy || !options.CheckUpdates || !IsEnabled ||
            !IsVisible || WindowState == WindowState.Minimized) return;
        updatePulse.Interval = TimeSpan.FromHours(6);
        checkingUpdates = true;
        try
        {
            offered = await (updateClient ??= new()).Check(Running, lifetime.Token);
            if (offered != null && !Busy && !exiting && options.CheckUpdates)
                SetStatus($"Oracle {offered.Version} is available. Press F1 and choose Updates & shortcuts.");
        }
        catch (Exception) { /* A manual check can show retry instructions without interrupting chat. */ }
        finally { checkingUpdates = false; }
    }

    void OpenUpdates()
    {
        if (checkingUpdates) { SetStatus("Checking GitHub. Open Updates again in a moment."); return; }
        if (updateOpen || exiting) return;
        updateOpen = true;
        try
        {
            bool CanRestart() => !exiting && !Busy && !sendingShared && !sharedPending && !stopping && sendingDecision == null;
            var sheet = new WindowsUpdateSheet(this, updateClient ??= new(), offered, CanRestart);
            bool switchVersion = sheet.ShowDialog() == true;
            offered = sheet.Available;
            if (!switchVersion || sheet.Chosen == null || !CanRestart() || Application.Current is not App app) return;
            app.NextVersion = sheet.Chosen;
            try { Close(); }
            finally { if (!exiting) app.NextVersion = null; }
        }
        finally { updateOpen = false; }
    }
}

internal sealed class WindowsUpdateSheet : Sheet
{
    readonly WindowsUpdates client;
    readonly Func<bool> canRestart;
    readonly Version running = Version.Parse(App.Build);
    readonly CancellationTokenSource cancel = new();
    readonly Button check, rollback, shortcut;
    readonly TextBlock summary;
    InstalledWindows? previous;
    bool working, closed;
    internal WindowsRelease? Available { get; private set; }
    internal InstalledWindows? Chosen { get; private set; }

    internal WindowsUpdateSheet(Window owner, WindowsUpdates client, WindowsRelease? available, Func<bool> canRestart)
        : base(owner, "Updates & shortcuts", "Install and restart", 515)
    {
        this.client = client;
        this.canRestart = canRestart;
        Available = available;
        Dismiss.Content = "Close";
        Body.Children.Add(Note($"Oracle {running} for Windows", 19, "Ink"));
        summary = Note("", 15, "Mint");
        Body.Children.Add(summary);
        Body.Children.Add(Note("Check GitHub for a newer Windows release. Oracle checks the download, keeps the previous version and restarts only when you choose."));
        check = ActionButton("Check now", Check);
        rollback = ActionButton("Go back", (_, _) => Switch(previous));
        var actions = new WrapPanel { Margin = new Thickness(-8, 6, 0, 14) };
        actions.Children.Add(check);
        actions.Children.Add(rollback);
        Body.Children.Add(actions);
        Body.Children.Add(Note("Desktop shortcut", 17, "Ink"));
        Body.Children.Add(Note("Open Oracle from your desktop. This shortcut follows updates installed here."));
        shortcut = ActionButton("Create desktop shortcut", (_, _) =>
        {
            if (!OracleShortcuts.CreateDesktop(Environment.ProcessPath))
                Warn("Couldn’t create the shortcut. Check your desktop permissions and any existing Oracle shortcut.");
            else { Status.Foreground = ColorOf("Mint"); Status.Text = "Your desktop shortcut is ready."; }
        });
        shortcut.HorizontalAlignment = HorizontalAlignment.Left;
        shortcut.Margin = new Thickness(0, 7, 0, 0);
        Body.Children.Add(shortcut);
        Refresh();
        Loaded += async (_, _) =>
        {
            previous = await Task.Run(() => WindowsUpdates.Previous(AppContext.BaseDirectory, running));
            if (!closed) Refresh();
        };
        Closed += (_, _) => { closed = true; cancel.Cancel(); cancel.Dispose(); };
    }

    void Refresh()
    {
        summary.Text = Available == null ? "Windows updates" : $"Version {Available.Version} is available";
        Apply.Visibility = Available == null ? Visibility.Collapsed : Visibility.Visible;
        rollback.Visibility = previous == null ? Visibility.Collapsed : Visibility.Visible;
        if (previous != null) rollback.Content = $"Go back to {previous.Version}";
        check.IsEnabled = rollback.IsEnabled = Apply.IsEnabled = shortcut.IsEnabled = !working;
        Dismiss.Content = working ? "Cancel" : "Close";
    }

    async void Check(object sender, RoutedEventArgs e)
    {
        if (working) return;
        working = true;
        Available = null;
        Refresh();
        Status.Foreground = ColorOf("Soft");
        Status.Text = "Checking GitHub…";
        try
        {
            Available = await client.Check(running, cancel.Token);
            if (!closed) Status.Text = Available == null ? "No newer Windows release was found." : "";
        }
        catch (Exception error)
        {
            if (!closed) Warn(error is Notice ? error.Message : "Check your internet connection and try again.");
        }
        finally { working = false; if (!closed) Refresh(); }
    }

    protected override void Commit() => Switch(null);

    async void Switch(InstalledWindows? older)
    {
        if (working || older == null && Available == null) return;
        if (!canRestart()) { Warn("Finish the current task before switching versions."); return; }
        string version = older?.Version ?? Available!.Version.ToString();
        if (!Confirm(this, $"Restart with Oracle {version}?",
            "Finish any temporary chats first. Your current version will stay on this PC.", "Continue")) return;
        working = true;
        Refresh();
        Status.Foreground = ColorOf("Soft");
        Status.Text = older == null ? "Downloading and checking the Windows update…" : "Checking the earlier version…";
        try
        {
            var next = older ?? await client.Install(Available!, AppContext.BaseDirectory, running, cancel.Token);
            if (closed) return;
            WindowsUpdates.Verify(next);
            if (!canRestart()) { Warn("Finish the current task, then switch versions again."); return; }
            Chosen = next;
            DialogResult = true;
        }
        catch (Exception error)
        {
            if (!closed) Warn(error is Notice ? error.Message : "Oracle couldn’t switch versions. Keep this copy and try again.");
        }
        finally { working = false; if (!closed) Refresh(); }
    }
}
