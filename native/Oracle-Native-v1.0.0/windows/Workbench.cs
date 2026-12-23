using System.Diagnostics;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Automation;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Shell;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;
using Microsoft.Win32;

namespace OracleWindows;

/// <summary>The local service owns the workspace. No native objects are exposed to page scripts.</summary>
internal sealed class Workbench : Window
{
    readonly OracleService service;
    readonly string profile;
    readonly Action openDirect;
    readonly Grid content=new();
    readonly TextBlock heading=new(){FontSize=21,FontWeight=FontWeights.SemiBold,TextAlignment=TextAlignment.Center};
    readonly TextBlock detail=new(){TextWrapping=TextWrapping.Wrap,TextAlignment=TextAlignment.Center,
        Margin=new Thickness(8,12,8,24),Foreground=ColorOf("#adb5b0"),FontSize=14,LineHeight=22};
    readonly TextBlock caption=new(){Text="Oracle",VerticalAlignment=VerticalAlignment.Center,
        TextTrimming=TextTrimming.CharacterEllipsis,FontSize=12,Margin=new Thickness(12,0,12,0)};
    readonly StackPanel fallback=new(){MaxWidth=480,HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Center};
    readonly CancellationTokenSource shutdown=new();
    readonly Button retry,start;
    readonly Button options;
    WebView2? web;
    bool checking,ready;
    string queued="";
    static SolidColorBrush ColorOf(string value)=>new((Color)ColorConverter.ConvertFromString(value));
    public Workbench(OracleService service,string profile,Action direct)
    {
        this.service=service;this.profile=profile;openDirect=direct;
        Title="Oracle";
        Width=Math.Min(1380,SystemParameters.WorkArea.Width*.92);
        Height=Math.Min(920,SystemParameters.WorkArea.Height*.94);
        MinWidth=640;MinHeight=480;
        WindowStartupLocation=WindowStartupLocation.CenterScreen;
        Background=ColorOf("#0d0f0e");Foreground=ColorOf("#e7e9e8");FontFamily=new FontFamily("Segoe UI");
        Icon=new System.Windows.Media.Imaging.BitmapImage(new Uri($"pack://application:,,,/{typeof(Workbench).Assembly.GetName().Name};component/assets/Oracle.png"));
        WindowChrome.SetWindowChrome(this,new WindowChrome{CaptionHeight=34,ResizeBorderThickness=new Thickness(5),
            GlassFrameThickness=new Thickness(0),CornerRadius=new CornerRadius(0),UseAeroCaptionButtons=false});
        var surface=new DockPanel();
        Content=surface;
        StateChanged+=(_,_)=>surface.Margin=WindowState==WindowState.Maximized?new Thickness(7):new Thickness(0);
        var bar=new DockPanel{Background=ColorOf("#161716"),Height=35};
        DockPanel.SetDock(bar,Dock.Top);surface.Children.Add(bar);
        var icon=new Image{Source=Icon,Width=17,Height=17,Margin=new Thickness(9,0,1,0)};
        DockPanel.SetDock(icon,Dock.Left);bar.Children.Add(icon);
        var controls=new StackPanel{Orientation=Orientation.Horizontal};
        WindowChrome.SetIsHitTestVisibleInChrome(controls,true);
        DockPanel.SetDock(controls,Dock.Right);bar.Children.Add(controls);
        options=ButtonFor("Workspace  ▾",ShowMenu);
        options.ToolTip="Go to a workspace section or open Direct chat";
        options.ContextMenu=WorkspaceMenu();
        controls.Children.Add(options);
        var directChat=ButtonFor("Direct chat",openDirect);
        directChat.ToolTip="Open a separate local chat with llama.cpp or Oracle Java";
        directChat.Foreground=ColorOf("#68d7a3");
        controls.Children.Add(directChat);
        controls.Children.Add(CaptionButton("\uE921","Minimize",()=>SystemCommands.MinimizeWindow(this)));
        var size=CaptionButton("\uE922","Maximize or restore",()=>{
            if(WindowState==WindowState.Maximized)SystemCommands.RestoreWindow(this);else SystemCommands.MaximizeWindow(this);
        });
        StateChanged+=(_,_)=>size.Content=WindowState==WindowState.Maximized?"\uE923":"\uE922";
        controls.Children.Add(size);
        controls.Children.Add(CaptionButton("\uE8BB","Close",Close));
        bar.Children.Add(caption);surface.Children.Add(content);
        content.Children.Add(fallback);
        fallback.Children.Add(new Image{Source=Icon,Width=68,Height=68,Margin=new Thickness(0,0,0,22)});
        fallback.Children.Add(heading);fallback.Children.Add(detail);
        var row=new WrapPanel{HorizontalAlignment=HorizontalAlignment.Center};
        fallback.Children.Add(row);
        start=ButtonFor("Start Oracle",()=>_=Connect(true));
        retry=ButtonFor("Try again",()=>_=Connect(false));
        foreach(var action in new[]{start,retry,ButtonFor("Direct chat",openDirect)}){
            action.Margin=new Thickness(4);action.MinHeight=38;action.Background=ColorOf("#173a2b");
            action.Foreground=ColorOf("#c9f8e0");row.Children.Add(action);
        }
        Loaded+=(_,_)=>_=Connect(false);
        Closed+=(_,_)=>{shutdown.Cancel();DisposeView();shutdown.Dispose();};
        PreviewKeyDown+=(_,args)=>{
            if(args.Key==Key.F6 && Keyboard.Modifiers==ModifierKeys.None){ShowMenu();args.Handled=true;}
            else if(args.Key==Key.D && Keyboard.Modifiers==(ModifierKeys.Control|ModifierKeys.Shift)){
                openDirect();args.Handled=true;
            }
        };
    }
    Button ButtonFor(string label,Action action){
        var button=new Button{Content=label,FontFamily=FontFamily,FontSize=12,Background=Brushes.Transparent,
            Foreground=Foreground,Height=30,Padding=new Thickness(12,2,12,2),BorderThickness=new Thickness(0)};
        button.Click+=(_,_)=>action();
        return button;
    }
    Button CaptionButton(string glyph,string label,Action action){
        var button=ButtonFor(glyph,action);
        button.ToolTip=label;button.FontFamily=new FontFamily("Segoe MDL2 Assets");
        button.FontSize=11;button.Width=45;
        AutomationProperties.SetName(button,label);
        return button;
    }
    ContextMenu WorkspaceMenu(){
        var menu=new ContextMenu{Background=ColorOf("#191d1b"),Foreground=ColorOf("#e7e9e8"),FontFamily=FontFamily,
            BorderBrush=ColorOf("#393e3b"),Padding=new Thickness(4),MinWidth=210};
        void Item(string label,Action action){
            var item=new MenuItem{Header=label,Padding=new Thickness(9,6,18,6)};
            item.Click+=(_,_)=>action();menu.Items.Add(item);
        }
        foreach(var (label,page) in new[]{("New chat","new"),("Projects","projects"),("Show monitor","monitor"),
            ("Models","models"),("Get models","downloads"),("Machines","machines"),("Council","council"),
            ("Voice","voice"),("Tools","tools"),("Devices","devices"),("Appearance","appearance"),("Settings","settings")})
            Item(label,()=>OpenPage(page));
        menu.Items.Add(new Separator());
        Item("Direct chat",openDirect);
        Item("Reconnect…",()=>{
            if(!ready || MessageBox.Show(this,"Reload the workspace? Save any unsent text first.","Oracle",
                MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes)_=Connect(false);
        });
        Item("About Oracle",()=>MessageBox.Show(this,
            $"Oracle for Windows 1.0.0\nWorkspace on 127.0.0.1, port {service.Port}\n\nDirect chat has its own local history. It can use Oracle Java or an installed model independently.",
            "Oracle",MessageBoxButton.OK,MessageBoxImage.Information));
        return menu;
    }
    void ShowMenu(){
        var menu=options.ContextMenu!;
        menu.PlacementTarget=options;menu.Placement=System.Windows.Controls.Primitives.PlacementMode.Bottom;menu.IsOpen=true;
    }
    internal void OpenPage(string page){
        if(!ready || web?.CoreWebView2 is not { } browser){
            queued=page;if(IsLoaded && !checking)_=Connect(false);return;
        }
        if(!service.Local(browser.Source))return;
        if(page=="monitor"){
            _=browser.ExecuteScriptAsync("if(document.querySelector('#app.sidebar-collapsed'))document.querySelector('[aria-label=\"Open sidebar\"]')?.click();"+
                "document.querySelector('.monitor-nav[aria-expanded=false]')?.click()");
        }else if(OracleService.Section(page) is string target){
            // Routes come only from the fixed native menu. Keep the current document and any active reply.
            _=browser.ExecuteScriptAsync("location.hash='"+target+"'");
        }
    }
    void Announce(string title,string text,bool loading=false){
        ready=false;heading.Text=title;detail.Text=text;
        fallback.Visibility=Visibility.Visible;
        retry.Visibility=loading?Visibility.Collapsed:Visibility.Visible;
        start.Visibility=!loading && service.Port==8484 && OracleService.Installed()!=null ?
            Visibility.Visible:Visibility.Collapsed;
        if(web!=null)web.Visibility=Visibility.Hidden;
    }
    void DisposeView(){
        var previous=web;web=null;
        if(previous==null)return;
        content.Children.Remove(previous);previous.Dispose();
    }
    async Task Connect(bool startServer)
    {
        if(checking || shutdown.IsCancellationRequested)return;
        checking=true;
        var token=shutdown.Token;
        try{
            DisposeView();
            Announce("Opening Oracle","Looking for the local workspace…",true);
            string? version=await service.Probe(token);
            if(version==null && startServer && !token.IsCancellationRequested){
                service.StartInstalled();
                Announce("Starting Oracle","Waiting for the local service…",true);
                for(int i=0;i<30 && version==null;i++){
                    await Task.Delay(650,token);version=await service.Probe(token);
                }
            }
            if(token.IsCancellationRequested)return;
            if(version==null){
                Announce("Connect to Oracle",$"Start Oracle 3.5 or later on this PC, then try again on port {service.Port}. You can also use Direct chat with a local model or Oracle Java.");
                return;
            }
            caption.Text="Oracle";
            options.ToolTip=$"Oracle {version}  ·  Workspace menu";
            await ShowWorkspace(token);
        }catch(OperationCanceledException)when(token.IsCancellationRequested){}
        catch(Exception error){
            if(!token.IsCancellationRequested){
                Announce("Couldn’t open the workspace",
                    $"Check the WebView2 Runtime, free disk space and local Oracle service, then retry. Direct chat is still available. ({error.GetType().Name})");
            }
        }finally{checking=false;}
    }
    internal WebView2? TestSurface => web;
    internal bool Connected => ready;
    internal string ConnectionState => heading.Text;
    async Task ShowWorkspace(CancellationToken token){
        var view=new WebView2{
            DefaultBackgroundColor=System.Drawing.Color.FromArgb(13,15,14),
            CreationProperties=new CoreWebView2CreationProperties {
                UserDataFolder=Path.Combine(profile,"WebView",service.Port.ToString()),
                IsInPrivateModeEnabled=true, AdditionalBrowserArguments="--no-proxy-server"
            }
        };
        web=view;
        content.Children.Insert(0,view);
        await view.EnsureCoreWebView2Async();
        if(token.IsCancellationRequested || web!=view)return;
        var browser=view.CoreWebView2;
        browser.Settings.AreHostObjectsAllowed=false;
        browser.Settings.IsWebMessageEnabled=false;
        browser.Settings.IsPasswordAutosaveEnabled=false;
        browser.Settings.IsGeneralAutofillEnabled=false;
        browser.Settings.AreDevToolsEnabled=false;
        browser.Settings.IsStatusBarEnabled=false;
        browser.Settings.IsBuiltInErrorPageEnabled=false;
        browser.Settings.IsSwipeNavigationEnabled=false;
        browser.LaunchingExternalUriScheme+=(_,e)=>e.Cancel=true;
        browser.NavigationStarting+=(_,e)=>{
            if(service.Page(e.Uri) || service.Export(e.Uri))return;
            e.Cancel=true;
            if(e.IsUserInitiated && !e.IsRedirected)ExternalLink(e.Uri);
        };
        browser.NewWindowRequested+=(_,e)=>{
            e.Handled=true;
            if(!e.IsUserInitiated)return;
            string url=e.Uri;
            if(service.Page(url))Dispatcher.InvokeAsync(()=>{if(view==web)browser.Navigate(url);});
            else ExternalLink(url);
        };
        browser.FrameNavigationStarting+=(_,e)=>{
            if(e.Uri is not ("about:blank" or "about:srcdoc") && !service.Local(e.Uri))e.Cancel=true;
        };
        browser.AddWebResourceRequestedFilter("*",CoreWebView2WebResourceContext.All);
        browser.WebResourceRequested+=(_,e)=>{
            var uri=e.Request.Uri;
            if(Uri.TryCreate(uri,UriKind.Absolute,out var u) && u.Scheme is "http" or "https" && !service.Local(uri))
                e.Response=browser.Environment.CreateWebResourceResponse(null,403,"External resource blocked","");
        };
        browser.PermissionRequested+=(_,e)=>{
            e.SavesInProfile=false;
            e.State=CoreWebView2PermissionState.Deny;
            if(!service.Local(e.Uri) || !service.Local(browser.Source))return;
            if(e.PermissionKind!=CoreWebView2PermissionKind.Microphone &&
               e.PermissionKind!=CoreWebView2PermissionKind.ClipboardRead)return;
            var deferral=e.GetDeferral();
            Dispatcher.InvokeAsync(()=>{
                try{
                    if(view!=web || !IsActive || !service.Local(browser.Source))return;
                    string text=e.PermissionKind==CoreWebView2PermissionKind.Microphone ?
                        "Allow the local Oracle workspace to use your microphone for this voice request?" :
                        "Allow the local Oracle workspace to read the clipboard for this paste?";
                    if(MessageBox.Show(this,text,"Oracle",MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)==MessageBoxResult.Yes)
                        e.State=CoreWebView2PermissionState.Allow;
                }finally{deferral.Complete();}
            });
        };
        browser.DownloadStarting+=(_,e)=>{
            var deferral=e.GetDeferral();
            e.Handled=true;
            Dispatcher.InvokeAsync(()=>{
                try{
                    if(web!=view || !service.Page(browser.Source) || !service.Export(e.DownloadOperation.Uri)){e.Cancel=true;return;}
                    string name=Path.GetFileName(e.ResultFilePath);
                    var dialog=new SaveFileDialog{Title="Save from Oracle",FileName=name,
                        OverwritePrompt=true,ValidateNames=true,CheckPathExists=true,AddExtension=false};
                    if(dialog.ShowDialog(this)==true)e.ResultFilePath=dialog.FileName;
                    else e.Cancel=true;
                }catch(Exception){e.Cancel=true;}
                finally{deferral.Complete();}
            });
        };
        browser.DocumentTitleChanged+=(_,_)=>{
            if(web!=view)return;
            var text=browser.DocumentTitle;
            caption.Text=string.IsNullOrEmpty(text)?"Oracle":text;
            Title=text.EndsWith(" – Oracle",StringComparison.Ordinal)?text:"Oracle";
        };
        browser.ProcessFailed+=(_,e)=>{
            if(web==view && e.ProcessFailedKind is CoreWebView2ProcessFailedKind.BrowserProcessExited or CoreWebView2ProcessFailedKind.RenderProcessExited)
                Announce("Workspace closed unexpectedly","Retry to reconnect. Saved chats remain in the local service.");
        };
        browser.NavigationCompleted+=(_,e)=>{
            if(view!=web)return;
            if(!e.IsSuccess || e.HttpStatusCode>=400){
                if(e.WebErrorStatus!=CoreWebView2WebErrorStatus.OperationCanceled)
                    Announce("Can’t reach Oracle","Check the server and try again, or open Direct chat.");
                return;
            }
            if(!service.Page(browser.Source))return;
            ready=true;
            fallback.Visibility=Visibility.Collapsed;
            view.Visibility=Visibility.Visible;
            view.Focus();
            if(queued!=""){var page=queued;queued="";OpenPage(page);}
        };
        // The desktop view starts with Monitor expanded. Never change server preferences.
        await browser.AddScriptToExecuteOnDocumentCreatedAsync(
            "if (window === top && location.origin === '"+service.Root.GetLeftPart(UriPartial.Authority)+"') {"+
            "try { if (!sessionStorage.getItem('desktop.sidebar')) {localStorage.setItem('oracle.monitor','open');"+
            "sessionStorage.setItem('desktop.sidebar','1');} } catch {} }");
        if(web==view && !token.IsCancellationRequested)browser.Navigate(service.Start.AbsoluteUri);
    }
    void ExternalLink(string url){
        if(!OracleService.External(url))return;
        var uri=new Uri(url);
        Dispatcher.InvokeAsync(()=>{
            if(!IsVisible || MessageBox.Show(this,$"Open {uri.IdnHost} in your default browser?","Oracle",
                MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
            try{Process.Start(new ProcessStartInfo(uri.AbsoluteUri){UseShellExecute=true})?.Dispose();}
            catch(Exception){MessageBox.Show(this,"The browser could not open this link.","Oracle");}
        });
    }
}
