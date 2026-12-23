using System.IO;
using System.Windows;
using System.Runtime.InteropServices;
[assembly:System.Runtime.CompilerServices.InternalsVisibleTo("OraclePreviewLayout")]
[assembly:System.Runtime.CompilerServices.InternalsVisibleTo("OracleHostCheck")]
namespace OracleWindows;
public partial class App : Application
{
    internal bool LayoutOnly { get; init; }
    Workbench? full;
    MainWindow? direct;
    Mutex? gate;
    EventWaitHandle? wake;
    RegisteredWaitHandle? waiting;
    int port=OracleService.DefaultPort;
    readonly string profile=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Oracle-Windows-v1");
    protected override void OnStartup(StartupEventArgs e)
    {
        if(LayoutOnly)throw new InvalidOperationException("Layout tests cannot start Oracle.");
        base.OnStartup(e);
        if(e.Args.Length==2 && e.Args[0]=="--port"){
            if(!int.TryParse(e.Args[1],out port)||port is <1024 or >65535){
                MessageBox.Show("Choose a local Oracle port between 1024 and 65535.");Shutdown();return;
            }
        }
        string instance=@"Local\OracleWindows10-"+port;
        gate=new Mutex(false,instance,out var first);
        wake=new EventWaitHandle(false,EventResetMode.AutoReset,instance+"-show");
        if(!first){wake.Set();Shutdown();return;}
        waiting=ThreadPool.RegisterWaitForSingleObject(wake,(_,_)=>Dispatcher.InvokeAsync(()=>ShowWorkbench()),null,Timeout.Infinite,false);
        EventManager.RegisterClassHandler(typeof(Window),Window.LoadedEvent,new RoutedEventHandler((sender,args)=>{
            if(sender is not Window window || window!=args.OriginalSource)return;
            int dark=1;
            DwmSetWindowAttribute(new System.Windows.Interop.WindowInteropHelper(window).Handle,20,ref dark,sizeof(int));
        }));
        OracleWindows.MainWindow.ShowFull=()=>ShowWorkbench();
        OracleWindows.MainWindow.ShowPage=ShowWorkbench;
        if(e.Args.Contains("--direct"))ShowDirect();else ShowWorkbench();
    }
    static void Bring(Window win){
        if(!win.IsVisible)win.Show();
        if(win.WindowState==WindowState.Minimized)win.WindowState=WindowState.Normal;
        win.Activate();
    }
    void ShowWorkbench(string page=""){
        if(full==null){
            full=new Workbench(new OracleService(port),profile,ShowDirect);
            full.Closed+=(_,_)=>full=null;
        }
        if(page.Length!=0)full.OpenPage(page);
        Bring(full);
    }
    void ShowDirect(){
        try{
            if(direct==null){
                direct=new MainWindow(new Workspace(Path.Combine(profile,"Direct")));
                direct.Closed+=(_,_)=>direct=null;
            }
            Bring(direct);
        }catch(Exception error){
            direct=null;
            MessageBox.Show("Could not open Direct chat. Check that local storage is available. ("+error.GetType().Name+")","Oracle");
            if(full==null)Shutdown(1);
        }
    }
    protected override void OnExit(ExitEventArgs e){
        waiting?.Unregister(null);wake?.Dispose();gate?.Dispose();base.OnExit(e);
    }
    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(nint hwnd,int attr,ref int value,int size);
}
