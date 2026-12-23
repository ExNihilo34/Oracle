using System.IO;
using System.Windows;
using System.Runtime.InteropServices;
[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("OracleLayoutTests")]
[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("OracleHostCheck")]
namespace OracleWindows;

public partial class App : Application
{
    internal bool LayoutOnly { get; init; }
    Workbench? full;
    MainWindow? direct;
    Mutex? gate;
    readonly List<(EventWaitHandle Signal, RegisteredWaitHandle Wait)> listeners = [];
    int port = OracleService.DefaultPort;
    string profile = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Oracle-Windows-v4");
    string legacy = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Oracle-Windows-v1");
    protected override void OnStartup(StartupEventArgs e)
    {
        // The isolated harness pumps dispatcher events for real model replies.
        // It must never acquire the desktop gate or open the user's profile.
        if (LayoutOnly) return;
        base.OnStartup(e);
        if (!LaunchOptions.TryParse(e.Args, out var launch))
        {
            MessageBox.Show("Choose --direct or --workspace and an optional --port from 1024 to 65535.", "Oracle");
            Shutdown(2); return;
        }
        port = launch.Port;
        if (port != OracleService.DefaultPort)
        {
            profile = Path.Combine(profile, "Ports", port.ToString());
            legacy = Path.Combine(legacy, "Ports", port.ToString());
        }
        // Each client generation owns its profile. The previous one is always read-only.
        string instance = @"Local\OracleWindows40-" + port;
        gate = new Mutex(false, instance, out var first);
        if (!first)
        {
            using var wake = new EventWaitHandle(false, EventResetMode.AutoReset, instance + (launch.Workspace ? "-show" : "-direct"));
            wake.Set();
            Shutdown(); return;
        }
        void Listen(string suffix, Action show)
        {
            var signal = new EventWaitHandle(false, EventResetMode.AutoReset, instance + suffix);
            listeners.Add((signal, ThreadPool.RegisterWaitForSingleObject(signal, (_, _) => Dispatcher.InvokeAsync(show), null, Timeout.Infinite, false)));
        }
        Listen("-show", () => ShowWorkbench());
        Listen("-direct", ShowDirect);
        EventManager.RegisterClassHandler(typeof(Window), Window.LoadedEvent, new RoutedEventHandler((sender, args) =>
        {
            if (sender is not Window window || window != args.OriginalSource) return;
            if (SystemParameters.HighContrast) return;
            var handle = new System.Windows.Interop.WindowInteropHelper(window).Handle;
            int dark = 1;
            DwmSetWindowAttribute(handle, 20, ref dark, sizeof(int));
            if (OperatingSystem.IsWindowsVersionAtLeast(10, 0, 22000))
            {
                // DWM caption and border colours are COLORREF values (BGR).
                int caption = 0x130F09, edge = 0x382D21;
                DwmSetWindowAttribute(handle, 35, ref caption, sizeof(int));
                DwmSetWindowAttribute(handle, 34, ref edge, sizeof(int));
            }
        }));
        OracleWindows.MainWindow.ShowFull = () => ShowWorkbench();
        OracleWindows.MainWindow.ShowPage = ShowWorkbench;
        if (launch.Workspace) ShowWorkbench(); else ShowDirect();
    }
    static void Bring(Window win)
    {
        if (!win.IsVisible) win.Show();
        if (win.WindowState == WindowState.Minimized) win.WindowState = WindowState.Normal;
        win.Activate();
    }
    void ShowWorkbench(string page = "")
    {
        if (full == null)
        {
            full = new Workbench(new OracleService(port), profile, ShowDirect);
            full.Closed += (_, _) => full = null;
        }
        if (page.Length != 0) full.OpenPage(page);
        Bring(full);
    }
    void ShowDirect()
    {
        try
        {
            if (direct == null)
            {
                direct = new MainWindow(new Workspace(Path.Combine(profile, "Direct"), Path.Combine(legacy, "Direct")), port);
                direct.Closed += (_, _) => direct = null;
            }
            Bring(direct);
        }
        catch (Exception error)
        {
            direct = null;
            MessageBox.Show("Could not open native chat. Check that local storage is available. (" + error.GetType().Name + ")", "Oracle");
            if (full == null) Shutdown(1);
        }
    }
    protected override void OnExit(ExitEventArgs e)
    {
        foreach (var (signal, wait) in listeners) { wait.Unregister(null); signal.Dispose(); }
        gate?.Dispose(); base.OnExit(e);
    }
    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(nint hwnd, int attr, ref int value, int size);
}
