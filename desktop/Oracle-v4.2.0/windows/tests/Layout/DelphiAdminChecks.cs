using System.IO;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using OracleWindows;

internal static class DelphiAdminChecks
{
    static void Check(bool value, string message)
    {
        if (!value) throw new Exception("Delphi settings check failed. " + message);
    }

    // Validate only the inert argument list and sample data. No profile reads,
    // SSH invocation, local service calls, prompts or real settings changes.
    internal static void Run(Window owner, string? output)
    {
        if (Application.Current is not App { LayoutOnly: true }) throw new InvalidOperationException();
        const string host = "sample@10.0.2.3";
        foreach (string valid in new[] { host, "dev_name@172.16.0.4", "x@172.31.0.2", "test-name@192.168.1.9" })
            Check(DelphiAdmin.ValidHost(valid), "canonical private IPv4");
        foreach (string invalid in new[] { "", "example.org", "root@10.0.2.3", "name@192.168.256.1",
            "user@127.0.0.1", "user@172.32.0.1", "user@172.15.0.1", "user@10.01.2.3", "x@8.8.8.8",
            "name@10.0.2.3:22", "-option@10.0.2.3", "user.name@::1", host + "\nother", host + " -v", "user@@10.0.2.3" })
            Check(!DelphiAdmin.ValidHost(invalid), "reject untrusted destination or option");
        foreach (var verb in new[] { "status", "server", "interactive" })
        {
            var command = DelphiAdmin.Command(host, verb);
            var args = command.ArgumentList;
            Check(!command.UseShellExecute && command.CreateNoWindow && command.RedirectStandardOutput &&
                command.RedirectStandardError && command.FileName == Path.Combine(Environment.SystemDirectory, "OpenSSH", "ssh.exe"),
                "fixed system client");
            Check(args.Take(4).SequenceEqual(new[] { "-F", "none", "-T", "-n" }) && args[^2] == host &&
                args.Last() == "/usr/bin/python3 -I \"$HOME/Library/Application Support/Oracle/Control-v4.1.0/DelphiHost.py\" " + verb &&
                args.Contains("BatchMode=yes") && args.Contains("StrictHostKeyChecking=yes") &&
                args.Contains("UpdateHostKeys=no") && args.Contains("ForwardAgent=no") &&
                args.Contains("ClearAllForwardings=yes") && args.Contains("ConnectTimeout=4"), "fixed SSH options");
        }
        try { DelphiAdmin.Command(host, "reboot"); throw new Exception("Accepted arbitrary verb."); }
        catch (Notice) { }
        var state = DelphiAdmin.Parse("""{"keepAwake":true,"startAtLogin":true,"openChatOnStartup":false}"""u8.ToArray());
        Check(state.Mode == "Server", "server snapshot");
        foreach (var bad in new[] { "null", "{}", """{"keepAwake":true,"startAtLogin":true,"openChatOnStartup":false,"extra":false}""",
            """{"keepAwake":true,"startAtLogin":"true","openChatOnStartup":false}""",
            """{"keepAwake":false,"keepAwake":true,"startAtLogin":true,"openChatOnStartup":false}""", new string('x', 513) })
        {
            bool rejected = false;
            try { DelphiAdmin.Parse(System.Text.Encoding.UTF8.GetBytes(bad)); }
            catch (Exception error) when (error is Notice or JsonException or InvalidOperationException) { rejected = true; }
            Check(rejected, "invalid helper report");
        }
        var sheet = new DelphiAdmin(owner);
        Check(sheet.Title.EndsWith(" – Oracle", StringComparison.Ordinal), "screen control exclusion");
        foreach (int width in new[] { 475, 580 })
        {
            int height = width == 475 ? 510 : 610;
            sheet.Present(width == 475 ? null : state);
            var view = (FrameworkElement)sheet.Content;
            view.Measure(new Size(width, height));
            view.Arrange(new Rect(0, 0, width, height));
            view.UpdateLayout();
            Check(!sheet.IsVisible && !sheet.IsLoaded && view.ActualWidth <= width + 1, "offscreen and bounded");
            if (output == null) continue;
            var image = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
            image.Render(view);
            var png = new PngBitmapEncoder();
            png.Frames.Add(BitmapFrame.Create(image));
            using var file = File.Create(Path.Combine(output, $"delphi-settings-{width}.png"));
            png.Save(file);
        }
        Console.WriteLine("OK Delphi private destination, strict host checking, limited verbs, flags and Windows layout");
    }
}
