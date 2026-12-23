using System.IO;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;

// Offline artwork generator. Run from the windows directory with the
// layout harness's --render-brand flag after changing the geometry.
internal static class BrandAssets
{
    const int Pixels = 640;
    internal static void Render()
    {
        if (!File.Exists("Oracle.Windows.csproj") || !Directory.Exists("assets"))
            throw new IOException("Run from the Windows source directory.");
        var mark = DrawMark();
        static byte[] Png(BitmapSource image)
        {
            var png = new PngBitmapEncoder();
            png.Frames.Add(BitmapFrame.Create(image));
            using var stream = new MemoryStream();
            png.Save(stream);
            return stream.ToArray();
        }
        byte[] symbol = Png(mark);
        File.WriteAllBytes("assets/Oracle.png", symbol);
        int[] sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256];
        var frames = new List<byte[]>();
        using var output = new MemoryStream();
        using var writer = new BinaryWriter(output);
        writer.Write((ushort)0); writer.Write((ushort)1); writer.Write((ushort)sizes.Length);
        int position = 6 + 16 * sizes.Length;
        foreach (int size in sizes)
        {
            var visual = new DrawingVisual();
            RenderOptions.SetBitmapScalingMode(visual, BitmapScalingMode.HighQuality);
            using (var context = visual.RenderOpen())
            {
                double crop = size <= 40 ? size * .047 : 0;
                context.DrawImage(mark, new Rect(-crop, -crop, size + crop * 2, size + crop * 2));
            }
            var image = new RenderTargetBitmap(size, size, 96, 96, PixelFormats.Pbgra32);
            image.Render(visual);
            var bytes = Png(image);
            frames.Add(bytes);
            writer.Write((byte)(size % 256)); writer.Write((byte)(size % 256));
            writer.Write((ushort)0); writer.Write((ushort)1); writer.Write((ushort)32);
            writer.Write(bytes.Length); writer.Write(position);
            position += bytes.Length;
        }
        foreach (var bytes in frames) writer.Write(bytes);
        File.WriteAllBytes("assets/Oracle.ico", output.ToArray());
        Console.WriteLine($"Wrote the Oracle mark and {frames.Count} Windows icon sizes.");
    }

    static BitmapSource DrawMark()
    {
        const int n = Pixels, samples = 2640, strands = 112;
        const double tau = Math.Tau;
        var light = new float[n * n * 3];
        var random = new Random(40);
        void Dot(double x, double y, double energy, double hue)
        {
            int ix = (int)x, iy = (int)y;
            if (ix < 0 || iy < 0 || ix > n - 2 || iy > n - 2) return;
            var fx = x - ix;
            var fy = y - iy;
            void Add(int index, double amount)
            {
                float level = (float)(amount * energy);
                light[index] += level * (float)(.048 + .053 * hue);
                light[index + 1] += level * (float)(1.05 - .51 * hue);
                light[index + 2] += level * (float)(.46 + .67 * hue);
            }
            int p = 3 * (ix + n * iy);
            Add(p, (1 - fx) * (1 - fy)); Add(p + 3, fx * (1 - fy));
            Add(p + 3 * n, (1 - fx) * fy); Add(p + 3 * n + 3, fx * fy);
        }

        // Sweep a twisting oval section around the ring. Tilt varies through the
        // sweep, creating an overlap at the upper right and a wide, open centre.
        for (int s = 0; s < strands; ++s)
        {
            double u = s * tau / strands;
            double brightness = .28 + .15 * Math.Cos(u * 5) + (s % 11 == 0 ? .38 : 0);
            for (int i = 0; i < samples; ++i)
            {
                double a = tau * i / samples;
                double roll = 2 * a + .69 * Math.Sin(a * 3 + .65) - .48;
                double warp = Math.Cos(u + roll);
                double depth = Math.Sin(u + roll);
                double ridge = 9 * Math.Sin(a * 3 + u - .5) + 6 * Math.Sin(a * 4 + 2 * u + .2);
                double radius = 197 + 37 * warp + ridge + 20 * Math.Sin(2 * a + .5) * Math.Cos(u)
                    + 12 * Math.Cos(3 * a - .62) + 6 * Math.Cos(a + u * 3);
                double angle = a + .105 * depth + .06 * Math.Cos(u);
                double x = n * .5 + radius * Math.Cos(angle);
                double y = n * .5 + radius * Math.Sin(angle) + depth * 21;
                double shade = .5 + .5 * Math.Sin(a * 2 - u * .6 - .4);
                double hue = Math.Clamp(.4 + .54 * Math.Cos(a - .1) + depth * .12, 0, 1);
                double strength = brightness * (.56 + shade + .29 * depth);
                Dot(x, y, strength, hue);
                if (random.NextDouble() < .055)
                {
                    double spread = 2 + 39 * Math.Pow(random.NextDouble(), 3);
                    Dot(x + spread * (random.NextDouble() - .5), y + spread * (random.NextDouble() - .5), strength * 1.6, hue);
                }
            }
        }
        // Separable box filters create soft light around the sharp individual fibres.
        var blur = (float[])light.Clone();
        var scratch = new float[light.Length];
        void Pass(float[] from, float[] to, int step, int row, int radius)
        {
            float inverse = 1f / (2 * radius + 1);
            for (int y = 0; y < n; y++)
                for (int c = 0; c < 3; c++)
                {
                    int start = row * y + c;
                    float sum = 0;
                    for (int x = -radius; x < n; x++)
                    {
                        if (x + radius < n) sum += from[start + (x + radius) * step];
                        if (x > radius) sum -= from[start + (x - radius - 1) * step];
                        if (x >= 0) to[start + x * step] = sum * inverse;
                    }
                }
        }
        foreach (int radius in new[] { 3, 9, 23 })
        {
            Pass(blur, scratch, 3, n * 3, radius);
            Pass(scratch, blur, n * 3, 3, radius);
            for (int i = 0; i < light.Length; i++) light[i] += blur[i] * .19f;
        }
        static byte Tone(float v) => (byte)Math.Clamp(255 * (1 - Math.Exp(-2.48 * v)), 0, 255);
        var pixels = new byte[n * n * 4];
        for (int i = 0; i < n * n; ++i)
        {
            byte r = Tone(light[i * 3]), g = Tone(light[i * 3 + 1]), b = Tone(light[i * 3 + 2]);
            pixels[i * 4] = b; pixels[i * 4 + 1] = g; pixels[i * 4 + 2] = r;
            pixels[i * 4 + 3] = Math.Max(r, Math.Max(g, b));
        }
        var image = BitmapSource.Create(n, n, 96, 96, PixelFormats.Pbgra32, null, pixels, n * 4);
        image.Freeze();
        return image;
    }
}
