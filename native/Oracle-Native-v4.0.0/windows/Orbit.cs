using System.Windows;
using System.Windows.Media;

namespace OracleWindows;

// Vector dial drawn at device scale. No frame timer or external image requests.
public sealed class Orbit : FrameworkElement
{
    protected override void OnRender(DrawingContext dc)
    {
        var c = new Point(ActualWidth * .5, ActualHeight * .5);
        double s = Math.Min(ActualHeight / 142, ActualWidth / 200);
        dc.PushTransform(new ScaleTransform(s, s, c.X, c.Y));
        var mint = Color.FromRgb(82, 238, 153);
        var glow = new RadialGradientBrush(Color.FromArgb(52, 31, 215, 125), Color.FromArgb(0, 31, 215, 125));
        dc.DrawEllipse(glow, null, c, 100, 70);
        Point At(double r, double a) => new(c.X + r * Math.Cos(a), c.Y + r * Math.Sin(a));
        var fine = new Pen(new SolidColorBrush(Color.FromArgb(63, 100, 209, 159)), 1);
        var medium = new Pen(new SolidColorBrush(Color.FromArgb(130, 91, 203, 151)), 1.2);
        dc.DrawEllipse(null, fine, c, 44, 44);
        dc.DrawEllipse(null, fine, c, 55, 55);
        for (int n = 0; n < 96; n++)
        {
            double a = n * Math.PI / 48;
            dc.DrawLine(n % 8 == 0 ? medium : fine, At(59, a), At(n % 8 == 0 ? 65 : 61, a));
        }
        foreach (int sign in new[] { -1, 1 }) dc.DrawLine(fine, new Point(c.X + sign * 73, c.Y), new Point(c.X + sign * 98, c.Y));
        var ring = new StreamGeometry();
        using (var path = ring.Open())
        {
            path.BeginFigure(At(31, -.77), false, false);
            path.ArcTo(At(31, -1.3), new Size(31, 31), 0, true, SweepDirection.Clockwise, true, false);
        }
        var pen = new Pen(new LinearGradientBrush(mint, Color.FromRgb(18, 132, 91), 55), 3.8)
        {
            StartLineCap = PenLineCap.Round,
            EndLineCap = PenLineCap.Round
        };
        dc.DrawGeometry(null, pen, ring);
        dc.DrawEllipse(new SolidColorBrush(mint), null, At(31, -1.3), 3.3, 3.3);
        dc.DrawEllipse(new SolidColorBrush(mint), null, At(44, 2.57), 2.2, 2.2);
        dc.Pop();
    }
}
