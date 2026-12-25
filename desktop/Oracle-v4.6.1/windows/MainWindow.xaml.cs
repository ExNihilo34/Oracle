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
    readonly bool previewServiceText, noService;
    ModelLibrary library = new(null, []);
    bool Busy => operation != null;
    Brush B(string key) => (Brush)FindResource(key);
    Model? Selected => Models.SelectedItem as Model;
    internal MainWindow(Workspace workspace, int port = OracleService.DefaultPort, HttpMessageHandler? chatTest = null,
        bool allowSearchTest = false, bool allowStreamTest = false)
    {
        searchFixture = allowSearchTest && chatTest != null;
        previewServiceText = Application.Current is not App { LayoutOnly: true } || (allowStreamTest && chatTest != null);
        noService = Application.Current is App { LayoutOnly: true } && chatTest == null; // (Layout checks never reach a real Oracle.)
        db = workspace; workspacePort = port;
        service = new(port); chats = new(service, chatTest); modelTools = new(service, chatTest); voice = new(service, chatTest);
        Sound = new WaveSound(Dispatcher); NewMicrophone = cancelEcho => new WindowsMicrophone(Dispatcher, cancelEcho);
        reader = new(voice, new Playing(this));
        voiceClock.Tick += (_, _) => ShowVoice(); voiceInstall.Tick += async (_, _) => await RefreshVoice();
        InitializeComponent(); ConfigureHistory(); ConfigureDrop();
        Draft.IsReadOnly = true; Send.IsEnabled = LibraryButton.IsEnabled = false;
        Width = Math.Min(SystemParameters.WorkArea.Width, Math.Min(1590, SystemParameters.WorkArea.Width * .85));
        Height = Math.Min(SystemParameters.WorkArea.Height, Math.Min(1120, Math.Max(720, SystemParameters.WorkArea.Height * .88)));
    }
    async void Opened(object sender, RoutedEventArgs e)
    {
        if (Application.Current is App { LayoutOnly: true } or App { Inspecting: true }) return;
        await LoadWorkspace();
    }

    async Task LoadWorkspace(bool inspection = false)
    {
        if (loaded) return;
        SetStatus("Opening conversations…");
        var server = inspection ? Task.FromResult(false) : ConnectService();
        try
        {
            var snapshot = await Task.Run(() =>
            {
                var recent = new List<Conversation>();
                int skipped = 0;
                try { recent.AddRange(db.History()); }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException) { skipped++; }
                recent.AddRange(db.Previous());
                if (!inspection && workspacePort == OracleService.DefaultPort && Application.Current is not App { LayoutOnly: true })
                {
                    var java = JavaHistory.Read(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Oracle-Java-v1"));
                    recent.AddRange(java.Chats); skipped += java.Skipped;
                }
                return (prefs: db.Settings(), recent, skipped);
            });
            if (exiting) return;
            earlierChecked = true;
            options = db.Configured || workspacePort == OracleService.DefaultPort ? snapshot.prefs : snapshot.prefs with { Port = workspacePort };
            history.AddRange(snapshot.recent);
            ChangeApi(new(options.Port, options.Java));
            loaded = true;
            // Let users search and draft before a slow server or disk scan completes.
            var initial = new Conversation { ServiceId = "", Search = false };
            OpenConversation(initial);
            if (inspection) return;
            InitializeRecovery();
            StartLibraryWatch();
            StartUpdateWatch();
            SetStatus("Connecting to Oracle… You can start typing.");
            activityTimer.Tick += Sample; Sample(null, EventArgs.Empty); activityTimer.Start();
            _ = ReadLocalCatalog();
            if (deferredPage != null) Navigate(deferredPage);
            if (await server && !exiting) await RefreshIndex();
            if (exiting) return;
            if (!connected && current == initial && !Busy && !OnPage)
            {
                if (initial.Draft.Length == 0 && initial.PendingImage == null)
                {
                    OpenConversation(new());
                    await ReadModels();
                }
                if (!exiting && !Busy) SetStatus(service.CompatibilityHint ?? "Oracle is offline. F5 reconnects. Use New direct chat for a local connection.", true);
            }
            if (!exiting && !Busy && db.Unreadable + snapshot.skipped > 0)
                SetStatus("Some local files could not be read. They were left in place.", true);
        }
        catch
        {
            if (exiting) return;
            if (!loaded) { loaded = true; OpenConversation(new()); }
            SetStatus("Startup was interrupted. Your files are unchanged. Press F5 to reconnect.", true);
        }
    }
    async Task ReadLocalCatalog()
    {
        try
        {
            var roots = options.ModelFolders;
            var result = await Task.Run(() => ModelLibrary.Installed(roots));
            if (!exiting && session == null && roots == options.ModelFolders) { library = result; Controls(); }
        }
        catch { /* The library button provides an explicit retry and error report. */ }
    }
    void ChangeApi(Gateway next)
    {
        Models.ItemsSource = null;
        api.Dispose(); api = next;
        Endpoint.Text = $"127.0.0.1:{api.Port}";
        Connection.Text = api.Java ? "Oracle Java" : session != null ? "On this PC" : api.Port == workspacePort ? "Oracle service" : "Local server";
        Lamp.Fill = B("Soft");
    }
    void SetStatus(string text, bool error = false)
    {
        statusRevision++;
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
    CancellationTokenSource Begin(string description, bool directReply = false)
    {
        operation = directReply ? new CancellationTokenSource() : new CancellationTokenSource(TimeSpan.FromMinutes(6));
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
        Models.IsEnabled = Refresh.IsEnabled = Plus.IsEnabled = Remove.IsEnabled = !Busy;
        NewButton.IsEnabled = !Busy || UsingService && responding;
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
        SearchButton.Visibility = Busy && !UsingService ? Visibility.Collapsed : Visibility.Visible;
        Send.Content = Busy ? "■" : "↑";
        AutomationProperties.SetName(Send, Busy ? "Stop operation" : "Send message");
        Send.Background = B(Busy ? "Warn" : "Mint");
        Send.IsEnabled = Busy || (Selected != null && (current.PendingImage != null || !string.IsNullOrWhiteSpace(Draft.Text)));
        Send.ToolTip = Busy ? "Stop this operation  ·  Esc" : "Enter sends. Shift+Enter adds a line.";
        Suggestions.Visibility = Models.Items.Count > 0 && Selected == null && !Busy ? Visibility.Visible : Visibility.Collapsed;
        PhotoHint.Text = current.Temporary ? "Temporary photo. The selected server can see it." : session != null ? "Photo saved with this message. Public search is paused." : "Photo saved in chat. The selected server can see it.";
        UnifiedControls(); UpdateActions(); ShowActiveReplies(); VoiceControls();
    }
    void Keys(object sender, KeyEventArgs e)
    {
        if (!loaded) return;
        if (!OnPage && VoiceKey(e.Key, Keyboard.Modifiers, e.IsRepeat)) { e.Handled = true; return; }
        if (OnPage)
        {
            if (e.Key == Key.Escape && compact && SideBar.Visibility == Visibility.Visible) { SetPanel(false); FocusContent(); }
            else if (e.Key == Key.Escape && Filter.IsKeyboardFocused) { Filter.Clear(); FocusContent(); }
            else if (e.Key == Key.Escape && Busy) StopOperation();
            else if (e.Key == Key.F5 && Pages.Content is ProjectPage) RefreshProjects();
            else if (e.Key == Key.Escape && Pages.Content is ProjectPage { EditingFilter: true }) return;
            else if (e.Key == Key.Escape) Back();
            else if (Keyboard.Modifiers == ModifierKeys.Control && e.Key == Key.B) Sidebar(null, null);
            else if (Keyboard.Modifiers == ModifierKeys.Control && e.Key == Key.N) NewChatShortcut(e.IsRepeat);
            else if (Keyboard.Modifiers == ModifierKeys.Control && e.Key == Key.K) { SetPanel(true); Filter.Focus(); Filter.SelectAll(); }
            else if (Keyboard.Modifiers == ModifierKeys.Control && e.Key == Key.D) Navigate("machines");
            else if (Filter.IsKeyboardFocused && e.Key == Key.Enter) OpenFirstMatch();
            else return;
            e.Handled = true; return;
        }
        if (Keyboard.Modifiers == (ModifierKeys.Control | ModifierKeys.Shift) && e.Key == Key.Y &&
            ReviewRequest.IsEnabled && ApprovalBar.Visibility == Visibility.Visible)
        {
            if (!e.IsRepeat) ReviewWaiting(null, null);
            e.Handled = true;
            return;
        }
        if (Keyboard.Modifiers == (ModifierKeys.Control | ModifierKeys.Shift) && e.Key == Key.A && UsingService)
        {
            if (!e.IsRepeat) ChoosePermissions(null, null);
            e.Handled = true;
            return;
        }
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
                case Key.N: NewChatShortcut(e.IsRepeat); break;
                case Key.M: Library(null, null); break;
                case Key.J: MonitorSession(null, null); break;
                case Key.B: Sidebar(null, null); break;
                case Key.F: FindInChat(); break;
                case Key.K: SetPanel(true); Filter.Focus(); Filter.SelectAll(); break;
                case Key.OemPeriod: ShowActions(null, null); break;
                case Key.OemComma: Settings(null, null); break;
                case Key.D: Navigate("machines"); break;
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
            if (e.Key == Key.Escape && Busy) StopOperation();
            else if (e.Key == Key.Escape && speaking != null) StopSpeech();
            else if (e.Key == Key.Escape && compact && SideBar.Visibility == Visibility.Visible) { SetPanel(false); Draft.Focus(); }
            else if (e.Key == Key.Escape && Filter.IsKeyboardFocused) { Filter.Clear(); Draft.Focus(); }
            else if (e.Key == Key.Escape && sharedPending && !e.IsRepeat) StopPending();
            else if (e.Key == Key.F1) Help();
            else if (e.Key == Key.F5) Reload(null, null);
            else if (e.Key == Key.F2) RenameChat(null, null);
            else if (e.Key == Key.Enter && Filter.IsKeyboardFocused) OpenFirstMatch();
            else if (e.Key == Key.Enter && Draft.IsKeyboardFocused)
            {
                if (responding && UsingService && sharedPending) _ = SendShared(false);
                else if (responding) SetStatus("Draft kept. Send it after this reply, or use Esc to stop the reply.");
                else if (!Busy && (UsingService || Selected != null)) SendOrStop(null, null);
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
    void NewChatShortcut(bool repeat)
    {
        if (repeat || !loaded) return;
        // A temporarily unavailable project must never fall through to a general chat.
        if (OnPage && Pages.Content is ProjectPage { SelectedId.Length: > 0 } project)
        {
            if (!Busy) project.StartChat();
        }
        else NewChat(null, null);
    }
    void NewChat(object? sender, RoutedEventArgs? e)
    {
        if (!loaded || !Free(() => NewChat(sender, e))) return;
        if (!OnPage && !current.Temporary && current.Turns.Count == 0 && current.ServiceId == null && (!connected || session != null)) { Draft.Focus(); return; }
        Scope.SelectedIndex = 0; Filter.Clear();
        if (compact) SetPanel(false);
        if (current.ServiceId == "" && current.ProjectId == "" && connected && session == null) { Back(); Draft.Focus(); return; }
        OpenConversation(Fresh());
    }
    void OpenConversation(Conversation next)
    {
        if (Busy || !loaded) { SetStatus("Stop the current operation to switch chats."); return; }
        if (current != next && current.Temporary && current.Turns.Count > 0 &&
            !Sheet.Confirm(this, "Leave temporary chat?", "The messages and any draft in this window will be discarded.", "Leave chat")) return;
        if (current != next && current.Turns.Count == 0 && string.IsNullOrEmpty(current.ServiceId) && (current.Draft.Length > 0 || current.PendingImage != null) &&
            !Sheet.Confirm(this, "Discard this draft?", "Your unsent text and photo will be lost.", "Discard")) return;
        if (compact) SetPanel(false);
        if (OnPage) Back();
        EndApprovalWatch();
        if (current != next)
        {
            if (dictation != null) CancelDictation();
            talk?.End();
            if (current.ServiceId is { Length: > 0 }) current.Turns.Clear();
            sharedPending = false;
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
        CheckpointDrafts();
        Draft.IsUndoEnabled = true;
        DisplayImage();
        Web.IsChecked = current.Search ?? options.SearchDefault; RenderHistory(); RenderChat(); Controls();
        if (current.Earlier || current.Archived)
        {
            SetStatus(current.Earlier ? "Earlier chat   ·   The original stays in its profile." : "Archived   ·   Restore to continue this chat.");
            ContinueHere.Focus();
        }
        else
        {
            if (UsingService) ServiceReady();
            else
            {
                Connection.Text = session != null ? "On this PC" : api.Java ? "Oracle Java" : "Local server";
                Endpoint.Text = $"127.0.0.1:{api.Port}";
                if (Selected != null) Ready();
                else if (connected && !readingModels && !startingLocal && Application.Current is not App { LayoutOnly: true }) _ = ReadModels();
            }
            Draft.Focus();
        }
    }
    void DeleteChat(object sender, RoutedEventArgs e)
    {
        if (Busy || current.Earlier || !current.Archived || current.Turns.Count == 0 || !Sheet.Confirm(this, "Delete conversation?",
            "This permanently removes this chat and its saved photos from this PC.", "Delete")) return;
        try { db.Delete(current); history.Remove(current); Scope.SelectedIndex = 0; OpenConversation(new()); SetStatus("Archived chat deleted."); }
        catch (Exception error) { SetStatus(Friendly(error), true); }
    }
    void RenameChat(object? sender, RoutedEventArgs? e)
    {
        if (!loaded || Busy || current.Temporary || current.Earlier || current.Archived || current.Turns.Count == 0) return;
        var dialog = new NameSheet(this, current.Title);
        if (dialog.ShowDialog() != true || dialog.Result == current.Title) return;
        if (UsingService) { UpdateShared(dialog.Result, null); return; }
        string old = current.Title;
        var updated = current.Updated;
        current.Title = dialog.Result;
        try
        {
            db.Save(current); history.Remove(current); history.Insert(0, current);
            ThreadTitle.Text = current.Title; ThreadTitle.ToolTip = current.Title; RenderHistory();
        }
        catch (Exception error)
        {
            current.Title = old; current.Updated = updated;
            SetStatus(Friendly(error), true);
        }
    }
    bool closeAfterStop, closingReply;
    async Task StopThenClose(string target, Conversation chat, CancellationTokenSource? original)
    {
        try
        {
            if (exiting || current != chat || target != pendingReply || operation != original) return;
            bool ok = sendingShared ? await StopOperationAsync() : await StopPendingAsync(confirmed: true);
            if (!ok || exiting || current != chat || sendingShared || Busy)
            {
                if (!exiting) SetStatus("The stop couldn’t be confirmed. Check this chat before closing.", true);
                return;
            }
            closeAfterStop = true;
            Close();
        }
        finally { closingReply = closeAfterStop = false; }
    }
    void ClosingApp(object? sender, CancelEventArgs e)
    {
        if (exiting) return;
        if (!closeAfterStop && Application.Current is not App { Crashing: true } && IsLoaded)
        {
            if (stopping || closingReply || sendingDecision != null)
            {
                e.Cancel = true; SetStatus("Wait for the current decision or stop request to finish."); return;
            }
            if (sendingShared || sharedPending)
            {
                var reply = pendingReply;
                var original = operation;
                var chat = current;
                var sheet = new ExitReplySheet(this, CanDetachShared);
                if (sheet.ShowDialog() != true) { e.Cancel = true; return; }
                if (sendingShared || sharedPending)
                {
                    if (reply != pendingReply || current != chat || original != operation || sheet.LeaveRunning && !CanDetachShared)
                    {
                        SetStatus("The reply changed. Check it before closing."); e.Cancel = true; return;
                    }
                    if (!sheet.LeaveRunning)
                    {
                        e.Cancel = closingReply = true;
                        _ = Dispatcher.InvokeAsync(() => StopThenClose(reply, chat, original));
                        return;
                    }
                }
            }
            else
            {
                bool temporary = current.Temporary && (current.Turns.Count > 0 || current.Draft.Length > 0 || current.PendingImage != null);
                if ((Busy || temporary) && !Sheet.Confirm(this, "Close Oracle?",
                    (Busy ? "The current request will stop. " : "") + (temporary ? "This temporary chat and draft will be discarded." : ""),
                    "Close")) { e.Cancel = true; return; }
            }
        }
        if (Application.Current is not App { Crashing: true } && !CloseRecovery() &&
            !Sheet.Confirm(this, "A draft couldn’t be saved", "Stay to copy your draft, or close and lose unsaved changes.", "Close anyway"))
        { e.Cancel = true; return; }
        libraryPulse.Stop();
        Activated -= RefreshVisibleLibrary;
        StopUpdateWatch();
        if (Pages.Content is IDisposable page) page.Dispose();
        EndApprovalWatch();
        CancelHistorySearch();
        CloseVoice(); StopSpeech();
        lifetime.Cancel(); chats.Dispose(); modelTools.Dispose(); voice.Dispose(); lifetime.Dispose();
        activityTimer.Stop(); filterDelay.Stop();
        exiting = true; operation?.Cancel(); api.Dispose();
        try { owned.Dispose(); } catch { }
    }
}
