using System.ComponentModel;
using System.IO;
using System.Net.Http;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Automation;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow : Window
{
    internal static Action? ShowFull { get; set; }
    internal static Action<string>? ShowPage { get; set; }
    readonly DispatcherTimer activityTimer = new() { Interval = TimeSpan.FromSeconds(2) };
    readonly Queue<double> samples = new();
    TimeSpan previousTime;
    long previousSample;
    dynamic? speaker;
    Button? speaking;
    readonly Workspace db;
    readonly List<Conversation> history = [];
    readonly LocalServer owned = new();
    const int PageSize = 60;
    int pageEnd = int.MaxValue;
    readonly System.Runtime.CompilerServices.ConditionalWeakTable<Turn, BitmapSource> pictures = new();
    Options options = new();
    Conversation current = new();
    Gateway api = new(8080);
    CancellationTokenSource? operation;
    bool loaded, exiting, readingModels;
    bool follow = true;
    readonly int workspacePort;
    LocalModel? session;
    bool sessionVision;
    ModelLibrary library = new(null, []);
    bool Busy => operation != null;
    Brush B(string key) => (Brush)FindResource(key);
    Model? Selected => Models.SelectedItem as Model;
    internal MainWindow(Workspace workspace, int port = OracleService.DefaultPort)
    {
        db = workspace; workspacePort = port; InitializeComponent(); ConfigureHistory(); ConfigureDrop();
        Draft.IsReadOnly = true; Send.IsEnabled = LibraryButton.IsEnabled = false;
        Width = Math.Min(SystemParameters.WorkArea.Width, Math.Min(1590, SystemParameters.WorkArea.Width * .85));
        Height = Math.Min(SystemParameters.WorkArea.Height, Math.Min(1120, Math.Max(720, SystemParameters.WorkArea.Height * .88)));
    }
    async void Opened(object sender, RoutedEventArgs e)
    {
        if (loaded) return;
        SetStatus("Opening local history…");
        try
        {
            var (prefs, recent, configured, catalog) = await Task.Run(() => (db.Settings(), db.History(), db.Configured, ModelLibrary.Installed()));
            library = catalog;
            var workspace = new OracleService(workspacePort);
            options = configured ? prefs : workspacePort != OracleService.DefaultPort ? prefs with { Port = workspacePort } :
                new OracleService(18484).Listening() == false ?
                    (await workspace.Probe(CancellationToken.None) != null ? prefs with { Port = workspacePort } : prefs) :
                    await Gateway.FirstRun(prefs, false, original: async () => await workspace.Probe(CancellationToken.None) != null);
            if (exiting) return;
            history.AddRange(recent);
            loaded = true; OpenConversation(new()); ChangeApi(new(options.Port, options.Java));
            activityTimer.Tick += Sample; Sample(null, EventArgs.Empty); activityTimer.Start();
            await ReadModels();
            if (db.Unreadable > 0) SetStatus("Some local files could not be read. They were left in place.", true);
        }
        catch { SetStatus("Unable to read native chat’s local storage.", true); }
    }
    void ChangeApi(Gateway next)
    {
        Models.ItemsSource = null;
        api.Dispose(); api = next;
        Endpoint.Text = $"127.0.0.1:{api.Port}";
        Connection.Text = api.Java ? "Oracle Java" : session != null ? "On this PC" : api.Port == workspacePort ? "Oracle workspace" : "Local server";
        Lamp.Fill = B("Soft");
    }
    void SetStatus(string text, bool error = false)
    {
        Status.Text = text; Status.Foreground = B(error ? "Warn" : "Soft");
        if (Status.IsVisible && System.Windows.Automation.Peers.AutomationPeer.ListenerExists(System.Windows.Automation.Peers.AutomationEvents.LiveRegionChanged))
        {
            var peer = System.Windows.Automation.Peers.UIElementAutomationPeer.CreatePeerForElement(Status);
            peer?.RaiseAutomationEvent(System.Windows.Automation.Peers.AutomationEvents.LiveRegionChanged);
        }
    }
    static string Friendly(Exception e) => e switch
    {
        Notice n => n.Message,
        HttpRequestException => "No local server response. Check Settings, then refresh.",
        UnauthorizedAccessException or IOException => "Read or write failed. Check the local server and storage.",
        OperationCanceledException => "The request timed out. Try again.",
        _ => "This operation could not finish. Check your local settings."
    };
    CancellationTokenSource Begin(string description)
    {
        operation = new CancellationTokenSource(TimeSpan.FromMinutes(6));
        Controls(); SetStatus(description);
        return operation;
    }
    void Finish()
    {
        operation?.Dispose(); operation = null; Controls();
    }
    void Controls()
    {
        if (!loaded) return;
        Models.IsEnabled = Refresh.IsEnabled = Plus.IsEnabled = Remove.IsEnabled = NewButton.IsEnabled = !Busy;
        Rename.IsEnabled = !Busy;
        LibraryButton.IsEnabled = !Busy;
        Connect.Visibility = Models.Items.Count == 0 && !Busy ? Visibility.Visible : Visibility.Collapsed;
        SelectHint.Visibility = Models.Items.Count > 0 && Selected == null ? Visibility.Visible : Visibility.Collapsed;
        bool offline = Models.Items.Count == 0;
        Setup.Visibility = offline && !Busy ? Visibility.Visible : Visibility.Collapsed;
        Starters.Visibility = !offline && Selected != null ? Visibility.Visible : Visibility.Collapsed;
        Welcome.Text = Selected != null ? "How can I help?" : Busy ? "Getting ready…" : offline ? "Start a conversation" : "Choose a model";
        ChooseLocal.Content = library.Files.Count > 0 && library.Engine != null ? $"Local models  ·  {library.Files.Count}" : "Local models";
        Web.IsEnabled = !Busy && current.PendingImage == null;
        Web.Visibility = current.PendingImage == null ? Visibility.Visible : Visibility.Collapsed;
        Draft.IsReadOnly = Busy && !responding;
        Placeholder.Text = responding ? "Draft your next message…" : "Message Oracle…";
        Working.Visibility = Busy ? Visibility.Visible : Visibility.Collapsed;
        VoiceButton.Visibility = Busy ? Visibility.Collapsed : Visibility.Visible;
        Send.Content = Busy ? "■" : "↑";
        AutomationProperties.SetName(Send, Busy ? "Stop operation" : "Send message");
        Send.Background = B(Busy ? "Warn" : "Mint");
        Send.IsEnabled = Busy || (Selected != null && (current.PendingImage != null || !string.IsNullOrWhiteSpace(Draft.Text)));
        Send.ToolTip = Busy ? "Stop this operation  ·  Esc" : "Enter sends. Shift+Enter adds a line.";
        Suggestions.Visibility = Models.Items.Count > 0 && Selected == null && !Busy ? Visibility.Visible : Visibility.Collapsed;
        PhotoHint.Text = current.Temporary ? "Temporary photo. The selected server can see it." : session != null ? "Photo saved with this message. Public search is paused." : "Photo saved in chat. The selected server can see it.";
        UpdateActions();
    }
    void Keys(object sender, KeyEventArgs e)
    {
        if (!loaded) return;
        if (HandleViewKey(e.Key, Keyboard.Modifiers, e.IsRepeat)) { e.Handled = true; return; }
        if (Keyboard.Modifiers == (ModifierKeys.Control | ModifierKeys.Shift) && e.Key == Key.O) Full(null, null);
        else if (Keyboard.Modifiers == (ModifierKeys.Control | ModifierKeys.Shift) && e.Key == Key.S) ExportChat();
        else if (Keyboard.Modifiers == (ModifierKeys.Control | ModifierKeys.Shift) && e.Key == Key.I) InsertFile();
        else if (Keyboard.Modifiers == (ModifierKeys.Control | ModifierKeys.Shift) && e.Key == Key.N) BeginTemporary(null, null);
        else if (Keyboard.Modifiers == ModifierKeys.Control)
        {
            switch (e.Key)
            {
                case Key.O: Attach(null, null); break;
                case Key.N: NewChat(null, null); break;
                case Key.M: Library(null, null); break;
                case Key.J: MonitorSession(null, null); break;
                case Key.B: Sidebar(null, null); break;
                case Key.F: FindInChat(); break;
                case Key.K: SetPanel(true); Filter.Focus(); Filter.SelectAll(); break;
                case Key.OemPeriod: ShowActions(null, null); break;
                case Key.OemComma: Settings(null, null); break;
                case Key.D8: Machines(null, null); break;
                case Key.D1:
                    if (compact) SetPanel(false);
                    if (current.Earlier || current.Archived) ContinueHere.Focus(); else Draft.Focus();
                    break;
                default: return;
            }
        }
        else if (Keyboard.Modifiers == ModifierKeys.None)
        {
            if (e.Key == Key.Escape && Busy) operation?.Cancel();
            else if (e.Key == Key.Escape && speaking != null) StopSpeech();
            else if (e.Key == Key.Escape && compact && SideBar.Visibility == Visibility.Visible) { SetPanel(false); Draft.Focus(); }
            else if (e.Key == Key.Escape && Filter.IsKeyboardFocused) { Filter.Clear(); Draft.Focus(); }
            else if (e.Key == Key.F1) Help();
            else if (e.Key == Key.F5) Reload(null, null);
            else if (e.Key == Key.F2) RenameChat(null, null);
            else if (e.Key == Key.Enter && Filter.IsKeyboardFocused) OpenFirstMatch();
            else if (e.Key == Key.Enter && Draft.IsKeyboardFocused)
            {
                if (responding) SetStatus("Draft kept. Send it after this reply, or use Esc to stop the reply.");
                else if (!Busy && Selected != null) SendOrStop(null, null);
                else if (!Busy && Models.Items.Count == 0) Library(null, null);
                else if (!Busy) { Models.Focus(); Models.IsDropDownOpen = true; }
            }
            else return;
        }
        else return;
        e.Handled = true;
    }
    void Starter(object sender, RoutedEventArgs e)
    {
        if (Busy) return;
        Draft.SelectedText = (string)((Button)sender).Tag; Draft.CaretIndex = Draft.Text.Length; Draft.Focus();
    }
    void DraftChanged(object sender, TextChangedEventArgs e)
    {
        if (!loaded) return;
        Placeholder.Visibility = Draft.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        int left = Draft.MaxLength - Draft.Text.Length;
        DraftLength.Visibility = left <= 2000 ? Visibility.Visible : Visibility.Collapsed;
        if (left <= 2000)
        {
            DraftLength.Text = left > 0 ? $"{left:N0} characters left" : "Draft is full";
            DraftLength.Foreground = B(left < 300 ? "Warn" : "Soft");
        }
        current.Draft = Draft.Text; Controls();
    }
    void NewChat(object? sender, RoutedEventArgs? e)
    {
        if (Busy || !loaded) return;
        Scope.SelectedIndex = 0; Filter.Clear();
        if (compact) SetPanel(false);
        if (!current.Temporary && current.Turns.Count == 0) { Draft.Focus(); return; }
        OpenConversation(new());
    }
    void OpenConversation(Conversation next)
    {
        if (Busy || !loaded) { SetStatus("Stop the current operation to switch chats."); return; }
        if (current != next && current.Temporary && current.Turns.Count > 0 &&
            !Sheet.Confirm(this, "Leave temporary chat?", "The messages and any draft in this window will be discarded.", "Leave chat")) return;
        if (current != next && current.Turns.Count == 0 && (current.Draft.Length > 0 || current.PendingImage != null) &&
            !Sheet.Confirm(this, "Discard this draft?", "Your unsent text and photo will be lost.", "Discard")) return;
        if (compact) SetPanel(false);
        if (current != next)
        {
            pictures.Clear();
            if (current.Temporary)
            {
                if (savedTextSize != null)
                {
                    options = options with { TextSize = savedTextSize.Value };
                    savedTextSize = null;
                }
                if (session == null)
                {
                    readingModels = true;
                    try { Models.SelectedItem = Model.Resolve(Models.Items.Cast<Model>().ToList(), options.Model); }
                    finally { readingModels = false; }
                }
            }
            Draft.IsUndoEnabled = false;
        }
        pageEnd = int.MaxValue;
        current = next; Draft.Text = current.Draft; Draft.CaretIndex = Draft.Text.Length;
        Draft.IsUndoEnabled = true;
        DisplayImage();
        Web.IsChecked = current.Search ?? options.SearchDefault; RenderHistory(); RenderChat(); Controls();
        if (current.Earlier || current.Archived)
        {
            SetStatus(current.Earlier ? "Earlier chat   ·   The original stays in your v1 profile." : "Archived   ·   Restore to continue this chat.");
            ContinueHere.Focus();
        }
        else
        {
            if (Selected != null) Ready();
            Draft.Focus();
        }
    }
    void DeleteChat(object sender, RoutedEventArgs e)
    {
        if (Busy || current.Earlier || !current.Archived || current.Turns.Count == 0 || !Sheet.Confirm(this, "Delete conversation?",
            "This permanently removes the native chat and its saved photos from this PC.", "Delete")) return;
        try { db.Delete(current); history.Remove(current); Scope.SelectedIndex = 0; OpenConversation(new()); SetStatus("Archived chat deleted."); }
        catch { SetStatus("Could not delete the conversation. The history list has been kept.", true); }
    }
    void RenameChat(object? sender, RoutedEventArgs? e)
    {
        if (!loaded || Busy || current.Temporary || current.Earlier || current.Archived || current.Turns.Count == 0) return;
        var dialog = new NameSheet(this, current.Title);
        if (dialog.ShowDialog() != true || dialog.Result == current.Title) return;
        string old = current.Title;
        var updated = current.Updated;
        current.Title = dialog.Result;
        try
        {
            db.Save(current); history.Remove(current); history.Insert(0, current);
            ThreadTitle.Text = current.Title; ThreadTitle.ToolTip = current.Title; RenderHistory();
        }
        catch
        {
            current.Title = old; current.Updated = updated;
            SetStatus("Could not save this title.", true);
        }
    }
    void ClosingApp(object? sender, CancelEventArgs e)
    {
        bool drafts = current.Draft.Length > 0 || current.PendingImage != null || history.Any(c => c.Draft.Length > 0 || c.PendingImage != null);
        bool temporary = current.Temporary && current.Turns.Count > 0;
        if ((Busy || drafts || temporary) && !Sheet.Confirm(this, "Close native chat?",
            (Busy ? "The current request will stop. " : "") + (temporary ? "This temporary chat will be discarded. " : "") +
            (drafts ? "Unsent drafts and photos will be discarded." : "Saved messages will remain on this PC."), "Close")) { e.Cancel = true; return; }
        StopSpeech(); activityTimer.Stop(); filterDelay.Stop();
        exiting = true; operation?.Cancel(); api.Dispose();
        try { owned.Dispose(); } catch { }
    }
}
