using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows;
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
        var model = Note("", 19, "Mint");
        var route = Note("");
        var pane = new StackPanel();
        pane.Children.Add(model); pane.Children.Add(route);
        Body.Children.Add(new Border
        {
            Background = ColorOf("Panel"),
            BorderBrush = ColorOf("Edge"),
            BorderThickness = new Thickness(1),
            Padding = new Thickness(15, 8, 15, 8),
            Margin = new Thickness(0, 10, 0, 12),
            CornerRadius = new CornerRadius(12),
            Child = pane
        });
        var memory = Note("", 16, "Ink");
        var meter = new Grid { Height = 6 };
        meter.ColumnDefinitions.Add(new ColumnDefinition()); meter.ColumnDefinitions.Add(new ColumnDefinition());
        meter.Children.Add(new Border { Background = ColorOf("Mint"), CornerRadius = new CornerRadius(3) });
        var stats = Note("");
        Body.Children.Add(memory);
        Body.Children.Add(new Border
        {
            Background = ColorOf("Raised"),
            Height = 6,
            Margin = new Thickness(0, 7, 0, 10),
            CornerRadius = new CornerRadius(3),
            Child = meter
        });
        Body.Children.Add(stats);
        Body.Children.Add(Note("Memory figures show system RAM. GPU memory is separate.", 13));
        void Update()
        {
            var info = snapshot();
            model.Text = info.Model;
            route.Text = info.Endpoint + "\n" + info.Mode;
            Status.Text = info.Activity;
            var ram = new MemoryStatus { Length = (uint)Marshal.SizeOf<MemoryStatus>() };
            bool valid = GlobalMemoryStatusEx(ref ram) && ram.Total > 0 && ram.Total >= ram.Available;
            meter.Visibility = valid ? Visibility.Visible : Visibility.Collapsed;
            if (valid)
            {
                double used = 1.0 - ram.Available / (double)ram.Total;
                memory.Text = $"PC memory   ·   {(ram.Total - ram.Available) / 1073741824d:0.0} of {ram.Total / 1073741824d:0.0} GiB";
                meter.ColumnDefinitions[0].Width = new GridLength(used, GridUnitType.Star);
                meter.ColumnDefinitions[1].Width = new GridLength(1 - used, GridUnitType.Star);
            }
            else memory.Text = "PC memory unavailable";
            using var app = Process.GetCurrentProcess();
            stats.Text = $"Native chat   ·   {info.State}   ·   {app.WorkingSet64 / 1048576d:N0} MiB" +
                (info.EngineBytes is long bytes ? $"\nLocal engine   ·   {bytes / 1048576d:N0} MiB" : "");
        }
        var timer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(2) };
        timer.Tick += (_, _) => Update();
        Loaded += (_, _) => timer.Start();
        Closed += (_, _) => timer.Stop();
        Update();
    }
}
