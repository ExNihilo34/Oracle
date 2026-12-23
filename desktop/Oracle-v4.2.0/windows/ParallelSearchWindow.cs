using System.Globalization;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

// A separate top-level window keeps public excerpts out of the conversation, the
// screen agent and chat history. It never activates or restores itself.
internal sealed class ParallelSearchWindow : Window
{
    const uint ExcludeFromCapture = 0x11;
    [DllImport("user32.dll")]
    static extern bool SetWindowDisplayAffinity(nint hwnd, uint affinity);
    [DllImport("user32.dll")]
    static extern bool GetWindowDisplayAffinity(nint hwnd, out uint affinity);
    [DllImport("user32.dll")]
    static extern nint GetMessageExtraInfo();

    // ORACLE_TAG in winscreen.py marks the controller's injected input.
    internal static bool IsOracleInput(nint tag) => unchecked((uint)tag) == 0x4F52434C;
    static bool ControllerInput => IsOracleInput(GetMessageExtraInfo());
    readonly ParallelLookup lookup;
    readonly DispatcherTimer guard = new() { Interval = TimeSpan.FromSeconds(1) };
    readonly StackPanel results = new();
    readonly ScrollViewer viewport = new() { VerticalScrollBarVisibility = ScrollBarVisibility.Auto };
    readonly TextBlock status, count, preview;
    internal readonly TextBox Query = new()
    {
        MaxLength = 150, AcceptsReturn = false, IsUndoEnabled = false, AllowDrop = false,
        FontSize = 17, Padding = new Thickness(13, 10, 13, 10), ContextMenu = null,
        TextWrapping = TextWrapping.NoWrap, VerticalContentAlignment = VerticalAlignment.Center
    };
    internal readonly Button SearchNow, Queue, Clear;
    internal bool Protected { get; private set; }
    internal string StatusText => status.Text;
    internal int ResultCount => results.Children.Count;
    CancellationTokenSource? operation;
    nint handle;
    bool closed;

    internal ParallelSearchWindow(Window owner, OracleService service)
    {
        lookup = new ParallelLookup(service);
        Title = "Parallel search – Oracle";
        Style = (Style)FindResource("Glass");
        Owner = owner;
        ShowActivated = false;
        ShowInTaskbar = false;
        WindowStartupLocation = WindowStartupLocation.CenterOwner;
        Width = Math.Min(625, SystemParameters.WorkArea.Width - 24);
        Height = Math.Min(525, SystemParameters.WorkArea.Height - 24);
        MinWidth = 435; MinHeight = 395;
        status = Label("", 14);
        AutomationProperties.SetLiveSetting(status, AutomationLiveSetting.Polite);
        count = Label("0 / 150", 13);
        preview = Label("", 14, "Ink");
        Query.Background = Paint("InputSurface");
        Query.BorderBrush = Paint("InputEdge");
        Query.TextChanged += (_, _) => Edited();
        AutomationProperties.SetName(Query, "Public search terms");
        SearchNow = Action("Search now");
        Queue = Action("Search on next run");
        Queue.Style = (Style)FindResource("Primary");
        Clear = Action("Clear");
        Clear.Style = (Style)FindResource("Quiet");
        Clear.Click += (_, _) => Reset();
        BindApproval(Queue, true);
        BindApproval(SearchNow, false);

        // Keep clipboard commands, text dragging and transient menus out of
        // the protected surface, including native TextBox editing shortcuts.
        ContextMenuOpening += (_, e) => e.Handled = true;
        ToolTipOpening += (_, e) => e.Handled = true;
        DataObject.AddCopyingHandler(Query, (_, e) => e.CancelCommand());
        DataObject.AddPastingHandler(Query, (_, e) => e.CancelCommand());
        CommandManager.AddPreviewCanExecuteHandler(Query, (_, e) =>
        {
            if (e.Command == ApplicationCommands.Copy || e.Command == ApplicationCommands.Cut ||
                e.Command == ApplicationCommands.Paste)
            { e.CanExecute = false; e.Handled = true; }
        });
        PreviewKeyDown += (_, e) =>
        {
            if (ControllerInput || e.Key == Key.Enter) e.Handled = true;
            else if (e.Key == Key.Escape) { e.Handled = true; Reset(); }
        };
        PreviewTextInput += (_, e) => { if (ControllerInput) e.Handled = true; };
        PreviewMouseDown += (_, e) => { if (ControllerInput) e.Handled = true; };
        PreviewMouseUp += (_, e) => { if (ControllerInput) e.Handled = true; };
        guard.Tick += (_, _) => VerifyProtection();
    }

    protected override void OnSourceInitialized(EventArgs e)
    {
        base.OnSourceInitialized(e);
        handle = new WindowInteropHelper(this).Handle;
        var source = HwndSource.FromHwnd(handle);
        if (source != null && OperatingSystem.IsWindowsVersionAtLeast(10, 0, 19041) &&
            SetWindowDisplayAffinity(handle, ExcludeFromCapture))
        {
            source.AddHook(FilterController);
            Protected = true;
        }
        // No field or result enters the visual tree before Windows confirms.
        if (!VerifyProtection()) return;
        Content = Build();
        Edited();
        guard.Start();
    }

    static nint FilterController(nint hwnd, int message, nint wParam, nint lParam, ref bool handled)
    {
        if ((message is (>= 0x100 and <= 0x10F) or (>= 0x200 and <= 0x20E)) && ControllerInput)
            handled = true;
        return 0;
    }

    bool VerifyProtection()
    {
        if (closed) return false;
        if (Protected && GetWindowDisplayAffinity(handle, out var affinity) && affinity == ExcludeFromCapture)
            return true;
        Protected = false;
        guard.Stop();
        Reset();
        status.Text = "Windows couldn’t exclude this window from screen capture. Search is unavailable. Close the window and try again.";
        status.Foreground = Paint("Warn");
        Content = new Border { Child = Label(status.Text, 16, "Warn"), Padding = new Thickness(26) };
        return false;
    }

    Brush Paint(string name) => (Brush)FindResource(name);
    TextBlock Label(string text, double size, string color = "Soft") => new()
    {
        Text = text, FontSize = size, LineHeight = Math.Ceiling(size * 1.42), Foreground = Paint(color),
        TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center
    };
    static Button Action(string text) => new()
    {
        Content = text, Margin = new Thickness(0, 0, 8, 6), Padding = new Thickness(14, 8, 14, 8),
        FontSize = 14, FontWeight = FontWeights.SemiBold, MinHeight = 39
    };

    UIElement Build()
    {
        var root = new DockPanel { Background = Paint("Pane") };
        var head = new DockPanel { Margin = new Thickness(24, 22, 24, 15) };
        var icon = Label("\uE774", 21, "Mint");
        icon.FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets");
        icon.HorizontalAlignment = HorizontalAlignment.Center;
        head.Children.Add(new Border
        {
            Child = icon, Width = 46, Height = 46, CornerRadius = new CornerRadius(14),
            Background = Paint("Raised"), BorderBrush = Paint("InputEdge"), BorderThickness = new Thickness(1),
            Margin = new Thickness(0, 0, 14, 0)
        });
        var title = Label("Parallel search", 24, "Ink");
        title.FontFamily = (FontFamily)FindResource("DisplayFace");
        head.Children.Add(title);
        DockPanel.SetDock(head, Dock.Top); root.Children.Add(head);
        var body = new StackPanel { Margin = new Thickness(24, 0, 24, 22) };
        body.Children.Add(Label("Bing receives the terms below. Results stay in this window, separate from chats and screen control.", 15));
        var field = new DockPanel { Margin = new Thickness(0, 19, 0, 6) };
        DockPanel.SetDock(count, Dock.Right); field.Children.Add(count);
        field.Children.Add(Label("Public search terms", 14, "Mint"));
        body.Children.Add(field);
        body.Children.Add(Query);
        preview.Margin = new Thickness(0, 8, 0, 0);
        body.Children.Add(preview);
        var actions = new WrapPanel { Margin = new Thickness(0, 14, 0, 4) };
        actions.Children.Add(Queue); actions.Children.Add(SearchNow); actions.Children.Add(Clear);
        body.Children.Add(actions);
        body.Children.Add(Label("Start screen control within five minutes of queuing. You can minimize this panel. Closing it cancels a queued search.", 13));
        var report = new Border
        {
            Background = Paint("Side"), BorderBrush = Paint("Subtle"), BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(12), Padding = new Thickness(14, 11, 14, 11),
            Margin = new Thickness(0, 17, 0, 3), Child = status
        };
        body.Children.Add(report);
        body.Children.Add(results);
        viewport.Content = body;
        root.Children.Add(viewport);
        return root;
    }

    void BindApproval(Button button, bool wait)
    {
        // Require a matching press and release inside this button. Keyboard
        // defaults and programmatic Click events cannot send a public query.
        string? pressed = null;
        button.PreviewMouseLeftButtonDown += (_, _) =>
            pressed = IsActive && !ControllerInput ? Query.Text : null;
        button.LostMouseCapture += (_, _) => pressed = null;
        button.PreviewMouseLeftButtonUp += (_, e) =>
        {
            var terms = pressed;
            pressed = null;
            if (terms is null || terms != Query.Text || !IsActive || ControllerInput || !button.IsMouseCaptured ||
                !button.IsPressed || !new Rect(button.RenderSize).Contains(e.GetPosition(button))) return;
            _ = Search(terms.Trim(), wait);
        };
    }

    void Edited()
    {
        results.Children.Clear();
        var terms = Query.Text.Trim();
        count.Text = $"{Query.Text.Length} / 150";
        // Long terms can scroll out of sight in a single-line input.
        preview.Text = terms;
        preview.Visibility = terms.Length > 24 ? Visibility.Visible : Visibility.Collapsed;
        bool valid = Gateway.PublicQuery(terms);
        Queue.IsEnabled = SearchNow.IsEnabled = Protected && operation == null && valid;
        bool warning = terms.Length > 1 && !valid;
        status.Foreground = Paint(warning ? "Warn" : "Soft");
        status.Text = warning ? "Use public words only. Remove personal details, addresses, long numbers and links."
            : "Review your terms before clicking a search button. Closing this window clears the results.";
    }

    void Reset()
    {
        operation?.Cancel();
        Query.Clear();
        Edited();
        viewport.ScrollToTop();
    }

    async Task Search(string terms, bool wait)
    {
        if (operation != null || !Gateway.PublicQuery(terms) || !VerifyProtection()) return;
        using var pending = new CancellationTokenSource();
        operation = pending;
        Query.IsReadOnly = true;
        Queue.IsEnabled = SearchNow.IsEnabled = false;
        Clear.Content = "Cancel";
        results.Children.Clear();
        status.Foreground = Paint("Mint");
        status.Text = wait ? "Queued once. Start screen control in Oracle within five minutes." : "Searching Bing…";
        try
        {
            var items = await lookup.Run(terms, wait, pending.Token);
            if (pending.IsCancellationRequested || !VerifyProtection()) return;
            foreach (var item in items) AddResult(item);
            status.Text = ResultCount == 0 ? "No usable results. Try different terms."
                : "Web excerpts · Check each source before following its advice.";
        }
        catch (Exception error) when (error is Notice or HttpRequestException or OperationCanceledException
            or System.IO.IOException or ObjectDisposedException or TimeoutException)
        {
            if (pending.IsCancellationRequested || !VerifyProtection()) return;
            status.Foreground = Paint("Warn");
            status.Text = error is Notice ? error.Message : "Search unavailable. Check your connection and try again.";
        }
        finally
        {
            operation = null;
            if (!closed && Protected)
            {
                Query.IsReadOnly = false;
                Queue.IsEnabled = SearchNow.IsEnabled = Gateway.PublicQuery(Query.Text.Trim());
                Clear.Content = "Clear";
            }
        }
    }

    void AddResult(Citation item)
    {
        // Untrusted excerpts are inert text. Keep the ASCII host separate
        // from the page-supplied title and never expose a navigable address.
        if (!Privacy.ValidCitation(item)) return;
        static string Plain(string value) => new(value.Where(c => char.GetUnicodeCategory(c)
            is not (UnicodeCategory.Format or UnicodeCategory.LineSeparator or UnicodeCategory.ParagraphSeparator)).ToArray());
        string domain;
        try { domain = new Uri(item.Address).IdnHost; }
        catch (UriFormatException) { return; }
        var body = new StackPanel();
        var host = Label(domain, 13, "Mint");
        body.Children.Add(host);
        var title = Label(Plain(item.Title), 17, "Ink");
        title.FontWeight = FontWeights.SemiBold;
        title.Margin = new Thickness(0, 4, 0, 5);
        body.Children.Add(title);
        body.Children.Add(Label(Plain(item.Excerpt), 14));
        results.Children.Add(new Border
        {
            Child = body, Background = Paint("InputSurface"), BorderBrush = Paint("InputEdge"),
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(15), Padding = new Thickness(16, 12, 16, 14),
            Margin = new Thickness(0, 10, 0, 0)
        });
    }

    protected override void OnClosed(EventArgs e)
    {
        closed = true;
        Protected = false;
        guard.Stop();
        Reset();
        lookup.Dispose();
        base.OnClosed(e);
    }
}
