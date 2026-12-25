using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

internal sealed class MachinePage : UserControl, IDisposable
{
    readonly MachineMonitor monitor;
    readonly DispatcherTimer timer = new(DispatcherPriority.Background) { Interval = TimeSpan.FromSeconds(3) };
    readonly StackPanel page = new() { MaxWidth = 1090 };
    readonly StackPanel catalog = new();
    readonly TextBlock status = Text("Checking…", 13), machine = Text("", 14);
    readonly TextBlock detail = Text("", 13), timestamp = Text("", 12);
    readonly TextBlock running = Text("Checking…", 20, "Ink"), activity = Text("", 13);
    readonly TextBlock speed = Text("—", 22, "Ink"), speedLabel = Text("Reply speed", 12);
    readonly TextBlock heading = Text("Models", 19, "Ink");
    readonly TextBlock empty = Text("Checking which models are available…", 14);
    readonly TextBlock title = Text("Machines", 46, "Ink");
    readonly Border lamp = new() { Width = 7, Height = 7, CornerRadius = new(4), Margin = new(0, 1, 7, 0) };
    readonly DeviceArt art = new() { Width = 332, Height = 166, HorizontalAlignment = HorizontalAlignment.Right, IsHitTestVisible = false };
    readonly Meter cpu = new("CPU", Color.FromRgb(99, 255, 189));
    readonly Meter gpu = new("GPU", Color.FromRgb(102, 220, 244));
    readonly Meter ram = new("Memory", Color.FromRgb(166, 182, 255));
    readonly MachineLinks links;
    readonly OracleService service;
    readonly WrapPanel machines = new() { Margin = new(-4, 0, -4, 12) };
    readonly Button refresh, more, admin, pause, remove;
    readonly DockPanel listTitle = new() { Margin = new(2, 17, 0, 8) };
    readonly WrapPanel manage = new() { Margin = new(-4, 12, -4, 0) };
    readonly TextBlock pauseLabel;
    PairedMachine? selected;
    IReadOnlyList<PairedMachine> paired = [];
    bool changing;
    // The last chosen machine, for as long as the app runs.
    static string chosen = "";
    readonly StackPanel performance = new();
    readonly Border banner;
    readonly Grid serving = new();
    readonly StackPanel throughput = new();
    readonly ColumnDefinition rateColumn = new() { Width = GridLength.Auto };
    CancellationTokenSource? request;
    Window? host;
    bool resumed, disposed;
    int visibleModels = 6;
    IReadOnlyList<MachineModel> inventory = [];

    static Brush B(string name) => (Brush)Application.Current.FindResource(name);
    static TextBlock Text(string value, double size, string color = "Soft") => new()
    {
        Text = value, Foreground = B(color), FontSize = size, VerticalAlignment = VerticalAlignment.Center,
        FontFamily = (FontFamily)Application.Current.FindResource(size >= 18 ? "DisplayFace" : "Face"),
        TextWrapping = TextWrapping.Wrap
    };
    static Border Tile(UIElement child, Thickness padding) => new()
    {
        Child = child, Background = B("Panel"), BorderBrush = B("Edge"), BorderThickness = new(1),
        CornerRadius = new(16), Padding = padding
    };
    static Button Command(string label, string glyph, Action run, string style = "Quiet", bool iconOnly = false)
    {
        var line = new StackPanel { Orientation = Orientation.Horizontal };
        line.Children.Add(new TextBlock
        {
            FontFamily = new FontFamily("Segoe Fluent Icons, Segoe MDL2 Assets"), FontSize = 15, Text = glyph,
            VerticalAlignment = VerticalAlignment.Center, Margin = new(0, 1, iconOnly ? 0 : 8, 0)
        });
        if (!iconOnly) line.Children.Add(new TextBlock { Text = label, VerticalAlignment = VerticalAlignment.Center });
        var button = new Button
        {
            Content = line, FontSize = 14, Style = (Style)Application.Current.FindResource(style),
            MinHeight = 36, MinWidth = 36, HorizontalContentAlignment = HorizontalAlignment.Center
        };
        if (iconOnly) button.ToolTip = label;
        AutomationProperties.SetName(button, label);
        button.Click += (_, _) => run();
        return button;
    }
    static void Right(DockPanel row, FrameworkElement item)
    {
        DockPanel.SetDock(item, Dock.Right);
        row.Children.Add(item);
    }

    internal MachinePage(OracleService service, Action back, Action models, Action chat, Action serverSettings)
    {
        this.service = service;
        monitor = new MachineMonitor(service);
        links = new MachineLinks(service);
        Background = B("Base");
        HorizontalContentAlignment = HorizontalAlignment.Stretch;
        VerticalContentAlignment = VerticalAlignment.Stretch;
        UseLayoutRounding = true;
        var layout = new DockPanel { Background = Background };
        Content = layout;
        var nav = new DockPanel { MaxWidth = 1090, Margin = new(14, 10, 14, 10) };
        var strip = new Border { Child = nav, BorderBrush = B("Subtle"), BorderThickness = new(0, 0, 0, 1) };
        DockPanel.SetDock(strip, Dock.Top);
        layout.Children.Add(strip);
        Right(nav, Command("Add a machine", "\uE710", AddMachine, "Primary"));
        admin = Command("Server mode", "\uE713", serverSettings);
        admin.Visibility = Visibility.Collapsed;
        admin.Margin = new(6, 0, 6, 0);
        Right(nav, admin);
        refresh = Command("Refresh machines", "\uE72C", Refresh, iconOnly: true);
        refresh.Margin = new(6, 0, 10, 0);
        Right(nav, refresh);
        var backButton = Command("Back", "\uE72B", back);
        backButton.HorizontalAlignment = HorizontalAlignment.Left;
        nav.Children.Add(backButton);
        timestamp.HorizontalAlignment = HorizontalAlignment.Right;
        nav.Children.Add(timestamp);
        var viewport = new ScrollViewer
        {
            Content = page, HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            PanningMode = PanningMode.VerticalOnly
        };
        layout.Children.Add(viewport);
        AutomationProperties.SetName(machines, "Your machines");
        page.Children.Add(machines);
        var header = new Grid { ClipToBounds = true };
        banner = Tile(header, new(0));
        banner.Background = B("InputSurface");
        banner.BorderBrush = B("InputEdge");
        page.Children.Add(banner);
        header.Children.Add(art);
        var identity = new StackPanel { Margin = new(23, 20, 18, 22), VerticalAlignment = VerticalAlignment.Center };
        header.Children.Add(identity);
        var top = new StackPanel { Orientation = Orientation.Horizontal };
        var section = Text("AI SERVER", 12, "Mint");
        section.FontFamily = (FontFamily)FindResource("Mono");
        section.Margin = new(0, 0, 16, 0);
        lamp.Background = B("Soft");
        top.Children.Add(section);
        top.Children.Add(lamp);
        top.Children.Add(status);
        identity.Children.Add(top);
        identity.Children.Add(title);
        machine.Margin = new(0, 3, 0, 0);
        identity.Children.Add(machine);
        detail.Margin = new(2, 12, 2, 0);
        detail.Visibility = Visibility.Collapsed;
        page.Children.Add(detail);
        var meters = new UniformGrid { Columns = 3, Rows = 1, Margin = new(-5, 13, -5, 0) };
        foreach (var meter in new[] { cpu, gpu, ram }) meters.Children.Add(meter.Box);
        page.Children.Add(meters);

        serving.ColumnDefinitions.Add(new ColumnDefinition());
        serving.ColumnDefinitions.Add(rateColumn);
        serving.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        serving.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        performance.VerticalAlignment = VerticalAlignment.Center;
        performance.Children.Add(Text("Model in memory", 12));
        running.Margin = new(0, 3, 0, 3);
        performance.Children.Add(running);
        performance.Children.Add(activity);
        serving.Children.Add(performance);
        throughput.VerticalAlignment = VerticalAlignment.Center;
        throughput.Children.Add(speedLabel);
        throughput.Children.Add(speed);
        serving.Children.Add(throughput);
        var work = Tile(serving, new(18, 13, 18, 14));
        work.Margin = new(0, 12, 0, 0);
        page.Children.Add(work);
        Right(listTitle, Command("Models", "\uE950", models));
        Right(listTitle, Command("New chat", "\uE8BD", chat));
        listTitle.Children.Add(heading);
        page.Children.Add(listTitle);
        var rows = new StackPanel();
        empty.Margin = new(0, 14, 0, 14);
        rows.Children.Add(empty);
        rows.Children.Add(catalog);
        more = Command("Show more models", "\uE70D", () => { visibleModels += 12; DrawModels(); });
        more.Visibility = Visibility.Collapsed;
        more.HorizontalAlignment = HorizontalAlignment.Center;
        rows.Children.Add(more);
        page.Children.Add(Tile(rows, new(16, 2, 16, 2)));
        pause = Command("Stop using for now", "\uE769", TogglePause);
        pauseLabel = (TextBlock)((StackPanel)pause.Content).Children[1];
        remove = Command("Remove…", "\uE74D", Remove);
        manage.Children.Add(pause);
        manage.Children.Add(remove);
        manage.Children.Add(Command("Let another machine use this PC", "\uE72D", Share));
        page.Children.Add(manage);
        ShowMachines([], null);

        void Resize(double width)
        {
            bool compact = width < 710;
            bool narrow = width < 480;
            page.Margin = compact ? new(14, 14, 14, 24) : new(28, 24, 28, 34);
            timestamp.Visibility = width < 430 ? Visibility.Collapsed : Visibility.Visible;
            art.Visibility = narrow ? Visibility.Collapsed : Visibility.Visible;
            art.Width = compact ? 191 : 332;
            art.Height = compact ? 116 : 166;
            identity.Margin = new(compact ? 16 : 23, compact ? 14 : 20, narrow ? 16 : compact ? 184 : 324, compact ? 16 : 22);
            title.FontSize = compact ? 34 : 46;
            foreach (var meter in new[] { cpu, gpu, ram }) meter.Compact(compact);
            Grid.SetColumn(throughput, narrow ? 0 : 1);
            Grid.SetRow(throughput, narrow ? 1 : 0);
            throughput.Margin = narrow ? new(0, 10, 0, 0) : new(20, 0, 0, 0);
            throughput.HorizontalAlignment = narrow ? HorizontalAlignment.Left : HorizontalAlignment.Right;
            speedLabel.HorizontalAlignment = narrow ? HorizontalAlignment.Left : HorizontalAlignment.Right;
            heading.FontSize = narrow ? 16 : 19;
        }
        Resize(750);
        SizeChanged += (_, e) => Resize(e.NewSize.Width);
        timer.Tick += OnTick;
        Loaded += OnLoad;
        Unloaded += OnUnload;
        IsVisibleChanged += OnVisibility;
    }

    internal void ShowSnapshot(MachineSnapshot snapshot)
    {
        if (disposed) return;
        var s = snapshot;
        // A failed reading says nothing about which machines are paired: keep the ones shown.
        if (s.State != "unavailable" || s.Machines.Count > 0) ShowMachines(s.Machines, s.Machine);
        string name = selected?.Name ?? "Your machines";
        lamp.Background = status.Foreground = B(s.Online ? "Mint" : "Warn");
        status.Text = s.State switch
        {
            "ok" => "Online", "paused" => "Paused", "offline" => "Offline", "old" => "Update needed",
            "missing" => "None yet", "ambiguous" => "Check pairing", _ => "Unavailable"
        };
        timestamp.Text = "Checked  " + DateTime.Now.ToString("T");
        machine.Text = (selected?.Kind ?? "Connect a Mac or PC") + (s.Version == "" ? "" : "   ·   Oracle " + s.Version);
        title.Text = name;
        heading.Text = selected == null ? "Models" : "Models on " + name;
        art.Show(selected);
        art.Opacity = s.Online ? 1 : .54;
        detail.Text = s.Online ? "" : s.Message;
        detail.Foreground = B("Warn");
        detail.Visibility = detail.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        cpu.Update(s.Cpu, "Processor");
        gpu.Update(s.Gpu, s.GpuName == "" ? "Graphics" : s.GpuName);
        const double gib = 1073741824d;
        ram.Update(s.RamTotal > 0 ? 100d * s.RamUsed / s.RamTotal : null,
            s.RamUsed.HasValue && s.RamTotal > 0 ? $"{s.RamUsed / gib:0.#} / {s.RamTotal / gib:0.#} GiB" : selected?.Os == "macos" ? "Unified memory" : "Memory in use");
        running.Text = !s.Online ? "—" : s.LoadedName != "" ? s.LoadedName :
            s.Progress is double part ? $"Loading  {part:P0}" : "No model loaded";
        var notes = new List<string>();
        if (s.Replies > 0) notes.Add(s.Replies > 1 ? $"{s.Replies} replies" : s.Phase == "reading" ? "Reading" : "Writing");
        if (s.ReplyTokens.HasValue) notes.Add($"{s.ReplyTokens:N0} tokens");
        if (s.ReplySeconds.HasValue) notes.Add($"{s.ReplySeconds:0.#} s");
        if (s.ForOthers > 0) notes.Add(s.ForOthers == 1 ? "1 paired request" : $"{s.ForOthers} paired requests");
        if (s.Progress.HasValue && s.LoadedName != "") notes.Add($"Loading {s.Progress:P0}");
        activity.Text = notes.Count > 0 ? string.Join("   ·   ", notes) :
            s.Online && s.Replies == 0 && s.ForOthers == 0 ? "No active replies" : "Activity unavailable";
        speedLabel.Text = s.LiveRate.HasValue ? "Live reply" : s.LastRate.HasValue ? "Last reply" : "Reply speed";
        speed.Text = (s.LiveRate ?? s.LastRate) is double rate ? $"{rate:0.#} tokens/s" : "—";
        speed.Foreground = B(s.LiveRate.HasValue ? "Mint" : "Ink");
        empty.Text = s.Online ? s.Message : selected == null ? "The models on your other machines will appear here." : $"Models will appear when {name} is connected.";
        empty.Visibility = s.Models.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        if (!inventory.SequenceEqual(s.Models))
        {
            inventory = s.Models;
            DrawModels();
        }
    }

    void ShowMachines(IReadOnlyList<PairedMachine> all, PairedMachine? current)
    {
        selected = current;
        if (current != null) chosen = current.Key;
        // Server mode uses an SSH helper that is installed on the Mac mini only.
        admin.Visibility = current is { Name: "Delphi", Os: "macos" } ? Visibility.Visible : Visibility.Collapsed;
        pause.Visibility = remove.Visibility = current == null ? Visibility.Collapsed : Visibility.Visible;
        pauseLabel.Text = current?.State == "paused" ? "Use again" : "Stop using for now";
        AutomationProperties.SetName(pause, pauseLabel.Text);
        pause.IsEnabled = remove.IsEnabled = !changing;
        if (paired.SequenceEqual(all) && machines.Children.Count == all.Count &&
            machines.Children.OfType<Button>().All(b => (b.Tag as string == current?.Key) == (AutomationProperties.GetItemStatus(b) == "Shown"))) return;
        paired = all;
        bool focused = machines.IsKeyboardFocusWithin;
        machines.Children.Clear();
        foreach (var m in all)
        {
            bool shown = m.Key == current?.Key;
            var line = new StackPanel { Orientation = Orientation.Horizontal };
            line.Children.Add(new Border
            {
                Width = 7, Height = 7, CornerRadius = new(4), Margin = new(0, 1, 8, 0),
                Background = B(m.State == "ok" ? "Mint" : "Warn")
            });
            line.Children.Add(new TextBlock { Text = m.Name, MaxWidth = 230, TextTrimming = TextTrimming.CharacterEllipsis });
            var chip = new Button
            {
                Content = line, Tag = m.Key, MinHeight = 36, FontSize = 14, Margin = new(4), Padding = new(13, 6, 13, 6),
                BorderBrush = B(shown ? "Mint" : "Edge"), ToolTip = m.Kind
            };
            AutomationProperties.SetName(chip, $"{m.Name}, {(m.State == "ok" ? "online" : m.State)}");
            AutomationProperties.SetItemStatus(chip, shown ? "Shown" : "");
            chip.Click += (_, _) => Choose(m.Key);
            machines.Children.Add(chip);
            if (focused && shown) chip.Focus();
        }
        machines.Visibility = all.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
    }
    void Choose(string key)
    {
        chosen = key;
        visibleModels = 6;
        Stop();
        Refresh();
    }

    void AddMachine()
    {
        if (disposed || host == null) return;
        var sheet = new AddMachineSheet(host, links);
        if (sheet.ShowDialog() == true) Choose(sheet.Added == "" ? chosen : sheet.Added);
    }
    void Share()
    {
        if (!disposed && host != null) new ShareMachineSheet(host, links).ShowDialog();
    }
    void TogglePause()
    {
        if (selected is { } m) Change(token => links.Use(m.Key, m.State == "paused", token));
    }
    void Remove()
    {
        if (selected is not { } m || host == null || !Sheet.Confirm(host, $"Remove {m.Name}?",
            $"This PC stops using {m.Name} and its models. Nothing on {m.Name} is deleted. To use it again, add it with a new code.", "Remove")) return;
        Change(token => links.Remove(m.Key, token));
    }
    async void Change(Func<CancellationToken, Task> work)
    {
        if (disposed || changing) return;
        changing = true;
        pause.IsEnabled = remove.IsEnabled = false;
        Stop();
        try { await work(CancellationToken.None); }
        catch (Notice reason)
        {
            detail.Text = reason.Message;
            detail.Visibility = Visibility.Visible;
            detail.Foreground = B("Warn");
            // Leave the reason on screen until the next reading.
            changing = false;
            pause.IsEnabled = remove.IsEnabled = true;
            if (CanPoll) timer.Start();
            return;
        }
        catch (ObjectDisposedException) { return; }
        changing = false;
        Refresh();
    }

    void DrawModels()
    {
        catalog.Children.Clear();
        int index = 0;
        foreach (var m in inventory.OrderByDescending(m => m.Loaded).ThenByDescending(m => m.Selected).Take(visibleModels))
        {
            var line = new DockPanel { Margin = new(0, 11, 0, 11) };
            var state = Text(m.Loaded ? "Loaded" : m.Progress.HasValue ? $"{m.Progress:P0}" : "Available", 13,
                m.Loaded ? "Mint" : "Soft");
            state.Margin = new(12, 0, 0, 0);
            Right(line, state);
            var info = new StackPanel();
            var name = Text(m.Name, 15, "Ink");
            name.FontWeight = FontWeights.SemiBold;
            info.Children.Add(name);
            var tags = new List<string>();
            if (m.Selected) tags.Add("Selected");
            if (m.Quant != "") tags.Add(m.Quant);
            if (m.Context > 0) tags.Add($"{m.Context:N0} context");
            if (m.Vision == true) tags.Add("Vision");
            if (m.Tools == true) tags.Add("Tools");
            if (tags.Count > 0)
            {
                var description = Text(string.Join("   ·   ", tags), 12);
                description.Margin = new(0, 4, 0, 0);
                info.Children.Add(description);
            }
            line.Children.Add(info);
            catalog.Children.Add(new Border
            {
                BorderThickness = new(0, index++ > 0 ? 1 : 0, 0, 0), BorderBrush = B("Edge"), Child = line
            });
        }
        more.Visibility = inventory.Count > visibleModels ? Visibility.Visible : Visibility.Collapsed;
    }

    internal void Resume()
    {
        if (disposed) return;
        resumed = true;
        Sync();
    }

    void OnLoad(object sender, RoutedEventArgs e)
    {
        host = Window.GetWindow(this);
        if (host != null) host.StateChanged += OnWindow;
        Sync();
    }
    void OnUnload(object sender, RoutedEventArgs e) => Detach();
    void Detach()
    {
        if (host != null) host.StateChanged -= OnWindow;
        host = null;
        Stop();
    }
    bool CanPoll => resumed && !disposed && IsLoaded && IsVisible && host is { WindowState: not WindowState.Minimized };
    void OnVisibility(object sender, DependencyPropertyChangedEventArgs e) => Sync();
    void OnWindow(object? sender, EventArgs e) => Sync();
    void OnTick(object? sender, EventArgs e) => Refresh();
    void Sync()
    {
        if (!CanPoll) Stop();
        else if (!timer.IsEnabled) Refresh();
    }
    void Stop()
    {
        timer.Stop();
        request?.Cancel();
        request = null;
    }
    async void Refresh()
    {
        if (!CanPoll || request != null) return;
        timer.Stop();
        using var run = new CancellationTokenSource();
        request = run;
        refresh.IsEnabled = false;
        try
        {
            var reading = await monitor.Read(chosen, run.Token);
            if (request == run && !run.IsCancellationRequested && CanPoll) ShowSnapshot(reading);
        }
        catch (OperationCanceledException) when (run.IsCancellationRequested) { }
        finally
        {
            if (request == run)
            {
                request = null;
                refresh.IsEnabled = true;
                if (CanPoll) timer.Start();
            }
        }
    }
    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        Detach();
        Loaded -= OnLoad;
        Unloaded -= OnUnload;
        IsVisibleChanged -= OnVisibility;
        timer.Tick -= OnTick;
        monitor.Dispose();
        links.Dispose();
    }

    sealed class Meter
    {
        readonly Grid layout = new();
        readonly StackPanel labels = new();
        readonly TextBlock number = Text("—", 24, "Ink");
        readonly TextBlock note = Text("", 12);
        readonly Dial dial;
        internal Border Box { get; }

        internal Meter(string label, Color color)
        {
            dial = new Dial(color);
            layout.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            layout.ColumnDefinitions.Add(new ColumnDefinition());
            layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            layout.Children.Add(dial);
            var caption = Text(label, 13);
            AutomationProperties.SetLabeledBy(number, caption);
            labels.Children.Add(caption);
            labels.Children.Add(number);
            labels.Children.Add(note);
            layout.Children.Add(labels);
            Box = Tile(layout, new(14));
            Box.Margin = new(5, 0, 5, 0);
        }
        internal void Compact(bool small)
        {
            Grid.SetColumn(labels, small ? 0 : 1);
            Grid.SetColumnSpan(labels, small ? 2 : 1);
            Grid.SetColumnSpan(dial, small ? 2 : 1);
            Grid.SetRow(labels, small ? 1 : 0);
            labels.Margin = small ? new(0, 4, 0, 0) : new(14, 0, 0, 0);
            foreach (TextBlock item in labels.Children) item.TextAlignment = small ? TextAlignment.Center : TextAlignment.Left;
            number.FontSize = small ? 20 : 24;
            dial.Width = dial.Height = small ? 46 : 60;
            Box.Padding = small ? new(6, 11, 6, 11) : new(14);
        }
        internal void Update(double? pct, string info)
        {
            number.Text = pct.HasValue ? $"{pct:0.#}%" : "—";
            note.Text = info;
            dial.Set(pct);
        }
    }

    sealed class Dial : FrameworkElement
    {
        readonly Pen rim, ink;
        readonly Brush accent;
        double? reading;
        internal Dial(Color color)
        {
            accent = new SolidColorBrush(color);
            accent.Freeze();
            rim = new Pen(B("Raised"), 4);
            ink = new Pen(accent, 4) { StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round };
            ink.Freeze();
        }
        internal void Set(double? value)
        {
            if (reading == value) return;
            reading = value;
            InvalidateVisual();
        }
        protected override void OnRender(DrawingContext dc)
        {
            double half = Math.Min(ActualWidth, ActualHeight) / 2;
            if (half < 8) return;
            var center = new Point(ActualWidth / 2, ActualHeight / 2);
            double r = half - 4;
            dc.DrawEllipse(null, rim, center, r, r);
            if (reading is not double amount || amount <= 0) return;
            if (amount >= 100) { dc.DrawEllipse(null, ink, center, r, r); return; }
            double angle = Math.Tau * amount / 100;
            var end = new Point(center.X + Math.Sin(angle) * r, center.Y - Math.Cos(angle) * r);
            var path = new StreamGeometry();
            using (var arc = path.Open())
            {
                arc.BeginFigure(new Point(center.X, center.Y - r), false, false);
                arc.ArcTo(end, new Size(r, r), 0, amount > 50, SweepDirection.Clockwise, true, true);
            }
            path.Freeze();
            dc.DrawGeometry(null, ink, path);
            dc.DrawEllipse(accent, null, end, 3, 3);
        }
    }

    // The device is all vector artwork. No bitmap fetch, animation or sample data.
    sealed class DeviceArt : FrameworkElement
    {
        static readonly DrawingGroup Mini = Create("mini"), Laptop = Create("laptop"), Tower = Create("tower");
        DrawingGroup artwork = Mini;
        internal void Show(PairedMachine? machine)
        {
            var next = machine == null || machine.Os == "macos"
                ? machine?.Name.Contains("book", StringComparison.OrdinalIgnoreCase) == true ? Laptop : Mini : Tower;
            if (next == artwork) return;
            artwork = next;
            InvalidateVisual();
        }
        static DrawingGroup Create(string kind)
        {
            static Color Tone(string hex) => (Color)ColorConverter.ConvertFromString(hex);
            static SolidColorBrush Paint(string hex) => new(Tone(hex));
            static LinearGradientBrush Alloy(double angle, params (string Hex, double At)[] colors)
            {
                var stops = new GradientStopCollection();
                foreach (var (hex, at) in colors) stops.Add(new GradientStop(Tone(hex), at));
                return new LinearGradientBrush(stops, angle);
            }
            var group = new DrawingGroup();
            using (var dc = group.Open())
            {
                var floor = new Point(174, 117);
                dc.DrawEllipse(new RadialGradientBrush(Tone("#4266FFC7"), Tone("#0056D8EA")), null, floor, 171, 54);
                for (int i = 0; i < 5; i++)
                {
                    double r = 119 + i * 10;
                    dc.DrawEllipse(null, new Pen(Paint("#364CC6AD"), .7), floor, r, 18 + i * 5);
                }
                dc.DrawEllipse(Paint("#A4040C0D"), null, floor, 94, 16);
                if (kind == "laptop")
                {
                    var lid = Alloy(90, ("#DCE8EC", 0), ("#9FB4BD", 1));
                    dc.DrawRoundedRectangle(lid, new Pen(Paint("#CCEDF9FB"), .8), new Rect(103, 22, 142, 91), 8, 8);
                    dc.DrawRoundedRectangle(Paint("#0B161B"), null, new Rect(108, 27, 132, 82), 4, 4);
                    dc.DrawRoundedRectangle(Alloy(60, ("#1C4B47", 0), ("#0C2230", 1)), null, new Rect(112, 31, 124, 74), 2, 2);
                    foreach (var (y, w) in new[] { (45, 58), (55, 84), (65, 71) })
                        dc.DrawRoundedRectangle(Paint("#7763FFBD"), null, new Rect(122, y, w, 3), 1.5, 1.5);
                    dc.DrawGeometry(Alloy(90, ("#E4EEF1", 0), ("#8DA3AD", 1)), new Pen(Paint("#CCEDF9FB"), .6),
                        Geometry.Parse("M82 113 H266 L276 121 Q276 125 270 125 H78 Q72 125 72 121 Z"));
                    dc.DrawRoundedRectangle(Paint("#6E858F"), null, new Rect(157, 113, 34, 3), 1.5, 1.5);
                }
                else if (kind == "tower")
                {
                    dc.DrawRoundedRectangle(Alloy(0, ("#27343B", 0), ("#3C4C55", .2), ("#1A252B", 1)),
                        new Pen(Paint("#88CFE4EA"), .8), new Rect(132, 14, 84, 110), 7, 7);
                    dc.DrawRoundedRectangle(Paint("#0B1418"), null, new Rect(141, 24, 66, 78), 4, 4);
                    foreach (int y in new[] { 45, 80 })
                    {
                        dc.DrawEllipse(null, new Pen(Paint("#9963FFBD"), 1.6), new Point(174, y), 15, 15);
                        dc.DrawEllipse(Paint("#5563FFBD"), null, new Point(174, y), 4, 4);
                    }
                    dc.DrawEllipse(Paint("#F1FFFC"), null, new Point(174, 113), 2.2, 2.2);
                }
                else
                {
                    dc.DrawRoundedRectangle(Paint("#090E13"), null, new Rect(91, 110, 166, 19), 10, 10);
                    var side = Alloy(0, ("#607A80", 0), ("#D3E5E7", .035), ("#9AB1BB", .09),
                        ("#8498A7", .63), ("#7F94A1", .91), ("#B2C5C8", .97), ("#486068", 1));
                    dc.DrawGeometry(side, null, Geometry.Parse("M70 73 V110 Q70 123 89 123 H259 Q278 123 278 110 V73 Z"));
                    var top = Alloy(102, ("#F1FCFD", 0), ("#D5E0E5", .18), ("#C4D2D9", .6), ("#A8BEC7", 1));
                    dc.DrawGeometry(top, new Pen(Paint("#CCEDF9FB"), .8), Geometry.Parse(
                        "M71 69 L104 31 Q109 25 121 25 H227 Q239 25 244 31 L277 69 Q283 81 260 81 H88 Q65 81 71 69 Z"));
                    dc.DrawEllipse(null, new Pen(Paint("#596F79"), 3.3), new Point(174, 50), 14, 5.8);
                    dc.DrawLine(new Pen(Paint("#82CFFFEA"), .9), new Point(89, 122), new Point(259, 122));
                    foreach (int x in new[] { 101, 122 })
                        dc.DrawRoundedRectangle(Paint("#12232F"), new Pen(Paint("#DDDFDF"), .6), new Rect(x, 101, 11, 4), 2, 2);
                    dc.DrawEllipse(Paint("#0D1D25"), new Pen(Paint("#CAE0E6"), .7), new Point(242, 103), 3.2, 3.2);
                    dc.DrawEllipse(new RadialGradientBrush(Tone("#CCB3FFEA"), Tone("#003EFFBC")), null, new Point(228, 103), 8, 8);
                    dc.DrawEllipse(Paint("#F1FFFC"), null, new Point(228, 103), 1.65, 1.65);
                }
            }
            group.Freeze();
            return group;
        }
        protected override void OnRender(DrawingContext dc)
        {
            double scale = Math.Min(ActualWidth / 348, ActualHeight / 166);
            if (scale <= 0) return;
            dc.PushTransform(new MatrixTransform(scale, 0, 0, scale, (ActualWidth - 348 * scale) * .5, (ActualHeight - 166 * scale) * .5));
            dc.DrawDrawing(artwork);
            dc.Pop();
        }
    }
}
