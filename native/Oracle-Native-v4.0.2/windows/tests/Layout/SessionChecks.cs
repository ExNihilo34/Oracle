using System.IO;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using OracleWindows;

internal static class SessionChecks
{
    static void Check(bool result, string label)
    {
        if (!result) throw new Exception("Session monitor check failed. " + label);
    }

    // Stay entirely offscreen. The supplied snapshot throws if a test ever
    // starts polling a real process or contacts the model.
    internal static void Run(Window owner, string? output)
    {
        var sheet = new SessionSheet(owner, () => throw new Exception("Unexpected live session access."));
        Check(!sheet.Sampling && sheet.Title.EndsWith(" – Oracle", StringComparison.Ordinal), "window lifecycle");
        var second = TimeSpan.FromSeconds(1);
        Check(SessionReading.CpuShare(second, second * 2, 4) == 12.5, "CPU normalized per logical processor");
        Check(SessionReading.CpuShare(second * 9, second, 4) == 100, "CPU bounded");
        Check(SessionReading.CpuShare(second, TimeSpan.Zero, 4) is null &&
            SessionReading.CpuShare(-second, second, 4) is null &&
            SessionReading.CpuShare(second, second, 0) is null, "invalid sample intervals");
        Check(new SessionReading(default, 0, 0, 32, 8).RamUsed == .75 &&
            new SessionReading(default, 0, 0, 0, 0).RamUsed is null &&
            new SessionReading(default, 0, 0, 5, 6).RamUsed is null, "system RAM bounds");

        var info = new SessionInfo("Example local model", "On this PC   ·   127.0.0.1:8090",
            "Working", "Writing a sample response", 4392L << 20, "Text and photos   ·   Offline engine");
        double[] cpu = [2.1, 2.5, 3.7, 3.1, 7.4, 13.5, 11.7, 4.8, 3.2, 1.8, 2.6, 3.6, 8.1, 12.9,
            16.4, 10.8, 7.7, 9.6, 7.2, 3.9, 2.3, 2.9, 3.6, 9.5, 12.8, 10.3, 6.9, 5.3, 8.4, 8.9, 7.2];
        long[] memory = [198, 200, 201, 200, 207, 210, 209, 210, 202, 201, 201, 203, 204, 205, 211,
            214, 214, 216, 217, 218, 207, 208, 210, 211, 211, 215, 216, 215, 218, 219, 218];
        sheet.Present(info, new(default, 98, 500L << 20, 0, 0));
        for (int i = 0; i < cpu.Length; i++)
            sheet.Present(info, new(second * (2 * i + 2), cpu[i], memory[i] << 20, 32UL << 30, 19UL << 30));
        Check(sheet.CpuChart.Count == 31 && sheet.CpuChart.Peak == 16.4 && sheet.MemoryChart.Peak == 219, "rolling minute");
        Check(sheet.CpuReading.Text == $"{cpu[^1]:0.0}%" && sheet.MemoryReading.Text == "218 MiB", "current values");
        Check(AutomationProperties.GetName(sheet.CpuChart).Contains("Peak") &&
            AutomationProperties.GetName(sheet.MemoryChart).Contains("MiB"), "chart descriptions");
        Render(sheet, 580, 590, "monitor", output);
        Render(sheet, 530, 495, "monitor", output);
        sheet.Present(info, new(second * 90, 1, 120L << 20, 10, 10));
        Check(sheet.MemoryChart.Count == 1 && sheet.CpuChart.Count == 1, "a long pause never bridges the graph");
        sheet.Present(info with { Model = "No model selected", State = "Idle", Mode = "Server managed separately", EngineBytes = null },
            new(second * 92, double.NaN, null, 0, 0));
        Check(sheet.CpuReading.Text == "—" && sheet.MemoryReading.Text == "—" &&
            sheet.CpuChart.Count == 0 && sheet.MemoryChart.Count == 0, "missing readings remain unavailable");
        Render(sheet, 475, 440, "monitor-offline", output);
        Check(!sheet.Sampling && !sheet.IsLoaded && !sheet.IsVisible, "no polling during preview");
        Console.WriteLine("OK synthetic session monitor, live chart scales, missing data and compact layout");
    }

    static void Render(SessionSheet sheet, int width, int height, string name, string? output)
    {
        var view = (FrameworkElement)sheet.Content;
        view.Measure(new Size(width, height));
        view.Arrange(new Rect(0, 0, width, height));
        view.UpdateLayout();
        Check(!sheet.IsVisible && !sheet.IsLoaded, "synthetic preview must remain offscreen");
        foreach (var chart in new[] { sheet.CpuChart, sheet.MemoryChart })
        {
            var origin = chart.TranslatePoint(new Point(), view);
            Check(chart.ActualWidth >= 154 && chart.ActualHeight >= 60 &&
                origin.X >= 0 && origin.X + chart.ActualWidth <= width + 1, "chart bounds");
        }
        var cursor = sheet.CpuChart.TranslatePoint(new Point(sheet.CpuChart.ActualWidth, 0), view);
        Check(cursor.X < sheet.MemoryChart.TranslatePoint(new Point(), view).X, "separate CPU and RAM charts");
        var bitmap = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(view);
        if (output == null) return;
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create(bitmap));
        using var file = File.Create(Path.Combine(output, $"{name}-{width}.png"));
        png.Save(file);
    }
}
