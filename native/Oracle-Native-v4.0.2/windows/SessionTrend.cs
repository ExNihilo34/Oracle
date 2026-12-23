using System.Globalization;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Media;

namespace OracleWindows;

internal readonly record struct SessionReading(TimeSpan Time, double? CpuPercent, long? ChatBytes,
    ulong TotalRam, ulong AvailableRam)
{
    public double? RamUsed => TotalRam > 0 && AvailableRam <= TotalRam ? 1.0 - AvailableRam / (double)TotalRam : null;

    // Share of the logical processor capacity available to this process.
    public static double? CpuShare(TimeSpan work, TimeSpan elapsed, int processors)
    {
        if (elapsed <= TimeSpan.Zero || work < TimeSpan.Zero || processors <= 0) return null;
        return Math.Clamp(100 * work.TotalSeconds / (elapsed.TotalSeconds * processors), 0, 100);
    }
}

// Real sample times on a fixed one-minute scale. A missing reading breaks
// the line. There is no animation loop, interpolated history or saved log.
internal sealed class SessionTrend : FrameworkElement
{
    internal const int Seconds = 60;
    const int Capacity = 31;
    readonly Queue<(double Time, double Value)> points = new(Capacity);
    readonly Pen stroke;
    readonly Pen grid;
    readonly Brush fill, accent, labels;
    readonly string unit;
    readonly Typeface face = new("Segoe UI");
    double now;
    internal int Count => points.Count;
    internal double? Peak => points.Count == 0 ? null : points.Max(p => p.Value);
    internal SessionTrend(Color color, Brush edge, Brush soft, string unit)
    {
        this.unit = unit;
        accent = new SolidColorBrush(color);
        accent.Freeze();
        labels = soft;
        stroke = new Pen(accent, 1.8) { LineJoin = PenLineJoin.Round, StartLineCap = PenLineCap.Round, EndLineCap = PenLineCap.Round };
        stroke.Freeze();
        grid = new Pen(edge, 1);
        if (grid.CanFreeze) grid.Freeze();
        fill = new LinearGradientBrush(Color.FromArgb(58, color.R, color.G, color.B),
            Color.FromArgb(3, color.R, color.G, color.B), 90);
        fill.Freeze();
        Height = 72;
        ClipToBounds = true;
        SnapsToDevicePixels = true;
        ToolTip = unit == "%" ? "Oracle app CPU over the last 60 seconds. The scale starts at zero."
            : "Oracle app working set over the last 60 seconds. The scale adjusts to the readings.";
    }
    protected override AutomationPeer OnCreateAutomationPeer() => new FrameworkElementAutomationPeer(this);
    internal void Add(TimeSpan time, double? reading)
    {
        double t = time.TotalSeconds;
        if (t < now || t - now > 6) points.Clear();
        now = t;
        if (reading is not double value || value < 0 || !double.IsFinite(value)) points.Clear();
        else
        {
            while (points.Count >= Capacity || (points.TryPeek(out var first) && t - first.Time > Seconds))
                points.Dequeue();
            points.Enqueue((t, value));
        }
        string name = unit == "%" ? "Oracle app CPU" : "Oracle app memory";
        AutomationProperties.SetName(this, Peak is double peak
            ? $"{name} over the last minute. Peak {peak:0.#} {unit}."
            : $"{name} trend unavailable.");
        InvalidateVisual();
    }
    static double Step(double range)
    {
        var power = Math.Pow(10, Math.Floor(Math.Log10(Math.Max(1, range))));
        double ratio = range / power;
        return power * (ratio <= 1 ? 1 : ratio <= 2 ? 2 : ratio <= 5 ? 5 : 10);
    }
    protected override void OnRender(DrawingContext dc)
    {
        if (ActualWidth < 100 || ActualHeight < 32) return;
        bool cpu = unit == "%";
        double peak = Peak ?? 0;
        var step = cpu ? Step(peak) : Step(Math.Max(8, peak - (Count > 0 ? points.Min(p => p.Value) : 0)) / 2);
        double low = cpu || Count == 0 ? 0 : Math.Max(0, Math.Floor(points.Min(p => p.Value) / step) * step - step);
        double high = cpu ? Math.Min(100, step) : (Math.Ceiling(peak / step) + 1) * step;
        double top = 8, bottom = ActualHeight - 9, right = ActualWidth - 5;
        var dpi = VisualTreeHelper.GetDpi(this).PixelsPerDip;
        FormattedText Label(double value) => new(value.ToString("0", CultureInfo.CurrentCulture) + (cpu ? "%" : ""),
            CultureInfo.CurrentCulture, FlowDirection.LeftToRight, face, 11, labels, dpi);
        var upper = Label(high);
        var lower = Label(low);
        if (Count == 0)
        {
            var empty = new FormattedText("Waiting for data", CultureInfo.CurrentCulture, FlowDirection.LeftToRight,
                face, 12, labels, dpi);
            dc.DrawText(empty, new Point((ActualWidth - empty.Width) / 2, (ActualHeight - empty.Height) / 2));
            return;
        }
        double left = Math.Max(26, Math.Max(upper.Width, lower.Width) + 9);
        if (left >= right) return;
        for (int row = 0; row < 3; row++)
        {
            double y = top + row * (bottom - top) / 2;
            dc.DrawLine(grid, new Point(left, y), new Point(right, y));
        }
        dc.DrawText(upper, new Point(0, top - upper.Height / 2));
        dc.DrawText(lower, new Point(0, bottom - lower.Height / 2));
        var curve = new StreamGeometry();
        Point first = default, last = default;
        using (var path = curve.Open())
        {
            bool initial = true;
            foreach (var (time, value) in points)
            {
                last = new Point(right - (now - time) / Seconds * (right - left),
                    bottom - Math.Clamp((value - low) / (high - low), 0, 1) * (bottom - top));
                if (initial)
                {
                    first = last;
                    path.BeginFigure(first, true, false);
                    initial = false;
                }
                else path.LineTo(last, true, false);
            }
            path.LineTo(new Point(last.X, bottom), false, false);
            path.LineTo(new Point(first.X, bottom), false, false);
        }
        curve.Freeze();
        dc.DrawGeometry(fill, stroke, curve);
        dc.DrawEllipse(accent, null, last, 3.2, 3.2);
    }
}
