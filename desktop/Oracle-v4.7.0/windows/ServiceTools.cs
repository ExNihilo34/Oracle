using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

/// <summary>Local service controls. Constructing or opening the page never starts a model or changes a setting.</summary>
internal sealed class ServiceTools : UserControl, IDisposable
{
    readonly ServiceToolsApi api;
    readonly Action updated;
    readonly CancellationTokenSource lifetime = new();
    readonly DispatcherTimer timer = new() { Interval = TimeSpan.FromSeconds(4) };
    readonly Grid columns = new();
    readonly StackPanel catalog = new(), controls = new(), rows = new();
    readonly TextBox filter = new() { MaxLength = 120, MinHeight = 40, VerticalContentAlignment = VerticalAlignment.Center };
    readonly TextBlock headline, subtitle, facts, status, readiness, count;
    readonly WrapPanel checks = new() { Margin = new Thickness(0, 1, 0, 7) };
    readonly Button refresh, stop, check, test, parallel;
    readonly CheckBox web, screen;
    readonly Button unload, get;
    readonly StackPanel sizing = new() { Margin = new Thickness(0, 8, 0, 0) };
    readonly ComboBox size = new() { MinHeight = 39, MaxWidth = 380, HorizontalAlignment = HorizontalAlignment.Stretch, Margin = new Thickness(0, 4, 0, 4) };
    bool showing;
    ServiceToolsState? snapshot;
    bool closed, busy, refreshing, stopping, pendingRefresh;
    int shown = 30;
    DateTime pollUntil;
    internal ServiceModel? Current => snapshot?.Current;

    Brush ColorOf(string key) => (Brush)FindResource(key);

    TextBlock Note(string text, int size = 14, string brush = "Soft") => new()
    {
        Text = text, FontSize = size, Foreground = ColorOf(brush), TextWrapping = TextWrapping.Wrap,
        FontFamily = (FontFamily)FindResource(size >= 18 ? "DisplayFace" : "Face"),
        LineHeight = Math.Ceiling(size * 1.4), Margin = new Thickness(0, 2, 0, 2)
    };

    Button Command(string label, Action action, string style = "")
    {
        var button = new Button
        {
            Content = label, Margin = new Thickness(0, 4, 8, 4), Padding = new Thickness(13, 7, 13, 7),
            FontSize = 14, MinHeight = 36, VerticalAlignment = VerticalAlignment.Center
        };
        if (style.Length > 0) button.Style = (Style)FindResource(style);
        button.Click += (_, _) => action();
        return button;
    }

    CheckBox Switch(string title, bool forScreen)
    {
        var toggle = new CheckBox
        {
            Content = title, FontSize = 16, FontWeight = FontWeights.SemiBold,
            Margin = new Thickness(0, 3, 0, 8), MinHeight = 30
        };
        toggle.Click += (_, _) =>
        {
            var value = toggle.IsChecked == true;
            toggle.IsChecked = !value; // Only the service's confirmed state is displayed.
            if (snapshot == null || busy || closed) return;
            string note = (forScreen, value) switch
            {
                (true, true) => "Oracle will ask for approval on this PC. You must still enable the tool in each chat. Keep watching while it acts and press Esc to stop.",
                (true, false) => "This turns screen control off for every chat on this PC.",
                (false, true) => "Service chats with search enabled may send search terms to public search providers. Keep private information out of searches.",
                _ => "Service web searches and parallel lookups will be unavailable. This leaves the local chat setting unchanged."
            };
            string verb = value ? "Enable" : "Disable";
            if (Confirm($"{verb} {title.ToLowerInvariant()}?", note, verb))
                _ = Change(forScreen && value ? "Confirm the request on this PC…" : "Saving the setting…",
                    ct => api.SetEnabled(forScreen, value, ct));
        };
        return toggle;
    }

    Border Card(StackPanel content, bool highlight = false) => new()
    {
        Background = ColorOf(highlight ? "InputSurface" : "Panel"),
        BorderBrush = ColorOf(highlight ? "FocusEdge" : "Edge"), BorderThickness = new Thickness(1),
        CornerRadius = new CornerRadius(18), Padding = new Thickness(20, 16, 20, 16),
        Margin = new Thickness(0, 0, 0, 14), Child = content
    };

    public ServiceTools(OracleService service, Action back, Action machinesPage, Action parallelSearch, Action updated, Action? getModels = null)
    {
        api = new ServiceToolsApi(service);
        this.updated = updated;
        Background = ColorOf("Base");
        Foreground = ColorOf("Ink");
        FontFamily = (FontFamily)FindResource("Face");
        var surface = new DockPanel { Margin = new Thickness(18, 10, 10, 10), MaxWidth = 1270 };
        Content = surface;
        var bar = new DockPanel { Margin = new Thickness(0, 0, 0, 3) };
        DockPanel.SetDock(bar, Dock.Top);
        surface.Children.Add(bar);
        stop = Command("Stop screen", () => _ = Stop());
        stop.Foreground = ColorOf("Warn");
        stop.BorderBrush = ColorOf("Warn");
        stop.ToolTip = "Stop screen control immediately on this PC";
        DockPanel.SetDock(stop, Dock.Right);
        bar.Children.Add(stop);
        bar.Children.Add(Command("‹  Back", back, "Quiet"));
        refresh = Command("Refresh", Resume);
        bar.Children.Add(refresh);
        bar.Children.Add(new Border());
        status = Note("Choose a model or review service permissions.", 13);
        AutomationProperties.SetLiveSetting(status, AutomationLiveSetting.Polite);
        status.Margin = new Thickness(4, 0, 8, 11);
        DockPanel.SetDock(status, Dock.Top);
        surface.Children.Add(status);

        var body = new StackPanel { Margin = new Thickness(0, 0, 8, 8) };
        surface.Children.Add(new ScrollViewer
        {
            Content = body, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto
        });
        var hero = new StackPanel();
        var label = Note("ORACLE    /    MODELS & TOOLS", 13, "Mint");
        label.FontFamily = (FontFamily)FindResource("Mono");
        hero.Children.Add(label);
        hero.Children.Add(headline = Note("Selected model", 27, "Ink"));
        hero.Children.Add(subtitle = Note("Open this page to check Oracle.", 15, "Mint"));
        hero.Children.Add(facts = Note(""));
        var sizeName = Note("Context size", 14, "Ink");
        sizing.Children.Add(sizeName);
        AutomationProperties.SetLabeledBy(size, sizeName);
        AutomationProperties.SetHelpText(size, ContextSize.Note);
        size.SelectionChanged += (_, _) => { if (!showing && !size.IsDropDownOpen) ChangeSize(); };
        size.DropDownClosed += (_, _) => ChangeSize();
        // A new size reloads the model, so it is only taken from the open list, never from the wheel or an arrow key on the way past.
        size.IsTextSearchEnabled = false;
        size.PreviewMouseWheel += (_, e) =>
        {
            if (size.IsDropDownOpen) return;
            e.Handled = true;
            hero.RaiseEvent(new MouseWheelEventArgs(e.MouseDevice, e.Timestamp, e.Delta) { RoutedEvent = MouseWheelEvent, Source = size });
        };
        size.PreviewKeyDown += (_, e) =>
        {
            if (size.IsDropDownOpen || e.Key is not (Key.Up or Key.Down or Key.Left or Key.Right or Key.Home or Key.End or Key.PageUp or Key.PageDown)) return;
            e.Handled = true;
            size.IsDropDownOpen = e.Key is Key.Up or Key.Down;
        };
        var sizeRow = new Grid { HorizontalAlignment = HorizontalAlignment.Left };
        sizeRow.Children.Add(size);
        sizing.Children.Add(sizeRow);
        sizing.Children.Add(Note(ContextSize.Note, 13));
        hero.Children.Add(sizing);
        unload = Command("Unload model", Unload);
        unload.HorizontalAlignment = HorizontalAlignment.Left;
        unload.Margin = new Thickness(0, 10, 0, 2);
        unload.ToolTip = "Frees the memory it uses, for example before a game. Your next message loads it again.";
        AutomationProperties.SetHelpText(unload, (string)unload.ToolTip);
        hero.Children.Add(unload);
        body.Children.Add(Card(hero, true));
        columns.ColumnDefinitions.Add(new ColumnDefinition());
        columns.ColumnDefinitions.Add(new ColumnDefinition());
        columns.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        columns.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        columns.Children.Add(catalog);
        columns.Children.Add(controls);
        body.Children.Add(columns);

        var webPanel = new StackPanel();
        webPanel.Children.Add(web = Switch("Web search", false));
        webPanel.Children.Add(Note("Service chats can search when enabled in the chat. Parallel search keeps results separate from screen control."));
        parallel = Command("Parallel search", parallelSearch);
        parallel.HorizontalAlignment = HorizontalAlignment.Left;
        webPanel.Children.Add(parallel);
        controls.Children.Add(Card(webPanel));
        var screenPanel = new StackPanel();
        screenPanel.Children.Add(screen = Switch("Screen control", true));
        screenPanel.Children.Add(checks);
        screenPanel.Children.Add(readiness = Note(""));
        var actions = new WrapPanel { Margin = new Thickness(0, 9, 0, 0) };
        actions.Children.Add(check = Command("Check this PC", CheckPc));
        actions.Children.Add(test = Command("Test model", TestModel));
        screenPanel.Children.Add(actions);
        controls.Children.Add(Card(screenPanel));
        var machines = new StackPanel();
        machines.Children.Add(Note("Machines", 17, "Ink"));
        machines.Children.Add(Note("See each machine’s connection and activity before sending work to it, or add another Mac or PC."));
        var machine = Command("Your machines", machinesPage);
        machine.HorizontalAlignment = HorizontalAlignment.Left;
        machines.Children.Add(machine);
        controls.Children.Add(Card(machines));

        var list = new StackPanel();
        list.Children.Add(count = Note("Available models", 19, "Ink"));
        var hint = Note("Filter by model or machine", 13);
        list.Children.Add(hint);
        AutomationProperties.SetLabeledBy(filter, hint);
        filter.Margin = new Thickness(0, 5, 0, 6);
        filter.TextChanged += (_, _) => { shown = 30; Populate(); };
        list.Children.Add(filter);
        get = Command("Get models…", () => getModels?.Invoke());
        get.HorizontalAlignment = HorizontalAlignment.Left;
        get.Visibility = Visibility.Collapsed;
        list.Children.Add(get);
        list.Children.Add(rows);
        catalog.Children.Add(Card(list));
        body.SizeChanged += (_, e) => ArrangeCards(e.NewSize.Width);
        ArrangeCards(0);
        EnableControls();
        timer.Tick += Poll;
        IsVisibleChanged += (_, _) => { if (!IsVisible) timer.Stop(); };
    }

    void ArrangeCards(double width)
    {
        bool wide = width >= 820;
        columns.ColumnDefinitions[0].Width = new GridLength(wide ? 1.4 : 1, GridUnitType.Star);
        columns.ColumnDefinitions[1].Width = new GridLength(wide ? 1 : 0, GridUnitType.Star);
        Grid.SetColumn(controls, wide ? 1 : 0);
        Grid.SetRow(catalog, wide ? 0 : 1);
        catalog.Margin = new Thickness(0, 0, wide ? 14 : 0, 0);
    }

    void Notify(string text, bool warn = false)
    {
        status.Text = text;
        status.Foreground = ColorOf(warn ? "Warn" : "Soft");
    }

    void EnableControls()
    {
        bool ready = snapshot is { Active: false } && !busy && !closed && !stopping;
        rows.IsEnabled = ready;
        refresh.IsEnabled = !busy && !closed && !refreshing;
        stop.IsEnabled = !stopping && !closed;
        web.IsEnabled = ready;
        screen.IsEnabled = ready && snapshot is { ScreenEnabled: true } or { Checked: true, Available: true, Linked: false };
        check.IsEnabled = ready && snapshot is { Available: true, Linked: false };
        test.IsEnabled = ready && snapshot is { CanTest: true };
        parallel.IsEnabled = !closed && snapshot is { Web: true };
        size.IsEnabled = unload.IsEnabled = ready;
    }

    void CheckBadge(string text, string tone)
    {
        var caption = Note(text, 13, tone);
        caption.FontWeight = FontWeights.SemiBold;
        checks.Children.Add(new Border
        {
            Child = caption, CornerRadius = new CornerRadius(8), Padding = new Thickness(10, 3, 10, 3),
            Background = ColorOf("InputSurface"), BorderBrush = ColorOf("Edge"),
            BorderThickness = new Thickness(1), Margin = new Thickness(0, 0, 7, 4)
        });
    }

    void Display(ServiceToolsState? value)
    {
        snapshot = value;
        var model = value?.Current;
        headline.Text = model?.Name ?? (value == null ? "Service unavailable" : "Choose a model");
        subtitle.Text = model == null ? "" : $"{model.Destination}   ·   {model.State}";
        facts.Text = model == null ? "The Oracle service shares its selected model across chats."
            : model.Reason.Length > 0 ? model.Reason + "\n" + model.Details : model.Details;
        unload.Visibility = model is { Loaded: true } or { State: "loading" } ? Visibility.Visible : Visibility.Collapsed;
        // Another machine's models are looked after there.
        get.Visibility = value is { Home: "" } ? Visibility.Visible : Visibility.Collapsed;
        ShowSize();
        web.IsChecked = value?.Web == true;
        screen.IsChecked = value?.ScreenEnabled == true;
        checks.Children.Clear();
        if (value == null) CheckBadge("Status unavailable", "Soft");
        else
        {
            CheckBadge(value.Checked ? "PC  ·  Passed" : "PC  ·  Check needed", value.Checked ? "Mint" : "Soft");
            CheckBadge(value.Verdict switch
            {
                "pass" => "Model  ·  Passed",
                "fail" => "Model  ·  Failed",
                _ => "Model  ·  Not tested"
            }, value.Verdict switch { "pass" => "Mint", "fail" => "Warn", _ => "Ink" });
        }
        bool suggestTest = value is { CanTest: true, Checked: true, Available: true, Verdict: not "pass" };
        test.BorderBrush = ColorOf(suggestTest ? "Mint" : "Edge");
        test.Foreground = ColorOf(suggestTest ? "Mint" : "Ink");
        test.ToolTip = value?.CanTest == true ? "Use a sample image only. No mouse movements or desktop capture." :
            value?.Readiness ?? "Refresh to check the selected model.";
        ToolTipService.SetShowOnDisabled(test, true);
        readiness.Text = value?.Readiness ?? "Refresh when the local service is running.";
        readiness.Foreground = ColorOf(value is { Active: true } or { Verdict: "fail" } ? "Warn" : "Soft");
        stop.Background = ColorOf(value is { Active: true } ? "Raised" : "Panel");
        Populate();
        EnableControls();
    }

    // Shows what the service has. An open list is left alone; it is brought up to date when it closes.
    void ShowSize()
    {
        sizing.Visibility = Current?.Setting != null ? Visibility.Visible : Visibility.Collapsed;
        if (size.IsDropDownOpen || Current is not { Setting: int setting } model) return;
        showing = true;
        try
        {
            var choices = ContextSize.Rows(setting, model.Maximum);
            if (size.ItemsSource is not ContextRow[] listed || !listed.SequenceEqual(choices)) size.ItemsSource = choices;
            int now = ContextSize.Checked(setting, model.Maximum);
            size.SelectedItem = choices.FirstOrDefault(c => c.Value == now);
        }
        finally { showing = false; }
    }

    void ChangeSize()
    {
        var chosen = (size.SelectedItem as ContextRow)?.Value;
        var model = Current;
        ShowSize(); // Only the service's confirmed size is displayed.
        if (chosen is not int value || model?.Setting is not int setting || busy || closed || value == ContextSize.Checked(setting, model.Maximum)) return;
        _ = Change("Saving the context size…", ct => api.SetContext(model, value, ct), true);
    }

    void Unload()
    {
        if (Current != null) _ = Change("Unloading the model…", api.Unload, true);
    }

    void Populate()
    {
        rows.Children.Clear();
        string term = filter.Text.Trim();
        var matches = snapshot?.Models.Where(m => m.Name.Contains(term, StringComparison.CurrentCultureIgnoreCase) ||
            m.Destination.Contains(term, StringComparison.CurrentCultureIgnoreCase) ||
            m.Quant.Contains(term, StringComparison.OrdinalIgnoreCase)).ToArray() ?? [];
        count.Text = $"Available models   ·   {matches.Length:N0}";
        if (snapshot is { SkippedModels: > 0 } partialList)
            rows.Children.Add(Note(partialList.SkippedModels == 1 ?
                "1 model could not be read. Refresh to try again." :
                $"{partialList.SkippedModels:N0} models could not be read. Refresh to try again.", 13, "Warn"));
        if (matches.Length == 0) rows.Children.Add(Note(term.Length > 0 ? "No matching models." : "No models listed."));
        foreach (var model in matches.Take(shown))
        {
            bool current = model.Id == Current?.Id;
            var row = new StackPanel { Margin = new Thickness(0, 10, 0, 8) };
            row.Children.Add(Note(model.Name, 17, current ? "Mint" : "Ink"));
            row.Children.Add(Note($"{model.Destination}   ·   {model.State}", 14, "Ink"));
            row.Children.Add(Note(model.Details, 13));
            if (!model.Usable || current && (model.Loaded || model.State == "loading"))
                row.Children.Add(Note(model.Usable ? "Selected" : "Unavailable", 13, model.Usable ? "Mint" : "Warn"));
            else
            {
                var button = Command(current ? "Load model" : "Use model", () => SelectModel(model));
                button.HorizontalAlignment = HorizontalAlignment.Left;
                AutomationProperties.SetName(button, $"Use {model.Name} on {model.Destination}");
                row.Children.Add(button);
            }
            rows.Children.Add(new Border
            {
                BorderBrush = ColorOf("Edge"), BorderThickness = new Thickness(0, 1, 0, 0),
                Child = row, Margin = new Thickness(0, 6, 0, 0)
            });
        }
        if (matches.Length > shown) rows.Children.Add(Command("Show more models", () => { shown += 30; Populate(); }));
    }

    bool Confirm(string title, string detail, string action) =>
        !closed && !busy && Window.GetWindow(this) is Window owner && Sheet.Confirm(owner, title, detail, action);

    void SelectModel(ServiceModel model)
    {
        string remote = model.Remote ? " Other machines may receive chat content." : "";
        string note = $"{model.Name}   ·   {model.Destination}\n\nThis changes the shared model for service chats. It can replace a queued switch and may wait for current replies to finish." + remote;
        if (Confirm("Use this model?", note, "Use model"))
            _ = Change("Requesting the selected model…", ct => api.Select(model, ct), true);
    }

    void CheckPc()
    {
        if (Confirm("Check this PC?", "Oracle briefly moves the pointer and types in its own test window. Leave the mouse and keyboard alone until it finishes.", "Run check"))
            _ = Change("Checking the desktop…", api.CheckPc);
    }

    void TestModel()
    {
        if (Current is not ServiceModel model) return;
        var note = $"{model.Name}   ·   {model.Destination}\n\nOracle tests nine targets on a generated picture. It won’t capture the desktop or click anything. The new result replaces the earlier score.";
        if (Confirm("Test pointing accuracy?", note, "Test model"))
            _ = Change("Testing nine targets. This can take several minutes…", ct => api.Test(model, ct));
    }

    void Poll(object? sender, EventArgs args)
    {
        if (!IsVisible || closed || snapshot == null ||
            (snapshot is not { Active: true } && DateTime.UtcNow >= pollUntil)) { timer.Stop(); return; }
        if (!busy && !refreshing && !stopping) _ = Reload(false);
    }

    public void Resume()
    {
        if (closed) return;
        if (busy || refreshing) { pendingRefresh = true; return; }
        _ = Reload(true);
    }

    async Task Reload(bool announce)
    {
        if (closed || refreshing) return;
        refreshing = true;
        EnableControls();
        if (announce) Notify("Reading service status…");
        try
        {
            var next = await api.Load(lifetime.Token);
            if (closed) return;
            var before = snapshot;
            Display(next);
            if (before != null && (before.Current != next.Current || before.Verdict != next.Verdict ||
                before.Web != next.Web || before.ScreenEnabled != next.ScreenEnabled)) updated();
            if (announce) Notify(next.Active ? "Screen control is active on this PC." : "Connected to Oracle on this PC.");
            if (next.Active || DateTime.UtcNow < pollUntil) timer.Start();
        }
        catch (Exception error)
        {
            if (!closed)
            {
                Display(null);
                Notify(error is Notice ? error.Message : "Service information is unavailable. Refresh and try again.", true);
            }
        }
        finally
        {
            refreshing = false;
            if (!closed) EnableControls();
            if (pendingRefresh && !busy && !closed) { pendingRefresh = false; Resume(); }
        }
    }

    async Task Change(string message, Func<CancellationToken, Task<string>> operation, bool selecting = false)
    {
        if (busy || closed || stopping) return;
        busy = true; EnableControls(); Notify(message);
        try
        {
            string result = await operation(lifetime.Token);
            if (closed) return;
            if (selecting) pollUntil = DateTime.UtcNow.AddMinutes(2);
            Notify(result, result.Contains("failed", StringComparison.OrdinalIgnoreCase));
            updated();
        }
        catch (Exception error)
        {
            if (!closed) Notify(error is Notice ? error.Message : "Couldn’t confirm the change. Check the current status.", true);
        }
        finally
        {
            busy = false;
            if (!closed)
            {
                if (refreshing) pendingRefresh = true;
                else await Reload(false);
            }
        }
    }

    // Keep the stop path independent of the model test and other long requests.
    async Task Stop()
    {
        if (closed || stopping) return;
        stopping = true; EnableControls();
        try
        {
            string result = await api.Stop(lifetime.Token);
            if (!closed) { Notify(result); updated(); }
        }
        catch (Exception)
        {
            if (!closed) Notify("Couldn’t confirm the stop. Press Esc on this PC now.", true);
        }
        finally
        {
            stopping = false;
            if (!closed)
            {
                EnableControls();
                if (refreshing || busy) pendingRefresh = true;
                else await Reload(false);
            }
        }
    }

    public void Dispose()
    {
        if (closed) return;
        closed = true; timer.Stop(); timer.Tick -= Poll;
        lifetime.Cancel(); api.Dispose(); lifetime.Dispose();
    }
}
