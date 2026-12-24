using System.ComponentModel;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Media.Imaging;

namespace OracleWindows;

// Both sizes share the original artwork. Only the welcome mark has clocks.
public sealed class Orbit : FrameworkElement
{
    static readonly Lazy<BitmapSource> Art = new(() =>
    {
        var image = new BitmapImage(new Uri($"pack://application:,,,/{typeof(Orbit).Assembly.GetName().Name};component/assets/Oracle.png"));
        image.Freeze();
        return image;
    });
    Window? host;
    ScrollViewer? viewport;
    Halo? halo;

    public Orbit()
    {
        RenderOptions.SetBitmapScalingMode(this, BitmapScalingMode.HighQuality);
        Loaded += Attach;
        Unloaded += Detach;
        SizeChanged += (_, _) => UpdateMotion();
        IsVisibleChanged += (_, _) => UpdateMotion();
    }

    void Attach(object sender, RoutedEventArgs e)
    {
        host = Window.GetWindow(this);
        if (host != null) host.StateChanged += WindowChanged;
        for (var parent = VisualTreeHelper.GetParent(this); parent != null; parent = VisualTreeHelper.GetParent(parent))
        {
            if (parent is not ScrollViewer scroll) continue;
            viewport = scroll;
            viewport.ScrollChanged += Scrolled;
            break;
        }
        SystemParameters.StaticPropertyChanged += PreferenceChanged;
        UpdateMotion();
    }

    void Detach(object sender, RoutedEventArgs e)
    {
        SystemParameters.StaticPropertyChanged -= PreferenceChanged;
        if (host != null) host.StateChanged -= WindowChanged;
        if (viewport != null) viewport.ScrollChanged -= Scrolled;
        host = null;
        viewport = null;
        UpdateMotion();
    }

    void WindowChanged(object? sender, EventArgs e) => UpdateMotion();
    void Scrolled(object sender, ScrollChangedEventArgs e) => UpdateMotion();
    void PreferenceChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName is not (null or "" or nameof(SystemParameters.ClientAreaAnimation) or nameof(SystemParameters.HighContrast))) return;
        if (!Dispatcher.CheckAccess())
        {
            Dispatcher.InvokeAsync(() => PreferenceChanged(sender, e));
            return;
        }
        UpdateMotion();
        InvalidateVisual();
    }

    internal static bool MayAnimate(double size, WindowState? state, bool visible, bool animations, bool highContrast) =>
        visible && size >= 80 && (state is WindowState.Normal or WindowState.Maximized) && animations && !highContrast;

    void UpdateMotion()
    {
        bool run = MayAnimate(Math.Min(ActualWidth, ActualHeight), host?.WindowState, IsVisible && IsLoaded,
            SystemParameters.ClientAreaAnimation, SystemParameters.HighContrast);
        // A ScrollViewer can clip a visible child completely in a short window.
        if (run && viewport != null)
            run = IsDescendantOf(viewport) && TransformToAncestor(viewport).TransformBounds(new Rect(RenderSize))
                .IntersectsWith(new Rect(viewport.RenderSize));
        if (run == (halo != null)) return;
        halo?.Dispose();
        halo = run ? new Halo() : null;
        InvalidateVisual();
    }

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
        if (halo == null) { dc.DrawImage(Art.Value, box); return; }
        double scale = size / Halo.Side;
        dc.PushTransform(new MatrixTransform(scale, 0, 0, scale, box.X, box.Y));
        halo.Draw(dc);
        dc.Pop();
    }

    internal sealed class Halo : IDisposable
    {
        internal const double Side = 640;
        internal static readonly Rect Bounds = new(0, 0, Side, Side);
        const double Center = Side / 2;
        static readonly StreamGeometry Fibres = MakeFibres();
        static readonly DrawingGroup Radiance = MakeRadiance();
        internal readonly ScaleTransform Breath = new(1, 1, Center, Center);
        internal readonly RotateTransform Turn = new(0, Center, Center);
        internal readonly RotateTransform Weave = new(0, Center, Center);
        internal readonly TranslateTransform Drift = new();
        internal readonly DrawingGroup Aura = new();
        internal readonly DrawingGroup Light = new();
        internal readonly RotateTransform Mint = new(-55, Center, Center);
        internal readonly RotateTransform Cyan = new(128, Center, Center);

        internal Halo()
        {
            Aura.Children.Add(Radiance);
            using (var dc = Light.Open())
            {
                Illuminate(dc, Mint, Color.FromRgb(174, 255, 223), 194, 120, 169, 49);
                Illuminate(dc, Cyan, Color.FromRgb(111, 229, 255), 208, 106, 151, 42);
            }
            // Keep the centre fixed in layout. The glow follows the same breath
            // while the two glints travel independently along the woven edge.
            const double inhale = 3.6;
            Animate(Breath, ScaleTransform.ScaleXProperty, .978, 1.022, inhale, sway: true);
            Animate(Breath, ScaleTransform.ScaleYProperty, .978, 1.022, inhale, sway: true);
            Animate(Aura, DrawingGroup.OpacityProperty, .42, .94, inhale, sway: true);
            Animate(Turn, RotateTransform.AngleProperty, -3.2, 3.2, 5.3, sway: true);
            Animate(Weave, RotateTransform.AngleProperty, 7, -7, 4.2, sway: true);
            Animate(Mint, RotateTransform.AngleProperty, -55, 305, 12);
            Animate(Cyan, RotateTransform.AngleProperty, 128, -232, 19);
            Animate(Light, DrawingGroup.OpacityProperty, .69, .97, inhale, sway: true);
            Animate(Drift, TranslateTransform.XProperty, -2.4, 2.4, 5.7, sway: true);
            Animate(Drift, TranslateTransform.YProperty, 4.5, -4.5, inhale, sway: true);
        }

        internal void Draw(DrawingContext dc)
        {
            dc.PushTransform(Drift);
            dc.PushTransform(Turn);
            dc.PushTransform(Breath);
            dc.DrawDrawing(Aura);
            dc.DrawImage(Art.Value, Bounds);
            dc.PushTransform(Weave);
            dc.DrawDrawing(Light);
            dc.Pop();
            dc.Pop();
            dc.Pop();
            dc.Pop();
        }

        // A transparent centre keeps the counter open. Use one frozen feathered
        // gradient instead of blurring an offscreen image on each frame.
        static DrawingGroup MakeRadiance()
        {
            var glow = new RadialGradientBrush();
            glow.GradientStops.Add(new(Color.FromArgb(0, 24, 214, 186), .29));
            glow.GradientStops.Add(new(Color.FromArgb(29, 29, 229, 199), .46));
            glow.GradientStops.Add(new(Color.FromArgb(89, 47, 248, 206), .62));
            glow.GradientStops.Add(new(Color.FromArgb(43, 22, 211, 199), .75));
            glow.GradientStops.Add(new(Color.FromArgb(9, 15, 185, 212), .89));
            glow.GradientStops.Add(new(Color.FromArgb(0, 15, 185, 212), 1));
            var drawing = new DrawingGroup();
            using (var dc = drawing.Open())
                dc.DrawEllipse(glow, null, new Point(Center, Center), Center, Center);
            drawing.Freeze();
            return drawing;
        }

        static void Animate(Animatable target, DependencyProperty property, double from, double to, double seconds, bool sway = false)
        {
            var motion = new DoubleAnimation(from, to, TimeSpan.FromSeconds(seconds))
            {
                RepeatBehavior = RepeatBehavior.Forever, AutoReverse = sway,
                EasingFunction = sway ? new SineEase { EasingMode = EasingMode.EaseInOut } : null
            };
            Timeline.SetDesiredFrameRate(motion, 30);
            target.BeginAnimation(property, motion);
        }

        static void Illuminate(DrawingContext dc, RotateTransform sweep, Color tone, double radius, double width, double height, byte glow)
        {
            RadialGradientBrush Beam(byte alpha)
            {
                var origin = new Point(Center + radius, Center);
                var brush = new RadialGradientBrush
                {
                    Center = origin, GradientOrigin = origin, RadiusX = width, RadiusY = height,
                    MappingMode = BrushMappingMode.Absolute, Transform = sweep
                };
                Color Tint(byte a) => Color.FromArgb(a, tone.R, tone.G, tone.B);
                brush.GradientStops.Add(new(Tint(alpha), 0));
                brush.GradientStops.Add(new(Tint((byte)(alpha * .46)), .5));
                brush.GradientStops.Add(new(Tint(0), 1));
                return brush;
            }
            dc.DrawRectangle(Beam(glow), null, Bounds);
            dc.DrawGeometry(null, new Pen(Beam((byte)(glow * 5)), 2.05), Fibres);
        }

        // Sample a handful of the 112 strands in BrandAssets.DrawMark once.
        // The frozen paths share the artwork's 640-unit coordinate system.
        static StreamGeometry MakeFibres()
        {
            var shape = new StreamGeometry();
            using (var path = shape.Open())
            {
                for (int strand = 0; strand < 112; strand += 11)
                {
                    double u = Math.Tau * strand / 112;
                    for (int i = 0; i < 240; i++)
                    {
                        double a = Math.Tau * i / 240;
                        double roll = 2 * a + .69 * Math.Sin(a * 3 + .65) - .48;
                        double depth = Math.Sin(u + roll);
                        double ridge = 9 * Math.Sin(a * 3 + u - .5) + 6 * Math.Sin(a * 4 + 2 * u + .2);
                        double radius = 197 + 37 * Math.Cos(u + roll) + ridge + 20 * Math.Sin(2 * a + .5) * Math.Cos(u)
                            + 12 * Math.Cos(3 * a - .62) + 6 * Math.Cos(a + u * 3);
                        double angle = a + .105 * depth + .06 * Math.Cos(u);
                        var p = new Point(Center + radius * Math.Cos(angle), Center + radius * Math.Sin(angle) + depth * 21);
                        if (i == 0) path.BeginFigure(p, false, true);
                        else path.LineTo(p, true, true);
                    }
                }
            }
            shape.Freeze();
            return shape;
        }

        public void Dispose()
        {
            Breath.BeginAnimation(ScaleTransform.ScaleXProperty, null);
            Breath.BeginAnimation(ScaleTransform.ScaleYProperty, null);
            Turn.BeginAnimation(RotateTransform.AngleProperty, null);
            Weave.BeginAnimation(RotateTransform.AngleProperty, null);
            Aura.BeginAnimation(DrawingGroup.OpacityProperty, null);
            Mint.BeginAnimation(RotateTransform.AngleProperty, null);
            Cyan.BeginAnimation(RotateTransform.AngleProperty, null);
            Light.BeginAnimation(DrawingGroup.OpacityProperty, null);
            Drift.BeginAnimation(TranslateTransform.XProperty, null);
            Drift.BeginAnimation(TranslateTransform.YProperty, null);
        }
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
