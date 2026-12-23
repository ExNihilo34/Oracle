using System.IO;
using System.Windows;
using System.Runtime.InteropServices;
[assembly: System.Runtime.CompilerServices.InternalsVisibleTo("OraclePreviewLayout")]

namespace OracleWindows;
public partial class App : Application
{
    Mutex? gate;
    internal bool LayoutOnly { get; init; }
    protected override void OnStartup(StartupEventArgs e)
    {
        if(LayoutOnly)throw new InvalidOperationException("The layout fixture cannot run startup.");
        base.OnStartup(e);
        gate=new Mutex(true,@"Local\OracleWindowsPreview1",out var first);
        if(!first){MessageBox.Show("Oracle Windows preview is already open.");Shutdown();return;}
        EventManager.RegisterClassHandler(typeof(Window),Window.LoadedEvent,new RoutedEventHandler((sender,args)=>{
            var window=(Window)sender;
            if(window!=args.OriginalSource)return;
            int dark=1;
            DwmSetWindowAttribute(new System.Windows.Interop.WindowInteropHelper(window).Handle,20,ref dark,sizeof(int));
        }));
        var root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Oracle-Windows-Preview-v1");
        try{new MainWindow(new Workspace(root)).Show();}
        catch(Exception ex){MessageBox.Show("Could not open Oracle Windows. Check the app files and local storage. ("+ex.GetType().Name+")");Shutdown();}
    }
    protected override void OnExit(ExitEventArgs e){gate?.Dispose();base.OnExit(e);}
    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(nint hwnd,int attr,ref int value,int size);
}
