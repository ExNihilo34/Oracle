using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;
using Microsoft.Win32;

namespace OracleWindows;

/// <summary>The local service owns the workspace. No native objects are exposed to page scripts.</summary>
internal sealed partial class Workbench : Window
{
    readonly OracleService service;
    readonly string profile;
    readonly Action openDirect;
    readonly Grid content = new();
    readonly CancellationTokenSource shutdown = new();
    WebView2? web;
    bool checking, ready, watching, polling, rendererSlow, promptActive;
    int generation, document;
    string queued = "";
    void CheckNow()
    {
        if (!ready) _ = Connect(false);
        else if (!checking && !polling) _ = RefreshConnection();
    }
    void Heartbeat(object? sender, EventArgs args)
    {
        if (!IsVisible || WindowState == WindowState.Minimized || (!ready && !watching)) return;
        _ = RefreshConnection();
    }
    // A live page owns unsent drafts, scroll position and active requests.
    // Leave it in place during a service restart. Only a waiting screen with
    // no browser document can attach automatically when the service appears.
    internal async Task RefreshConnection()
    {
        if (polling || checking || shutdown.IsCancellationRequested) return;
        polling = true;
        var request = generation;
        var token = shutdown.Token;
        try
        {
            string? version = await service.Probe(token);
            if (token.IsCancellationRequested || request != generation || checking) return;
            if (!ready)
            {
                if (watching && version != null && web == null) await Connect(false);
                return;
            }
            if (!rendererSlow) Connection(version == null ? "Offline" : $"Local · {version}", version == null ? Warning : Mint);
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or System.ComponentModel.Win32Exception)
        {
            if (!token.IsCancellationRequested && request == generation) Connection("Check service", Warning);
        }
        finally { polling = false; }
    }
    internal void OpenPage(string page)
    {
        if (page != "monitor" && OracleService.Section(page) == null) return;
        if (!ready || web == null)
        {
            queued = page; if (IsLoaded && !checking) _ = Connect(false); return;
        }
        _ = NavigateSection(web, page);
    }
    async Task NavigateSection(WebView2 view, string page)
    {
        try
        {
            var browser = view.CoreWebView2;
            if (!service.Page(browser.Source)) return;
            if (page == "monitor")
            {
                await browser.ExecuteScriptAsync("""
                    if(document.querySelector('#app.sidebar-collapsed'))
                        document.querySelector('[aria-label="Open sidebar"]')?.click();
                    else if(document.querySelector('.sidebar[aria-hidden]'))
                        document.querySelector('[aria-label="Open chats"]')?.click();
                    document.querySelector('.monitor-nav[aria-expanded=false]:not([hidden])')?.click()
                    """);
            }
            else if (OracleService.Section(page) is string target)
            {
                // These routes are fixed. Keep the current document and any active reply.
                await browser.ExecuteScriptAsync("location.hash='" + target + "'");
            }
        }
        catch (Exception e) when (e is InvalidOperationException or System.Runtime.InteropServices.COMException)
        {
            if (web == view) Announce("Workspace disconnected", "Try again to reopen the workspace.");
        }
    }
    void Announce(string title, string text, bool loading = false, bool offerStart = false, bool waitForService = false)
    {
        ready = false; watching = waitForService;
        heading.Text = title; detail.Text = text;
        caption.Text = "";
        Connection(loading ? "Connecting" : watching ? "Offline" : "Unavailable", loading ? Muted : Warning);
        fallback.Visibility = Visibility.Visible;
        retry.Visibility = loading ? Visibility.Collapsed : Visibility.Visible;
        retry.Background = offerStart ? Panel : Mint;
        retry.Foreground = offerStart ? White : Base;
        start.Visibility = offerStart ? Visibility.Visible : Visibility.Collapsed;
        if (web != null) web.Visibility = Visibility.Hidden;
        if (!loading && IsActive) (offerStart ? start : retry).Focus();
    }
    void DisposeView()
    {
        var previous = web; web = null;
        if (previous == null) return;
        content.Children.Remove(previous);
        try { previous.Dispose(); }
        catch (Exception error) when (error is InvalidOperationException or System.Runtime.InteropServices.COMException)
        {
            // A crashed WebView process may already have released its controller.
        }
    }
    async Task Connect(bool startServer)
    {
        if (checking || shutdown.IsCancellationRequested) return;
        checking = true; generation++; rendererSlow = false;
        var token = shutdown.Token;
        try
        {
            DisposeView();
            Announce("Opening your workspace", "Checking the Oracle service on this PC…", true);
            string? version = await service.Probe(token);
            if (version == null && startServer && !token.IsCancellationRequested)
            {
                try { service.StartInstalled(); }
                catch (Exception ex) when (ex is InvalidOperationException or System.ComponentModel.Win32Exception or IOException)
                {
                    Announce("Oracle couldn’t start", "Check whether Oracle is already starting or another app is using port 8484. This window will connect when Oracle responds.", waitForService: true);
                    return;
                }
                Announce("Starting Oracle", "Waiting for the local service. You can use Native chat in the meantime.", true);
                using var wait = CancellationTokenSource.CreateLinkedTokenSource(token);
                wait.CancelAfter(TimeSpan.FromSeconds(25));
                while (version == null && !wait.IsCancellationRequested)
                {
                    await Task.Delay(400, token); version = await service.Probe(wait.Token);
                }
            }
            if (token.IsCancellationRequested) return;
            if (version == null)
            {
                if (service.Listening() == true)
                    Announce("Waiting for Oracle", $"Port {service.Port} is in use. We’ll reconnect when the Oracle service responds. If this continues, check which app is using that port.", waitForService: true);
                else if (service.CanStart())
                    Announce("Open your workspace", "Start Oracle on this PC to use your projects, models and saved chats. The service keeps running after you close this window.", offerStart: true, waitForService: true);
                else
                    Announce("Workspace is offline", $"Open the Oracle 3.x service (3.5 or newer) on this PC using port {service.Port}. This window will connect automatically. You can use Native chat separately.", waitForService: true);
                return;
            }
            Connection($"Local · {version}", Mint);
            options.ToolTip = $"Oracle {version}  ·  Workspace menu";
            using var opening = CancellationTokenSource.CreateLinkedTokenSource(token);
            opening.CancelAfter(TimeSpan.FromSeconds(20));
            await ShowWorkspace(opening.Token).WaitAsync(opening.Token);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (OperationCanceledException)
        {
            DisposeView();
            Announce("Workspace took too long", "Make sure the service is ready and try again. You can keep working in Native chat.");
        }
        catch (WebView2RuntimeNotFoundException)
        {
            DisposeView();
            Announce("WebView2 is missing", "Install or repair the Microsoft Edge WebView2 Runtime, then try again. Native chat works independently.");
        }
        catch (Exception error)
        {
            if (!token.IsCancellationRequested)
            {
                DisposeView();
                Announce("Couldn’t open the workspace",
                    $"Check the WebView2 Runtime, free disk space and local Oracle service, then retry. Native chat is still available. ({error.GetType().Name})");
            }
        }
        finally { checking = false; }
    }
    internal WebView2? TestSurface => web;
    internal bool Connected => ready;
    internal string ConnectionState => heading.Text;
    internal string ServiceStatus => connection.Text;
    internal bool MayPrompt(string? origin, string? source, CoreWebView2PermissionKind kind, bool initiated) =>
        service.Local(origin) && service.Page(source) &&
            (kind == CoreWebView2PermissionKind.Microphone || (kind == CoreWebView2PermissionKind.ClipboardRead && initiated));
    // Dialogs run outside the WebView callback. A reconnect or a renderer exit
    // can invalidate the original view while the user is making a choice.
    void Later(WebView2 view, Action action, CoreWebView2Deferral? deferral = null)
    {
        int expected = document;
        Dispatcher.InvokeAsync(() =>
        {
            try
            {
                using (deferral)
                {
                    if (view != web || !ready || expected != document || promptActive) return;
                    promptActive = true;
                    try { action(); } finally { promptActive = false; }
                }
            }
            catch (Exception e) when (e is InvalidOperationException or System.Runtime.InteropServices.COMException)
            {
                if (view == web) Announce("Workspace disconnected", "Try again to reopen the workspace.");
            }
        });
    }
    async Task WaitForRenderer(WebView2 view)
    {
        if (rendererSlow || !ready || view != web) return;
        rendererSlow = true;
        Connection("Waiting", Warning);
        status.ToolTip = "Workspace is busy. Wait or choose Reload workspace from the menu.";
        try
        {
            if (!service.Page(view.CoreWebView2.Source)) return;
            await view.CoreWebView2.ExecuteScriptAsync("1");
            if (view == web && ready)
            {
                rendererSlow = false;
                await RefreshConnection();
            }
        }
        catch (Exception e) when (e is InvalidOperationException or System.Runtime.InteropServices.COMException or OperationCanceledException)
        {
            if (view == web && ready) Announce("Workspace stopped responding", "Try again to reopen the workspace.");
        }
    }
    async Task ShowWorkspace(CancellationToken token)
    {
        var view = new WebView2
        {
            DefaultBackgroundColor = System.Drawing.Color.FromArgb(13, 15, 14),
            CreationProperties = new CoreWebView2CreationProperties
            {
                UserDataFolder = Path.Combine(profile, "WebView", service.Port.ToString()),
                IsInPrivateModeEnabled = true,
                AdditionalBrowserArguments = "--no-proxy-server"
            }
        };
        web = view;
        content.Children.Insert(0, view);
        await view.EnsureCoreWebView2Async();
        if (token.IsCancellationRequested || web != view) return;
        var browser = view.CoreWebView2;
        var firstNavigation = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        browser.Settings.AreHostObjectsAllowed = false;
        browser.Settings.IsWebMessageEnabled = false;
        if (!browser.Settings.UserAgent.Contains(" OracleParallelSearch/1", StringComparison.Ordinal))
            browser.Settings.UserAgent += " OracleParallelSearch/1";
        browser.Settings.IsPasswordAutosaveEnabled = false;
        browser.Settings.IsGeneralAutofillEnabled = false;
        browser.Settings.AreDevToolsEnabled = false;
        browser.Settings.IsStatusBarEnabled = false;
        browser.Settings.IsBuiltInErrorPageEnabled = false;
        browser.Settings.IsSwipeNavigationEnabled = false;
        browser.ContentLoading += (_, _) => { if (view == web) document++; };
        browser.LaunchingExternalUriScheme += (_, e) => e.Cancel = true;
        browser.NavigationStarting += (_, e) =>
        {
            if (service.Page(e.Uri) || service.Export(e.Uri)) return;
            e.Cancel = true;
            if (view == web && e.IsUserInitiated && !e.IsRedirected) ExternalLink(e.Uri);
        };
        browser.NewWindowRequested += (_, e) =>
        {
            e.Handled = true;
            if (view != web || !e.IsUserInitiated) return;
            string url = e.Uri;
            if (service.ParallelRequest(browser.Source, url, e.IsUserInitiated))
                Later(view, () => { if (IsActive) OpenParallelSearch(); });
            else if (service.Page(url)) Later(view, () => browser.Navigate(url));
            else ExternalLink(url);
        };
        browser.FrameNavigationStarting += (_, e) =>
        {
            if (e.Uri is not ("about:blank" or "about:srcdoc") && !service.Local(e.Uri)) e.Cancel = true;
        };
        browser.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All, CoreWebView2WebResourceRequestSourceKinds.All);
        browser.WebResourceRequested += (_, e) =>
        {
            var uri = e.Request.Uri;
            if (Uri.TryCreate(uri, UriKind.Absolute, out var u) && u.Scheme is "http" or "https" or "ws" or "wss" && !service.Local(uri))
                e.Response = browser.Environment.CreateWebResourceResponse(null, 403, "External resource blocked", "");
        };
        browser.PermissionRequested += (_, e) =>
        {
            e.SavesInProfile = false;
            e.State = CoreWebView2PermissionState.Deny;
            if (view != web || !ready || !MayPrompt(e.Uri, browser.Source, e.PermissionKind, e.IsUserInitiated)) return;
            var expected = document;
            Later(view, () =>
            {
                if (!IsActive || !service.Page(browser.Source)) return;
                string text = e.PermissionKind == CoreWebView2PermissionKind.Microphone ?
                    "Allow the local Oracle workspace to use your microphone for this voice request?" :
                    "Allow the local Oracle workspace to read the clipboard for this paste?";
                if (MessageBox.Show(this, text, "Oracle", MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) == MessageBoxResult.Yes
                    && view == web && ready && expected == document && service.Page(browser.Source)) e.State = CoreWebView2PermissionState.Allow;
            }, e.GetDeferral());
        };
        browser.DownloadStarting += (_, e) =>
        {
            e.Handled = true; e.Cancel = true;
            var expected = document;
            Later(view, () =>
            {
                try
                {
                    if (!service.Page(browser.Source) || !service.Export(e.DownloadOperation.Uri)) return;
                    string name = Path.GetFileName(e.ResultFilePath);
                    var dialog = new SaveFileDialog
                    {
                        Title = "Save file – Oracle",
                        FileName = name,
                        OverwritePrompt = true,
                        ValidateNames = true,
                        CheckPathExists = true,
                        AddExtension = false
                    };
                    if (dialog.ShowDialog(this) == true && web == view && ready && expected == document && service.Page(browser.Source))
                    {
                        e.ResultFilePath = dialog.FileName; e.Cancel = false;
                    }
                }
                catch (Exception error) when (error is ArgumentException or IOException or System.ComponentModel.Win32Exception) { }
            }, e.GetDeferral());
        };
        browser.DocumentTitleChanged += (_, _) =>
        {
            if (web != view) return;
            var text = browser.DocumentTitle ?? "";
            const string suffix = " – Oracle";
            caption.Text = text.EndsWith(suffix, StringComparison.Ordinal) ? text[..^suffix.Length] : "";
            // Keep the HWND title fixed so screen control can always identify and mask this window.
        };
        browser.ProcessFailed += (_, e) =>
        {
            if (web == view && e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessUnresponsive)
                Dispatcher.InvokeAsync(() => { _ = WaitForRenderer(view); });
            if (web == view && e.ProcessFailedKind is CoreWebView2ProcessFailedKind.BrowserProcessExited or CoreWebView2ProcessFailedKind.RenderProcessExited)
            {
                Announce("Workspace closed unexpectedly", "Retry to reconnect. Saved chats remain in the local service.");
                firstNavigation.TrySetResult();
            }
        };
        browser.NavigationCompleted += (_, e) =>
        {
            if (view != web) return;
            if (!e.IsSuccess || e.HttpStatusCode >= 400)
            {
                if (e.WebErrorStatus != CoreWebView2WebErrorStatus.OperationCanceled)
                {
                    Announce("Can’t reach Oracle", "Check the server and try again, or open Native chat.");
                    firstNavigation.TrySetResult();
                }
                return;
            }
            if (!service.Page(browser.Source))
            {
                Announce("Unexpected workspace page", "Try again to reconnect to Oracle.");
                firstNavigation.TrySetResult();
                return;
            }
            ready = true;
            fallback.Visibility = Visibility.Collapsed;
            view.Visibility = Visibility.Visible;
            view.Focus();
            if (queued != "") { var page = queued; queued = ""; OpenPage(page); }
            firstNavigation.TrySetResult();
        };
        // The desktop view starts with Monitor expanded. Never change server preferences.
        await browser.AddScriptToExecuteOnDocumentCreatedAsync(
            "if (window === top && location.origin === '" + service.Root.GetLeftPart(UriPartial.Authority) + "' && ['/', '/index.html'].includes(location.pathname)) {" +
            "try { if (!sessionStorage.getItem('desktop.sidebar')) {localStorage.setItem('oracle.monitor','open');" +
            "sessionStorage.setItem('desktop.sidebar','1');} } catch {} }");
        if (web != view || token.IsCancellationRequested) return;
        browser.Navigate(service.Start.AbsoluteUri);
        await firstNavigation.Task.WaitAsync(token);
    }
    void ExternalLink(string url)
    {
        if (web == null || !OracleService.External(url)) return;
        var uri = new Uri(url);
        var view = web; var expected = document;
        Later(view, () =>
        {
            if (!IsActive || !service.Page(view.CoreWebView2.Source) || MessageBox.Show(this, $"Open {uri.IdnHost} in your default browser?", "Oracle",
                MessageBoxButton.YesNo, MessageBoxImage.Question, MessageBoxResult.No) != MessageBoxResult.Yes ||
                web != view || !ready || expected != document || !service.Page(view.CoreWebView2.Source)) return;
            try { Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true })?.Dispose(); }
            catch (Exception) { MessageBox.Show(this, "The browser could not open this link.", "Oracle"); }
        });
    }
}
