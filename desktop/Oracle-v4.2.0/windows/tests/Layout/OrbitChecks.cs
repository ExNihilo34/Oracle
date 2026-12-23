using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using OracleWindows;

internal static class OrbitChecks
{
    internal static void Run()
    {
        static void Check(bool ok, string detail)
        {
            if (!ok) throw new InvalidOperationException("Welcome ring failed: " + detail);
        }

        Check(Orbit.MayAnimate(94, WindowState.Normal, true, true, false), "compact welcome");
        Check(Orbit.MayAnimate(260, WindowState.Maximized, true, true, false), "wide welcome");
        Check(!Orbit.MayAnimate(38, WindowState.Normal, true, true, false), "static sidebar");
        Check(!Orbit.MayAnimate(201, null, true, true, false), "detached");
        Check(!Orbit.MayAnimate(201, WindowState.Minimized, true, true, false), "minimized");
        Check(!Orbit.MayAnimate(201, WindowState.Normal, false, true, false), "hidden");
        Check(!Orbit.MayAnimate(201, WindowState.Normal, true, false, false), "reduced motion");
        Check(!Orbit.MayAnimate(201, WindowState.Normal, true, true, true), "high contrast");

        // Exercise WPF clocks without showing a window or waiting for a timer.
        var halo = new Orbit.Halo();
        Check(halo.Drift.HasAnimatedProperties && halo.Light.HasAnimatedProperties &&
            halo.Mint.HasAnimatedProperties && halo.Cyan.HasAnimatedProperties, "drift and both lights run");
        halo.Dispose();
        Check(!halo.Drift.HasAnimatedProperties && !halo.Light.HasAnimatedProperties &&
            !halo.Mint.HasAnimatedProperties && !halo.Cyan.HasAnimatedProperties, "all clocks detached");

        // Render opposite light positions over transparency, verifying the empty centre
        // and that energy moves along the outer band without filling the dark background.
        byte[] Frame(double angle)
        {
            halo.Mint.Angle = halo.Cyan.Angle = angle;
            var visual = new DrawingVisual();
            using (var dc = visual.RenderOpen())
            {
                dc.PushTransform(new ScaleTransform(.25, .25));
                dc.DrawDrawing(halo.Light);
                dc.Pop();
            }
            var bitmap = new RenderTargetBitmap(160, 160, 96, 96, PixelFormats.Pbgra32);
            bitmap.Render(visual);
            var pixels = new byte[160 * 160 * 4];
            bitmap.CopyPixels(pixels, 160 * 4, 0);
            return pixels;
        }
        byte[] right = Frame(0), left = Frame(180);
        static int Alpha(byte[] pixels, int x, int y) => pixels[(160 * y + x) * 4 + 3];
        Check(Alpha(right, 130, 80) > 30 && Alpha(right, 30, 80) == 0, "right-hand light");
        Check(Alpha(left, 30, 80) > 30 && Alpha(left, 130, 80) == 0, "left-hand light");
        Check(Alpha(right, 80, 80) == 0 && Alpha(left, 80, 80) == 0 &&
            Alpha(right, 0, 0) == 0 && Alpha(left, 159, 159) == 0, "dark centre and edges");
        Console.WriteLine("Welcome ring passed visibility, motion, clock cleanup and lighting checks.");
    }
}
