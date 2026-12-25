using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using OracleWindows;

internal static class OrbitChecks
{
    internal static void Run(string? output)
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

        using var halo = new Orbit.Halo();
        Check(halo.Drift.HasAnimatedProperties && halo.Light.HasAnimatedProperties &&
            halo.Mint.HasAnimatedProperties && halo.Cyan.HasAnimatedProperties, "drift and both lights run");
        Check(halo.Breath.HasAnimatedProperties && halo.Aura.HasAnimatedProperties &&
            halo.Turn.HasAnimatedProperties && halo.Weave.HasAnimatedProperties, "breath and weave run");
        // Capture the same retained drawing twice. A running clock on a brush
        // which was accidentally copied or frozen must not count as movement.
        var mark = new DrawingVisual();
        using (var dc = mark.RenderOpen()) halo.Draw(dc);
        byte[] Capture(int size, string phase)
        {
            var scaled = new DrawingVisual();
            using (var dc = scaled.RenderOpen())
            {
                double scale = size / Orbit.Halo.Side;
                dc.PushTransform(new ScaleTransform(scale, scale));
                dc.DrawDrawing(mark.Drawing);
                dc.Pop();
            }
            var bitmap = new RenderTargetBitmap(size, size, 96, 96, PixelFormats.Pbgra32);
            bitmap.Render(scaled);
            if (output != null)
            {
                var png = new PngBitmapEncoder();
                png.Frames.Add(BitmapFrame.Create(bitmap));
                using var file = File.Create(Path.Combine(output, $"orbit-{phase}-{size}.png"));
                png.Save(file);
            }
            var pixels = new byte[size * size * 4];
            bitmap.CopyPixels(pixels, size * 4, 0);
            Check(pixels[4 * ((size / 2) * size + size / 2) + 3] < 4, "clear centre");
            Check(pixels[3] == 0 && pixels[^1] == 0, "transparent corners");
            return pixels;
        }
        // Wait for a phase, not a particular frame. Slow software renderers
        // can skip frames while the rest of the layout suite is running.
        static void WaitForPhase(Func<bool> reached)
        {
            if (reached()) return;
            var frame = new DispatcherFrame();
            var deadline = System.Diagnostics.Stopwatch.StartNew();
            var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(40) };
            timer.Tick += (_, _) =>
            {
                if (reached() || deadline.Elapsed.TotalSeconds > 12) frame.Continue = false;
            };
            timer.Start();
            try { Dispatcher.PushFrame(frame); }
            finally { timer.Stop(); }
            Check(reached(), "animation reached the expected phase");
        }
        WaitForPhase(() => halo.Breath.ScaleX < .982 && halo.Aura.Opacity < .5);
        int[] sizes = [94, 201, 260];
        var before = sizes.Select(s => Capture(s, "rest")).ToArray();
        double initialScale = halo.Breath.ScaleX, initialGlow = halo.Aura.Opacity;
        WaitForPhase(() => halo.Breath.ScaleX > 1.015 && halo.Aura.Opacity > .85);
        Check(halo.Breath.ScaleX > initialScale + .015 && halo.Aura.Opacity > initialGlow + .2,
            "breath and aura progress together");
        Check(Math.Abs(halo.Breath.ScaleX - halo.Breath.ScaleY) < .0001, "round breath");
        for (int j = 0; j < sizes.Length; j++)
        {
            int size = sizes[j], changed = 0;
            byte[] after = Capture(size, "lift");
            for (int i = 0; i < after.Length; i += 4)
                if (Math.Abs(after[i + 1] - before[j][i + 1]) > 10) changed++;
            Check(changed > size * size * .04, $"visible flow at {size} pixels");
            Console.WriteLine($"Welcome ring {size}px: {changed} pixels visibly changed.");
        }
        halo.Dispose();
        Check(!halo.Drift.HasAnimatedProperties && !halo.Light.HasAnimatedProperties &&
            !halo.Mint.HasAnimatedProperties && !halo.Cyan.HasAnimatedProperties, "all clocks detached");
        Check(!halo.Breath.HasAnimatedProperties && !halo.Aura.HasAnimatedProperties &&
            !halo.Turn.HasAnimatedProperties && !halo.Weave.HasAnimatedProperties, "breath and weave stop");
        Check(halo.Breath.Value.IsIdentity && halo.Turn.Value.IsIdentity && halo.Weave.Value.IsIdentity &&
            halo.Drift.Value.IsIdentity, "motion resets to rest");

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
