using System.IO;
using System.Windows;
using System.Runtime.InteropServices;
[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("OracleLayoutTests")]

namespace OracleWindows;

public partial class App : Application
{
    internal bool LayoutOnly { get; init; }
    internal bool Inspecting { get; private set; }
    internal bool Crashing { get; private set; }
    internal InstalledWindows? NextVersion { get; set; }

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
        if (e.Args is ["--check"] or ["--check-library"])
        {
            Inspecting = true;
            ShutdownMode = ShutdownMode.OnExplicitShutdown;
            CheckInstallation(e.Args[0] == "--check-library");
            return;
        }
        if (e.Args.Any(a => a is "--check" or "--check-library")) { Shutdown(2); return; }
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
        // This name identifies the shared profile, not the build. Keep it stable
        // across upgrades so two releases don't edit the same profile at once.
        string instance = @"Local\OracleUnified42-" + port;
        gate = new Mutex(false, instance, out var first);
        if (!first)
        {
            // Do not keep the profile locked if the other instance exits during this notice.
            gate.Dispose();
            gate = null;
            if (!TryWake(instance, launch.Workspace))
            {
                ShutdownMode = ShutdownMode.OnExplicitShutdown;
                new UpgradeNotice().ShowDialog();
            }
            Shutdown(); return;
        }
        DispatcherUnhandledException += (_, failure) =>
        {
            if (Crashing) return;
            Crashing = true;
            failure.Handled = true;
            try { direct?.SaveCrashRecovery(); } catch { }
            try { WriteFailureReport(profile, failure.Exception); } catch { }
            MessageBox.Show("Oracle hit an unexpected problem and needs to close. Reopen it to check your saved drafts.",
                "Oracle", MessageBoxButton.OK, MessageBoxImage.Warning);
            Shutdown(1);
        };
        void Listen(string suffix, Action show)
        {
            var signal = new EventWaitHandle(false, EventResetMode.AutoReset, instance + suffix);
            listeners.Add((signal, ThreadPool.RegisterWaitForSingleObject(signal, (_, _) => Dispatcher.InvokeAsync(show), null, Timeout.Infinite, false)));
        }
        Listen(VersionSignal(true), ShowModelTools);
        Listen(VersionSignal(false), ShowDirect);
        // Older launchers still use these unversioned names.
        Listen("-show", () => ShowModelTools());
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


        if (launch.Workspace) ShowModelTools(); else ShowDirect();
    }
    public static string Build => typeof(App).Assembly.GetName().Version!.ToString(3);
    internal static string VersionSignal(bool tools) => "-v" + Build + (tools ? "-show" : "-direct");

    internal static bool TryWake(string instance, bool tools)
    {
        // A second launch may race the first process's event registration.
        // Never create a phantom event or activate an unverified older build.
        for (int attempt = 0; attempt < 6; attempt++)
        {
            if (attempt != 0) Thread.Sleep(50);
            if (!EventWaitHandle.TryOpenExisting(instance + VersionSignal(tools), out var wake)) continue;
            using (wake) return wake.Set();
        }
        return false;
    }

    static void Bring(Window win)
    {
        if (!win.IsVisible) win.Show();
        if (win.WindowState == WindowState.Minimized) win.WindowState = WindowState.Normal;
        win.Activate();
    }
    void ShowModelTools() { ShowDirect(); direct?.Navigate("tools"); }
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
            MessageBox.Show("Could not open Oracle. Check that local storage is available. (" + error.GetType().Name + ")", "Oracle");
            Shutdown(1);
        }
    }
    internal static void WriteFailureReport(string directory, Exception error)
    {
        // Never log exception messages, arguments, stack traces or conversation content.
        string category = error switch
        {
            IOException => "storage", UnauthorizedAccessException => "access",
            System.Net.Http.HttpRequestException => "network", _ => "application"
        };
        var target = Path.Combine(directory, "last-error.log");
        if (!Directory.Exists(directory) || File.GetAttributes(directory).HasFlag(FileAttributes.ReparsePoint) ||
            File.Exists(target) && File.GetAttributes(target).HasFlag(FileAttributes.ReparsePoint)) return;
        string tmp = target + "." + Guid.NewGuid().ToString("N");
        try
        {
            File.WriteAllText(tmp, $"{DateTimeOffset.UtcNow:O}  Oracle {Build}  {category}");
            File.Move(tmp, target, true);
        }
        finally { if (File.Exists(tmp)) File.Delete(tmp); }
    }
    protected override void OnExit(ExitEventArgs e)
    {
        foreach (var (signal, wait) in listeners) { wait.Unregister(null); signal.Dispose(); }
        gate?.Dispose(); base.OnExit(e);
        if (!Crashing && NextVersion is { } next && e.ApplicationExitCode == 0)
        {
            try
            {
                WindowsUpdates.Verify(next);
                var start = new System.Diagnostics.ProcessStartInfo(next.Executable)
                { WorkingDirectory = next.Directory, UseShellExecute = false };
                if (port != OracleService.DefaultPort)
                {
                    start.ArgumentList.Add("--port"); start.ArgumentList.Add(port.ToString());
                }
                using var started = System.Diagnostics.Process.Start(start) ?? throw new IOException();
                OracleShortcuts.Follow(Environment.ProcessPath, next.Executable);
            }
            catch { MessageBox.Show("Oracle couldn’t verify or start that version. Reopen your previous copy.", "Oracle"); }
        }
    }
    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(nint hwnd, int attr, ref int value, int size);
}
