using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace OracleWindows;

// BrandAssets renders the mark at build-design time. One frozen resource
// serves the welcome view and sidebar without any per-frame work.
public sealed class Orbit : FrameworkElement
{
    static readonly Lazy<BitmapSource> Art = new(() =>
    {
        var image = new BitmapImage(new Uri($"pack://application:,,,/{typeof(Orbit).Assembly.GetName().Name};component/assets/Oracle.png"));
        image.Freeze();
        return image;
    });
    public Orbit() => RenderOptions.SetBitmapScalingMode(this, BitmapScalingMode.HighQuality);

    protected override void OnRender(DrawingContext dc)
    {
        var size = Math.Min(ActualWidth, ActualHeight);
        if (size <= 0) return;
        var box = new Rect((ActualWidth - size) / 2, (ActualHeight - size) / 2, size, size);
        if (SystemParameters.HighContrast)
        {
            dc.DrawEllipse(null, new Pen(SystemColors.WindowTextBrush, Math.Max(2, size * .04)),
                new Point(ActualWidth / 2, ActualHeight / 2), size * .32, size * .32);
            return;
        }
        dc.DrawImage(Art.Value, box);
    }
}

// Sparse points are generated deterministically, so resizing does not shimmer.
public sealed class Atmosphere : FrameworkElement
{
    protected override void OnRender(DrawingContext dc)
    {
        if (SystemParameters.HighContrast || ActualWidth < 1 || ActualHeight < 1) return;
        var center = new Point(ActualWidth / 2, ActualHeight / 2);
        var glow = new RadialGradientBrush();
        glow.GradientStops.Add(new(Color.FromArgb(98, 8, 102, 79), 0));
        glow.GradientStops.Add(new(Color.FromArgb(45, 8, 93, 77), .37));
        glow.GradientStops.Add(new(Color.FromArgb(0, 7, 63, 62), 1));
        dc.DrawEllipse(glow, null, center, ActualWidth * .5, ActualHeight * .5);
        var dot = new SolidColorBrush(Color.FromRgb(112, 243, 210));
        var line = new Pen(dot, .75);
        var random = new Random(434);
        for (int i = 0; i < 340; i++)
        {
            double x = random.NextDouble() - .5, y = random.NextDouble() - .5;
            double falloff = 1 - 4 * (x * x + y * y);
            if (falloff < 0) continue;
            double r = .38 + random.NextDouble() * .82;
            var p = new Point(center.X + x * ActualWidth, center.Y + y * ActualHeight);
            if (p.Y > center.Y + 38 && Math.Abs(p.X - center.X) < 270)
            {
                random.NextDouble();
                continue;
            }
            dc.PushOpacity(falloff * (.15 + random.NextDouble() * .6));
            dc.DrawEllipse(dot, null, p, r, r);
            if (i % 13 == 0)
            {
                dc.DrawLine(line, new Point(p.X - 3.4, p.Y), new Point(p.X + 3.4, p.Y));
                dc.DrawLine(line, new Point(p.X, p.Y - 3.4), new Point(p.X, p.Y + 3.4));
            }
            dc.Pop();
        }
        if (ActualWidth >= 610) DrawFilaments(dc, center);
    }
    static void DrawFilaments(DrawingContext dc, Point center)
    {
        // A pair of fine, static standing waves frames the ring. Both fade
        // before reaching the centre or the window edge.
        var wash = new LinearGradientBrush { StartPoint = new Point(0, 0), EndPoint = new Point(1, 0) };
        wash.GradientStops.Add(new(Color.FromArgb(0, 42, 216, 151), 0));
        wash.GradientStops.Add(new(Color.FromArgb(47, 64, 251, 182), .22));
        wash.GradientStops.Add(new(Color.FromArgb(0, 64, 251, 182), .43));
        wash.GradientStops.Add(new(Color.FromArgb(0, 75, 202, 247), .57));
        wash.GradientStops.Add(new(Color.FromArgb(43, 73, 197, 231), .78));
        wash.GradientStops.Add(new(Color.FromArgb(0, 73, 197, 231), 1));
        var pen = new Pen(wash, .62);
        pen.Freeze();
        for (int i = 0; i < 22; i++)
        {
            double t = i / 21d;
            Point At(double x, double y) => new(center.X * (1 + x), center.Y + y);
            var strand = new StreamGeometry();
            using (var path = strand.Open())
            {
                path.BeginFigure(At(-1, -45 + t * 76), false, false);
                path.BezierTo(At(-.64, 136 - 85 * t), At(-.63, -110 + 63 * t), At(-.36, -42 + 63 * t), true, true);
                path.BezierTo(At(-.13, 13 + 75 * t), At(.12, -114 + 128 * t), At(.35, -14 + t * 62), true, true);
                path.BezierTo(At(.68, 101 - 74 * t), At(.64, -150 + 84 * t), At(1, -28 + t * 104), true, true);
            }
            strand.Freeze();
            dc.DrawGeometry(null, pen, strand);
        }
    }
}
