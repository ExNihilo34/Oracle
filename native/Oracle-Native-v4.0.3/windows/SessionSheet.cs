using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

internal record SessionInfo(string Model, string Endpoint, string State, string Activity, long? EngineBytes, string Mode);

internal sealed class SessionSheet : Sheet
{
    [StructLayout(LayoutKind.Sequential)]
    struct MemoryStatus
    {
        public uint Length, Load;
        public ulong Total, Available, Page, FreePage, Virtual, FreeVirtual, Extended;
    }
    [DllImport("kernel32.dll")]
    static extern bool GlobalMemoryStatusEx(ref MemoryStatus status);

    const double MiB = 1048576d, GiB = 1073741824d;
    readonly Func<SessionInfo> snapshot;
    readonly DispatcherTimer timer = new(DispatcherPriority.Background) { Interval = TimeSpan.FromSeconds(2) };
    readonly TextBlock model, state, endpoint, mode, live, memory, percent, engineBytes;
    readonly Border track;
    readonly ColumnDefinition used = new(), free = new();
    readonly DockPanel engine;
    readonly System.Windows.Shapes.Ellipse light;
    readonly long started = Stopwatch.GetTimestamp();
    TimeSpan? priorWork;
    TimeSpan priorTime;
    bool closed;
    internal SessionTrend CpuChart { get; }
    internal SessionTrend MemoryChart { get; }
    internal TextBlock CpuReading { get; }
    internal TextBlock MemoryReading { get; }
    internal bool Sampling => timer.IsEnabled;

    TextBlock Label(string text, int size = 13, string color = "Soft")
    {
        var value = Note(text, size, color);
        value.Margin = new Thickness(0);
        return value;
    }

    Border Tile(UIElement content, Thickness padding)
    {
        return new Border
        {
            Background = ColorOf("Panel"), BorderBrush = ColorOf("Edge"),
            BorderThickness = new Thickness(1), CornerRadius = new CornerRadius(14),
            Padding = padding, Child = content
        };
    }

    internal SessionSheet(Window owner, Func<SessionInfo> snapshot) : base(owner, "Session monitor", "Workspace monitor ↗", 630)
    {
        this.snapshot = snapshot;
        Dismiss.Content = "Close";
        Width = Math.Min(606, SystemParameters.WorkArea.Width - 30);
        var headline = new DockPanel();
        model = Label("", 18, "Ink");
        model.FontFamily = (FontFamily)FindResource("DisplayFace");
        model.TextWrapping = TextWrapping.NoWrap;
        model.TextTrimming = TextTrimming.CharacterEllipsis;
        state = Label("", 13, "Mint");
        state.FontWeight = FontWeights.SemiBold;
        state.VerticalAlignment = VerticalAlignment.Center;
        state.Margin = new Thickness(12, 0, 0, 0);
        DockPanel.SetDock(state, Dock.Right);
        headline.Children.Add(state);
        headline.Children.Add(model);
        endpoint = Label("");
        endpoint.Margin = new Thickness(0, 4, 0, 0);
        mode = Label("");
        var route = new StackPanel();
        route.Children.Add(headline); route.Children.Add(endpoint); route.Children.Add(mode);
        var routeBox = Tile(route, new Thickness(16, 12, 16, 13));
        routeBox.Background = ColorOf("InputSurface");
        routeBox.BorderBrush = ColorOf("InputEdge");
        Body.Children.Add(routeBox);

        var section = new DockPanel { Margin = new Thickness(0, 16, 0, 9) };
        var sampling = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };
        light = new System.Windows.Shapes.Ellipse { Width = 7, Height = 7, Margin = new Thickness(0, 1, 7, 0) };
        live = Label("", 12, "Mint");
        sampling.Children.Add(light);
        sampling.Children.Add(live);
        DockPanel.SetDock(sampling, Dock.Right);
        section.Children.Add(sampling);
        var scope = Label("Oracle app   ·   Last minute", 15, "Ink");
        scope.FontWeight = FontWeights.SemiBold;
        section.Children.Add(scope);
        Body.Children.Add(section);

        var charts = new Grid();
        charts.ColumnDefinitions.Add(new ColumnDefinition());
        charts.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(12) });
        charts.ColumnDefinitions.Add(new ColumnDefinition());
        (TextBlock Value, SessionTrend Trend) Metric(int column, string label, string unit, Color color)
        {
            var panel = new StackPanel();
            var title = Label(label, 13);
            title.FontWeight = FontWeights.SemiBold;
            panel.Children.Add(title);
            var value = Label("—", 24, "Ink");
            value.FontFamily = (FontFamily)FindResource("DisplayFace");
            value.Margin = new Thickness(0, 2, 0, 4);
            AutomationProperties.SetLabeledBy(value, title);
            panel.Children.Add(value);
            var trend = new SessionTrend(color, ColorOf("Edge"), ColorOf("Soft"), unit);
            panel.Children.Add(trend);
            var tile = Tile(panel, new Thickness(14, 11, 14, 10));
            Grid.SetColumn(tile, column);
            charts.Children.Add(tile);
            return (value, trend);
        }
        var cpu = Metric(0, "CPU usage", "%", Color.FromRgb(99, 255, 189));
        CpuReading = cpu.Value; CpuChart = cpu.Trend;
        var app = Metric(2, "Memory in use", "MiB", Color.FromRgb(118, 201, 255));
        MemoryReading = app.Value; MemoryChart = app.Trend;
        Body.Children.Add(charts);

        var totals = new DockPanel { Margin = new Thickness(0, 15, 0, 7) };
        memory = Label("", 14, "Ink"); memory.FontWeight = FontWeights.SemiBold;
        percent = Label("", 14, "Mint"); percent.FontWeight = FontWeights.SemiBold;
        DockPanel.SetDock(percent, Dock.Right);
        totals.Children.Add(percent); totals.Children.Add(memory);
        Body.Children.Add(totals);
        var meter = new Grid();
        meter.ColumnDefinitions.Add(used); meter.ColumnDefinitions.Add(free);
        meter.Children.Add(new Border { Background = ColorOf("Lumen"), CornerRadius = new CornerRadius(4) });
        track = new Border { Background = ColorOf("Raised"), Height = 7, CornerRadius = new CornerRadius(4), Child = meter };
        Body.Children.Add(track);
        engine = new DockPanel { Margin = new Thickness(0, 11, 0, 0) };
        engineBytes = Label("", 14, "Ink"); engineBytes.FontWeight = FontWeights.SemiBold;
        DockPanel.SetDock(engineBytes, Dock.Right);
        engine.Children.Add(engineBytes); engine.Children.Add(Label("Local model engine memory", 14));
        Body.Children.Add(engine);
        Status.Text = "Charts exclude the engine. RAM excludes dedicated GPU memory.";
        // Keep the chart and RAM figures together on short displays. The
        // sheet's scroll viewer still handles longer model and endpoint text.
        ((FrameworkElement)Content).SizeChanged += (_, args) =>
        {
            bool compact = args.NewSize.Height < 565;
            Body.Margin = new Thickness(24, 0, 24, compact ? 7 : 16);
            routeBox.Padding = compact ? new Thickness(13, 6, 13, 6) : new Thickness(16, 12, 16, 13);
            section.Margin = compact ? new Thickness(0, 8, 0, 5) : new Thickness(0, 16, 0, 9);
            CpuChart.Height = MemoryChart.Height = compact ? 60 : 72;
            totals.Margin = compact ? new Thickness(0, 7, 0, 4) : new Thickness(0, 15, 0, 7);
            engine.Margin = new Thickness(0, compact ? 5 : 11, 0, 0);
        };
        SetIndicator(false);
        timer.Tick += OnTick;
        Loaded += (_, _) => SyncTimer();
        IsVisibleChanged += (_, _) => SyncTimer();
        StateChanged += (_, _) => SyncTimer();
        Closed += (_, _) =>
        {
            closed = true;
            timer.Stop();
            timer.Tick -= OnTick;
        };
    }

    void SetIndicator(bool active)
    {
        light.Fill = live.Foreground = ColorOf(active ? "Mint" : "Soft");
        live.Text = active ? "Live  ·  2 s" : "Paused";
        AutomationProperties.SetName(live, active ? "Live. Updated every two seconds." : "Monitoring paused.");
    }

    void SyncTimer()
    {
        if (closed) return;
        bool show = IsLoaded && IsVisible && WindowState != WindowState.Minimized;
        if (show == timer.IsEnabled) return;
        priorWork = null;
        SetIndicator(show);
        if (show) { Capture(); timer.Start(); }
        else timer.Stop();
    }

    void OnTick(object? sender, EventArgs args)
    {
        if (!closed && IsVisible && WindowState != WindowState.Minimized) Capture();
    }

    void Capture()
    {
        var time = Stopwatch.GetElapsedTime(started);
        var ram = new MemoryStatus { Length = (uint)Marshal.SizeOf<MemoryStatus>() };
        if (!GlobalMemoryStatusEx(ref ram)) ram = default;
        long? workingSet = null;
        double? cpu = null;
        try
        {
            using var app = Process.GetCurrentProcess();
            workingSet = app.WorkingSet64;
            var work = app.TotalProcessorTime;
            if (priorWork is TimeSpan previous && (time - priorTime).TotalSeconds <= 6)
                cpu = SessionReading.CpuShare(work - previous, time - priorTime, Environment.ProcessorCount);
            priorTime = time; priorWork = work;
        }
        catch (Exception error) when (error is InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            priorWork = null;
        }
        Present(snapshot(), new SessionReading(time, cpu, workingSet, ram.Total, ram.Available));
    }

    internal void Present(SessionInfo info, SessionReading reading)
    {
        model.Text = info.Model; model.ToolTip = info.Model;
        state.Text = info.State; state.ToolTip = info.Activity;
        endpoint.Text = info.Endpoint;
        mode.Text = info.Mode;
        double? cpu = reading.CpuPercent is double number && double.IsFinite(number) && number is >= 0 and <= 100 ? number : null;
        double? mib = reading.ChatBytes is long bytes && bytes >= 0 ? bytes / MiB : null;
        if (cpu == null && mib == null && reading.RamUsed == null)
        {
            live.Text = "Readings unavailable";
            light.Fill = live.Foreground = ColorOf("Warn");
            AutomationProperties.SetName(live, live.Text);
        }
        else SetIndicator(true);
        CpuChart.Add(reading.Time, cpu);
        MemoryChart.Add(reading.Time, mib);
        CpuReading.Text = cpu is double usage ? $"{usage:0.0}%" : "—";
        MemoryReading.Text = mib is double workingSet ? $"{workingSet:N0} MiB" : "—";
        if (reading.RamUsed is double fraction)
        {
            track.Visibility = percent.Visibility = Visibility.Visible;
            memory.Text = $"System RAM   ·   {(reading.TotalRam - reading.AvailableRam) / GiB:0.0} of {reading.TotalRam / GiB:0.0} GiB";
            percent.Text = $"{fraction:P0}";
            used.Width = new GridLength(fraction, GridUnitType.Star);
            free.Width = new GridLength(1 - fraction, GridUnitType.Star);
        }
        else
        {
            memory.Text = "System RAM unavailable";
            track.Visibility = percent.Visibility = Visibility.Collapsed;
        }
        engine.Visibility = info.EngineBytes is >= 0 ? Visibility.Visible : Visibility.Collapsed;
        engineBytes.Text = info.EngineBytes is long value ? $"{value / MiB:N0} MiB" : "";
    }
}
