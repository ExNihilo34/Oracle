using System.Windows;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

// An indeterminate activity cue. No work when the owner is inactive, hidden,
// or the system has motion disabled. Status text always describes the operation.
public sealed class ActivityWave : FrameworkElement
{
    readonly DispatcherTimer timer = new(DispatcherPriority.Background) { Interval = TimeSpan.FromMilliseconds(66) };
    readonly Brush bars;
    Window? host;
    int phase;
    public ActivityWave()
    {
        bars = new LinearGradientBrush(Color.FromRgb(98, 255, 185), Color.FromRgb(101, 221, 249), 90);
        bars.Freeze();
        timer.Tick += (_, _) =>
        {
            if (!SystemParameters.ClientAreaAnimation || SystemParameters.HighContrast) { timer.Stop(); return; }
            phase = (phase + 1) % 48;
            InvalidateVisual();
        };
        IsVisibleChanged += (_, _) => Update();
        Loaded += (_, _) =>
        {
            host = Window.GetWindow(this);
            if (host == null) return;
            host.Activated += Changed;
            host.Deactivated += Changed;
            host.StateChanged += Changed;
            Update();
        };
        Unloaded += (_, _) =>
        {
            timer.Stop();
            if (host == null) return;
            host.Activated -= Changed;
            host.Deactivated -= Changed;
            host.StateChanged -= Changed;
            host = null;
        };
    }
    void Changed(object? sender, EventArgs e) => Update();
    void Update() => timer.IsEnabled = IsVisible && SystemParameters.ClientAreaAnimation &&
        !SystemParameters.HighContrast && host is { IsActive: true, WindowState: not WindowState.Minimized };
    protected override void OnRender(DrawingContext dc)
    {
        var brush = SystemParameters.HighContrast ? SystemColors.WindowTextBrush : bars;
        int count = ActualWidth < 30 ? 5 : 8;
        for (int i = 0; i < count; i++)
        {
            double h = 4 + Math.Abs(Math.Cos((i - (count - 1) * .5) * 2.96 / count) * Math.Cos(phase * Math.PI / 24 - i * .71)) * (ActualHeight - 6);
            dc.DrawRoundedRectangle(brush, null, new Rect((i + .5) * ActualWidth / count - 1.2,
                (ActualHeight - h) * .5, 2.4, h), 1.2, 1.2);
        }
    }
}
