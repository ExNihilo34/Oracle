using System.Globalization;
using System.Windows;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

public sealed class Rain : FrameworkElement
{
    readonly DispatcherTimer ticker = new() { Interval = TimeSpan.FromMilliseconds(120) };
    readonly List<DrawingGroup> trails = [];
    int step;
    public Rain()
    {
        ticker.Tick += (_, _) => { if (Window.GetWindow(this) is { IsActive: true, WindowState: not WindowState.Minimized }) { step = (step + 1) % 1000000; InvalidateVisual(); } };
        void Update() => ticker.IsEnabled = IsVisible && ActualWidth > 810 && SystemParameters.ClientAreaAnimation && !SystemParameters.HighContrast;
        SizeChanged += (_, _) => Update();
        IsVisibleChanged += (_, _) => Update();
        Unloaded += (_, _) => ticker.Stop();
    }
    protected override void OnRender(DrawingContext dc)
    {
        if (ActualWidth <= 810 || ActualHeight < 100 || SystemParameters.HighContrast || !SystemParameters.ClientAreaAnimation) return;
        if (trails.Count == 0)
        {
            var rng = new Random(71);
            const string glyphs = "10X7341=<>0017^#90";
            var face = new Typeface((FontFamily)FindResource("Mono"), FontStyles.Normal, FontWeights.Normal, FontStretches.Normal);
            for (int t = 0; t < 19; t++)
            {
                var strip = new DrawingGroup();
                using (var paint = strip.Open())
                {
                    for (int j = 0; j < 22; j++)
                    {
                        if (j < 18 && rng.Next(6) == 0) continue;
                        var brush = new SolidColorBrush(Color.FromArgb((byte)(18 + j * j / 3), j == 21 ? (byte)185 : (byte)38, 246, 124));
                        paint.DrawText(new FormattedText(glyphs[rng.Next(glyphs.Length)].ToString(), CultureInfo.InvariantCulture,
                            FlowDirection.LeftToRight, face, 14, brush, VisualTreeHelper.GetDpi(this).PixelsPerDip), new Point(0, j * 18));
                    }
                }
                strip.Freeze(); trails.Add(strip);
            }
        }
        double edge = Math.Clamp((ActualWidth - 810) * .5, 0, 136);
        dc.PushClip(new RectangleGeometry(new Rect(RenderSize)));
        for (int side = 0; side < 2; side++) for (int n = 0; n * 17 < edge; n++)
        {
            int i = side * 63 + n + 1;
            double x = side == 0 ? 6 + n * 17 : ActualWidth - 14 - n * 17;
            dc.PushOpacity(.49 * Math.Pow(1 - n * 17 / edge, .9));
            dc.PushTransform(new TranslateTransform(x, (i * 239 + step * (2 + i % 5)) % (ActualHeight + 395) - 395));
            dc.DrawDrawing(trails[i % trails.Count]); dc.Pop(); dc.Pop();
        }
        dc.Pop();
    }
}
