using System.IO;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Imaging;

namespace OracleWindows;

public partial class App
{
    // An installation check must never activate a window, signal an existing instance,
    // or open the user's profile. WinExe callers receive only the result code.
    async void CheckInstallation(bool library)
    {
        DirectoryInfo? temporary = null;
        MainWindow? window = null;
        int result = 1;
        try
        {
            temporary = Directory.CreateTempSubdirectory("oracle-install-");
            window = new MainWindow(new Workspace(temporary.FullName));
            result = await window.InspectInstallation(library);
        }
        catch { result = 1; }
        finally
        {
            try
            {
                window?.Close();
                temporary?.Delete();
            }
            catch { result = 1; }
            Shutdown(result);
        }
    }
}

public partial class MainWindow
{
    internal async Task<int> InspectInstallation(bool library)
    {
        if (Application.Current is not App { Inspecting: true } || IsLoaded || IsVisible) return 1;
        await LoadWorkspace(inspection: true);
        if (!loaded || !UsingService || CurrentScope != HistoryScope.Chats || Draft.IsReadOnly) return 1;
        bool Render(int width, int height)
        {
            if (IsVisible || IsLoaded || IsActive || new WindowInteropHelper(this).Handle != IntPtr.Zero) return false;
            Surface.Measure(new Size(width, height));
            Surface.Arrange(new Rect(0, 0, width, height));
            Surface.UpdateLayout();
            var screen = new RenderTargetBitmap(width, height, 96, 96, PixelFormats.Pbgra32);
            screen.Render(Surface);
            return Surface.ActualWidth == width && Surface.ActualHeight == height && !IsActive;
        }

        if (!Render(1280, 720) || Draft.ActualWidth < 100 || Send.ActualWidth < 30) return 1;
        if (VersionHelp.Content as string != App.Build || !VersionHelp.IsEnabled ||
            VersionHelp.ActualWidth < 40 || VersionHelp.ActualHeight < 28) return 1;
        var menu = ComposerCommands();
        if (!menu.Items.OfType<System.Windows.Controls.MenuItem>().Any(i => i.Header as string == "Speed…" && i.IsEnabled))
            return 1;
        var picker = new SpeedSheet(this, null, SpeedMode.Standard, SpeedMode.Standard, null);
        if (picker.Content is not FrameworkElement panel) return 1;
        var viewport = new Size(530, 640);
        panel.Measure(viewport);
        panel.Arrange(new Rect(viewport));
        panel.UpdateLayout();
        if (picker.IsActive || picker.IsVisible || panel.ActualHeight < 400) return 1;
        picker.Close();
        if (!menu.Items.OfType<System.Windows.Controls.MenuItem>()
            .Any(i => i.Header as string == "Check screen control…" && i.IsEnabled)) return 1;
        // Exercise the installed review UI with no identifiers, service or executable command.
        var request = new ToolApproval("", "", "", "", "code", "run_python", "", "", "", false);
        var review = new ToolReviewSheet(this, request);
        try
        {
            if (review.Content is not FrameworkElement view) return 1;
            var compact = new Size(488, 560);
            view.Measure(compact);
            view.Arrange(new Rect(compact));
            view.UpdateLayout();
            if (review.IsActive || review.IsVisible || view.ActualWidth != compact.Width ||
                review.TryDecide(true) || review.Decision != null || review.AllowReply) return 1;
            review.Invalidate();
            if (review.TryDecide(false)) return 1;
        }
        finally { review.Close(); }
        if (library)
        {
            // Only read the active loopback service. No login, service startup, or mutation.
            if (await service.Probe(lifetime.Token) == null) return 3;
            await RefreshIndex(quiet: true);
            if (!connected || !chatsAvailable || !projectsAvailable || toolsState == null) return 3;
            if (History.Items.OfType<HistoryRow>().Any(row => row.Chat.ProjectId != "")) return 1;
        }
        ShowProjects(projects.FirstOrDefault()?.Id ?? "");
        if (!Render(1366, 768) || Pages.Content is not ProjectPage) return 1;
        Back();
        return Render(3440, 1440) && Pages.Content == null && Draft.ActualWidth >= 100 ? 0 : 1;
    }
}
