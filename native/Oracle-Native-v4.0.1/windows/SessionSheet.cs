using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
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
    internal SessionSheet(Window owner, Func<SessionInfo> snapshot) : base(owner, "Session monitor", "Workspace monitor ↗", 530)
    {
        Dismiss.Content = "Close";
        var model = Note("", 18, "Ink");
        var route = Note("", 13);
        model.Margin = new Thickness(0, 0, 0, 3); route.Margin = new Thickness(0);
        var state = Note("", 13, "Mint"); state.FontWeight = FontWeights.SemiBold;
        state.Margin = new Thickness(10, 2, 0, 0); state.MaxWidth = 154;
        var headline = new DockPanel();
        DockPanel.SetDock(state, Dock.Right); headline.Children.Add(state); headline.Children.Add(model);
        var pane = new StackPanel();
        pane.Children.Add(headline); pane.Children.Add(route);
        Body.Children.Add(new Border
        {
            Background = ColorOf("Panel"),
            BorderBrush = ColorOf("Edge"),
            BorderThickness = new Thickness(1),
            Padding = new Thickness(16, 13, 16, 14),
            Margin = new Thickness(0, 3, 0, 13),
            CornerRadius = new CornerRadius(14),
            Child = pane
        });
        var memory = Note("", 15, "Ink"); memory.FontWeight = FontWeights.SemiBold;
        var percent = Note("", 15, "Mint"); percent.FontWeight = FontWeights.SemiBold;
        var readings = new DockPanel();
        DockPanel.SetDock(percent, Dock.Right); readings.Children.Add(percent); readings.Children.Add(memory);
        var meter = new Grid { Height = 7 };
        meter.ColumnDefinitions.Add(new ColumnDefinition()); meter.ColumnDefinitions.Add(new ColumnDefinition());
        meter.Children.Add(new Border { Background = ColorOf("Mint"), CornerRadius = new CornerRadius(3) });
        Body.Children.Add(readings);
        var track = new Border
        {
            Background = ColorOf("Raised"),
            Height = 7,
            Margin = new Thickness(0, 6, 0, 11),
            CornerRadius = new CornerRadius(4),
            Child = meter
        };
        Body.Children.Add(track);
        (DockPanel Row, TextBlock Reading) Metric(string label)
        {
            var row = new DockPanel();
            var value = Note("", 14, "Ink");
            var name = Note(label);
            value.FontWeight = FontWeights.SemiBold;
            AutomationProperties.SetLabeledBy(value, name);
            DockPanel.SetDock(value, Dock.Right);
            row.Children.Add(value); row.Children.Add(name);
            Body.Children.Add(row);
            return (row, value);
        }
        var chat = Metric("Native chat");
        var engine = Metric("Local engine");
        Body.Children.Add(Note("System memory excludes dedicated GPU memory.", 13));
        void Update()
        {
            var info = snapshot();
            model.Text = info.Model;
            state.Text = info.State;
            route.Text = info.Endpoint + "\n" + info.Mode;
            Status.Text = info.Activity;
            var ram = new MemoryStatus { Length = (uint)Marshal.SizeOf<MemoryStatus>() };
            bool valid = GlobalMemoryStatusEx(ref ram) && ram.Total > 0 && ram.Total >= ram.Available;
            track.Visibility = valid ? Visibility.Visible : Visibility.Collapsed;
            percent.Visibility = track.Visibility;
            if (valid)
            {
                double used = 1.0 - ram.Available / (double)ram.Total;
                memory.Text = $"PC memory   ·   {(ram.Total - ram.Available) / 1073741824d:0.0} of {ram.Total / 1073741824d:0.0} GiB";
                percent.Text = $"{used:P0}";
                meter.ColumnDefinitions[0].Width = new GridLength(used, GridUnitType.Star);
                meter.ColumnDefinitions[1].Width = new GridLength(1 - used, GridUnitType.Star);
            }
            else memory.Text = "PC memory unavailable";
            using var app = Process.GetCurrentProcess();
            chat.Reading.Text = $"{app.WorkingSet64 / 1048576d:N0} MiB";
            engine.Row.Visibility = info.EngineBytes.HasValue ? Visibility.Visible : Visibility.Collapsed;
            engine.Reading.Text = info.EngineBytes is long bytes ? $"{bytes / 1048576d:N0} MiB" : "";
        }
        var timer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(2) };
        timer.Tick += (_, _) => { if (IsVisible && WindowState != WindowState.Minimized) Update(); };
        Loaded += (_, _) => timer.Start();
        Closed += (_, _) => timer.Stop();
        Update();
    }
}
