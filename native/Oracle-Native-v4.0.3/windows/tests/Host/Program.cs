using Microsoft.Web.WebView2.Core;
using OracleWindows;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;

internal static class HostCheck
{
    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length != 1) throw new ArgumentException("Supply a scratch directory for the synthetic workspace.");
        var app = new App { LayoutOnly = true, ShutdownMode = ShutdownMode.OnExplicitShutdown };
        app.InitializeComponent();
        app.Dispatcher.InvokeAsync(async () =>
        {
            try
            {
                await Check(Path.GetFullPath(args[0]));
                await Reconnect(Path.GetFullPath(args[0]));
                app.Shutdown(0);
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.GetType().Name + " " + ex.Message); app.Shutdown(1);
            }
        });
        return app.Run();
    }
    static void Snap(Window window, string path)
    {
        var visual = (FrameworkElement)window.Content;
        visual.UpdateLayout();
        var bitmap = new RenderTargetBitmap((int)visual.ActualWidth, (int)visual.ActualHeight, 96, 96, PixelFormats.Pbgra32);
        bitmap.Render(visual);
        var png = new PngBitmapEncoder();
        png.Frames.Add(BitmapFrame.Create(bitmap));
        using var file = File.Create(path);
        png.Save(file);
    }
    static IEnumerable<Button> Actions(DependencyObject parent)
    {
        foreach (var child in LogicalTreeHelper.GetChildren(parent).OfType<DependencyObject>())
        {
            if (child is Button button) yield return button;
            else foreach (var nested in Actions(child)) yield return nested;
        }
    }
    // A second, isolated port simulates a service becoming available and
    // temporarily dropping out. No prompts or existing chat data are used.
    static async Task Reconnect(string path)
    {
        using var server = new TcpListener(IPAddress.Loopback, 0);
        server.Start();
        using var stop = new CancellationTokenSource(TimeSpan.FromSeconds(45));
        var service = new OracleService(((IPEndPoint)server.LocalEndpoint).Port);
        bool available = false, openedChat = false;
        async Task Respond(TcpClient request)
        {
            using (request)
            {
                try
                {
                    using var io = request.GetStream();
                    using var reader = new StreamReader(io, Encoding.ASCII);
                    string? head = await reader.ReadLineAsync(stop.Token);
                    if (head == null) return;
                    while (!string.IsNullOrEmpty(await reader.ReadLineAsync(stop.Token))) { }
                    bool ping = head.StartsWith("GET /api/ping ");
                    string body = ping ? (available ? "{\"app\":\"oracle\",\"version\":\"3.6.0\"}" : "{}") :
                        "<!doctype html><title>Sample workspace</title><textarea></textarea>";
                    var mime = ping ? "application/json" : "text/html";
                    await io.WriteAsync(Encoding.ASCII.GetBytes($"HTTP/1.1 200 OK\r\nContent-Type: {mime}\r\nConnection: close\r\nContent-Length: {body.Length}\r\n\r\n{body}"), stop.Token);
                }
                catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
                catch (IOException) { /* a speculative browser request was abandoned */ }
            }
        }
        async Task Serve()
        {
            var clients = new List<Task>();
            try
            {
                while (!stop.IsCancellationRequested)
                {
                    clients.Add(Respond(await server.AcceptTcpClientAsync(stop.Token)));
                }
            }
            catch (OperationCanceledException) when (stop.IsCancellationRequested) { }
            finally { await Task.WhenAll(clients); }
        }
        var replies = Serve();
        var window = new Workbench(service, path, () => openedChat = true)
        {
            ShowActivated = false,
            ShowInTaskbar = false,
            WindowStartupLocation = WindowStartupLocation.Manual,
            Left = -6000,
            Top = 40,
            Width = 640,
            Height = 480
        };
        try
        {
            window.Show();
            for (int i = 0; i < 50 && window.ServiceStatus != "Offline"; i++) await Task.Delay(80);
            if (window.Connected || window.ServiceStatus != "Offline" || window.TestSurface != null)
                throw new Exception("Unexpected service should remain disconnected");
            Snap(window, Path.Combine(path, "workspace-offline-640.png"));
            var actions = Actions(window).Where(b => b.IsVisible).ToArray();
            if (actions.Any(b => string.IsNullOrWhiteSpace(AutomationProperties.GetName(b)) || b.ActualWidth < 24 ||
                b.TranslatePoint(new Point(), window).X + b.ActualWidth > window.ActualWidth + 1 || b.Content is "Start Oracle"))
                throw new Exception("Offline action unavailable, clipped or unlabelled");
            actions.First(b => AutomationProperties.GetName(b) == "Native chat").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if (!openedChat) throw new Exception("Native chat must stay available while offline");
            window.Width = 1280; window.Height = 820;
            await Task.Delay(150);
            Snap(window, Path.Combine(path, "workspace-offline-1280.png"));
            window.OpenPage("projects");
            await Task.Delay(200);
            available = true;
            for (int i = 0; i < 180 && !window.Connected; i++) await Task.Delay(100);
            if (!window.Connected || window.TestSurface?.CoreWebView2 is not { } web)
                throw new Exception("Automatic reconnect failed");
            for (int i = 0; i < 25 && !web.Source.EndsWith("#/projects"); i++) await Task.Delay(80);
            if (!web.Source.EndsWith("#/projects")) throw new Exception("Lost queued workspace page");
            await web.ExecuteScriptAsync("document.querySelector('textarea').value='Keep this draft'");
            available = false;
            await window.RefreshConnection();
            if (window.ServiceStatus != "Offline") throw new Exception("Offline status not shown");
            available = true;
            await window.RefreshConnection();
            if (window.ServiceStatus != "Local · 3.6.0" || window.TestSurface?.CoreWebView2 != web ||
                await web.ExecuteScriptAsync("document.querySelector('textarea').value") != "\"Keep this draft\"")
                throw new Exception("Service recovery replaced the active document");
            Console.WriteLine("OK conflict, accessible controls, queued route, automatic reconnect and draft preservation");
        }
        finally
        {
            window.Close(); stop.Cancel(); await replies;
        }
    }
    static async Task Check(string path)
    {
        var service = new OracleService(19483);
        if (OracleService.Identify("{\"app\":\"oracle\",\"version\":\"3.6.0\\n\"}"u8.ToArray()) != null ||
            OracleService.Identify("{\"app\":\"oracle\",\"version\":\"\\uD800\"}"u8.ToArray()) != null)
            throw new Exception("Malformed service identity accepted");
        using var http = new HttpClient(new HttpClientHandler { UseCookies = false, UseProxy = false, AllowAutoRedirect = false })
        {
            Timeout = TimeSpan.FromSeconds(2),
            MaxResponseContentBufferSize = 4096
        };
        using var mock = JsonDocument.Parse(await http.GetByteArrayAsync(new Uri(service.Root, "api/status")));
        if (mock.RootElement.GetProperty("hardware").GetProperty("text").GetString() != "Local UI preview")
            throw new InvalidOperationException("This check requires the synthetic server.");
        if (service.CanStart() || await service.Probe(CancellationToken.None) != "3.6.0")
            throw new InvalidOperationException("The test port must identify the fixture without permitting a service launch.");
        Console.WriteLine("OK local workspace detection");
        var window = new Workbench(service, path, () => { })
        {
            ShowActivated = false,
            ShowInTaskbar = false,
            WindowStartupLocation = WindowStartupLocation.Manual,
            Left = -6000,
            Top = 40,
            Width = 1280,
            Height = 840
        };
        try
        {
            window.Show();
            for (int n = 0; n < 200 && !window.Connected; n++) await Task.Delay(120);
            if (!window.Connected || window.TestSurface?.CoreWebView2 is not { } web)
                throw new Exception("Workspace failed to load. " + window.ConnectionState);
            if (!web.Profile.IsInPrivateModeEnabled || web.Settings.AreHostObjectsAllowed || web.Settings.IsWebMessageEnabled
                || web.Settings.IsPasswordAutosaveEnabled || web.Settings.IsGeneralAutofillEnabled || web.Settings.AreDevToolsEnabled)
                throw new Exception("Browser isolation");
            Console.WriteLine("OK private browser, host access disabled");
            if (window.Title != "Workspace – Oracle") throw new Exception("Unprotected workspace title");
            var search = Actions(window).Single(b => AutomationProperties.GetName(b) == "Parallel search");
            if (!search.IsVisible) throw new Exception("Missing parallel search button");
            var panel = new ParallelSearchWindow(window, service)
            {
                WindowStartupLocation = WindowStartupLocation.Manual, Left = -6000, Top = 40
            };
            panel.Show();
            if (!panel.Protected || panel.Title != "Parallel search – Oracle" || panel.Query.Text != "" ||
                panel.SearchNow.IsEnabled || panel.Queue.IsEnabled || !ParallelSearchWindow.IsOracleInput(0x4F52434C)
                || ParallelSearchWindow.IsOracleInput(0)) throw new Exception("Capture protection or input guard missing");
            panel.Query.Text = "name@example.org";
            if (panel.Queue.IsEnabled || panel.SearchNow.IsEnabled) throw new Exception("Rejected query accepted");
            panel.Query.Text = "public tide tables";
            panel.UpdateLayout();
            Snap(panel, Path.Combine(path, "parallel-search.png"));
            if (!panel.Queue.IsEnabled || !panel.SearchNow.IsEnabled) throw new Exception("Valid public query rejected");
            panel.SearchNow.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if (panel.Query.IsReadOnly || panel.ResultCount != 0) throw new Exception("Click without user input was accepted");
            panel.Clear.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if (panel.Query.Text.Length != 0 || panel.Queue.IsEnabled) throw new Exception("Clear failed");
            panel.Close();
            Console.WriteLine("OK protected search window, tagged input rejection, query review and clear");
            string local = service.Start.AbsoluteUri;
            string target = new Uri(service.Root, "?w=parallel-search").AbsoluteUri;
            if (!web.Settings.UserAgent.Contains(" OracleParallelSearch/1") ||
                !service.ParallelRequest(local, target, true) || service.ParallelRequest(local, target, false) ||
                service.ParallelRequest("https://example.org/", target, true) ||
                service.ParallelRequest(local, target + "&q=hidden", true) ||
                service.ParallelRequest(local, target + "#hidden", true))
                throw new Exception("Unexpected parallel search route");
            if (!window.MayPrompt(local, local, CoreWebView2PermissionKind.ClipboardRead, true) ||
                window.MayPrompt(local, local, CoreWebView2PermissionKind.ClipboardRead, false) ||
                window.MayPrompt(local, local, CoreWebView2PermissionKind.Camera, true) ||
                window.MayPrompt(local, local + "x", CoreWebView2PermissionKind.Geolocation, true) ||
                window.MayPrompt("https://example.org/", local, CoreWebView2PermissionKind.Microphone, true) ||
                window.MayPrompt(local, "https://example.org/", CoreWebView2PermissionKind.Microphone, true))
                throw new Exception("Workspace permissions");
            Console.WriteLine("OK permission prompt boundaries");
            async Task AssertPage(string expression, string label)
            {
                for (int i = 0; i < 45; i++)
                {
                    if (await web.ExecuteScriptAsync("Boolean(" + expression + ")") == "true") { Console.WriteLine("OK " + label); return; }
                    await Task.Delay(120);
                }
                throw new Exception("Failed " + label);
            }
            await AssertPage("document.querySelector('.projects-nav') && document.querySelector('textarea,[contenteditable=true]')", "workspace");
            await web.ExecuteScriptAsync("""document.querySelector('[aria-label="Add pictures and tools"]').click()""");
            await AssertPage("document.querySelector('[data-focus-key=tool-screen]')?.getAttribute('aria-checked') === 'false'", "screen control initially off");
            await web.ExecuteScriptAsync("document.querySelector('[data-focus-key=tool-screen]').click()");
            await AssertPage("document.querySelector('[data-focus-key=tool-parallel]')?.href === '" + target + "' && !document.querySelector('[data-focus-key=tool-web]')", "separate lookup replaces chat web tool");
            await web.ExecuteScriptAsync("document.querySelector('[data-focus-key=tool-screen]').click()");
            await AssertPage("document.querySelector('[data-focus-key=tool-web]') && !document.querySelector('[data-focus-key=tool-parallel]')", "screen disarm restores original menu");
            await web.ExecuteScriptAsync("document.querySelector('textarea').click()");
            const string openMonitor = "document.querySelector('.monitor-nav[aria-expanded=true]:not([hidden])')";
            await AssertPage(openMonitor, "monitor open on launch");
            await web.ExecuteScriptAsync("document.querySelector('.monitor-nav').click()");
            await AssertPage("document.querySelector('.monitor-nav[aria-expanded=false]')", "collapse monitor");
            window.OpenPage("monitor");
            await AssertPage(openMonitor, "reopen monitor from menu");
            foreach (var section in new[] { "projects", "settings", "models", "downloads", "machines", "council", "memory", "folders", "engine", "appearance", "new" })
            {
                window.OpenPage(section);
                await AssertPage("location.hash.startsWith('" + OracleService.Section(section) + "')", section);
                string selector = section switch
                {
                    "projects" => ".proj-list-head",
                    "settings" => "#settings-panel[data-tab=general]",
                    "downloads" => "#settings-panel [aria-label=\"Hugging Face model\"]",
                    "new" => "textarea,[contenteditable=true]",
                    _ => "#settings-panel[data-tab=" + section + "]"
                };
                await AssertPage("document.querySelector('" + selector + "')", section + " content");
            }
            await web.ExecuteScriptAsync("location.hash='#/chat/0000000000000001'");
            await AssertPage("document.body.innerText.includes('What can I test in this window?')", "fixture conversation");
            async Task Capture(string filename, double width, double height)
            {
                window.Width = width; window.Height = height;
                await Task.Delay(700);
                await AssertPage("document.body.innerText.includes('What can I test in this window?')", filename);
                await using var image = File.Create(Path.Combine(path, filename));
                await web.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, image);
            }
            await Capture("workspace-sample.png", 1280, 840);
            await Capture("workspace-compact.png", 720, 680);
            await Capture("workspace-ultrawide.png", 3440, 1440);
            Console.WriteLine("OK WebView2 workspace and local demo");
        }
        finally { window.Close(); }
    }
}
