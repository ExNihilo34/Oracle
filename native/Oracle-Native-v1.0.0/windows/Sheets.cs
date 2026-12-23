using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Input;
using System.Text.Json.Nodes;
using Microsoft.Win32;

namespace OracleWindows;

internal class Sheet:Window
{
    protected readonly StackPanel Body=new();
    protected readonly TextBlock Status;
    protected readonly Button Apply;
    protected readonly Button Dismiss;
    protected readonly StackPanel Actions=new(){Orientation=Orientation.Horizontal,HorizontalAlignment=HorizontalAlignment.Right};
    protected Brush ColorOf(string key)=>(Brush)FindResource(key);
    protected TextBlock Note(string text,int size=14,string color="Soft")=>new(){
        Text=text,FontSize=size,TextWrapping=TextWrapping.Wrap,Foreground=ColorOf(color),Margin=new Thickness(0,6,0,5)
    };
    protected Button ActionButton(string text,RoutedEventHandler action,bool primary=false){
        var b=new Button{Content=text,Margin=new Thickness(4,0,0,0)};
        if(primary)b.Style=(Style)FindResource("Primary");
        b.Click+=action;return b;
    }
    protected void Field(string name,FrameworkElement element){
        var title=Note(name,15,"Ink");title.Margin=new Thickness(0,17,0,5);
        System.Windows.Automation.AutomationProperties.SetName(element,name);
        Body.Children.Add(title);Body.Children.Add(element);
    }
    protected void Warn(string text){Status.Text=text;Status.Foreground=ColorOf("Warn");}
    protected Sheet(Window owner,string title,string action,int height=520){
        if(owner.IsLoaded)Owner=owner;
        Title=title+" – Oracle";Style=(Style)FindResource("Glass");
        Width=570;MinWidth=475;Height=Math.Min(height,SystemParameters.WorkArea.Height-30);MinHeight=345;
        WindowStartupLocation=WindowStartupLocation.CenterOwner;
        var root=new DockPanel{Background=ColorOf("Base"),Margin=new Thickness(24,15,24,20)};
        var header=Note(title,25,"Ink");header.FontWeight=FontWeights.SemiBold;
        DockPanel.SetDock(header,Dock.Top);root.Children.Add(header);
        Dismiss=ActionButton("Cancel",(_,_)=>Close());Dismiss.IsCancel=true;
        Apply=ActionButton(action,(_,_)=>Commit(),true);
        Actions.Children.Add(Dismiss);Actions.Children.Add(Apply);
        DockPanel.SetDock(Actions,Dock.Bottom);root.Children.Add(Actions);
        Status=Note("");Status.Margin=new Thickness(0,12,0,12);
        DockPanel.SetDock(Status,Dock.Bottom);root.Children.Add(Status);
        root.Children.Add(new ScrollViewer{Content=Body,VerticalScrollBarVisibility=ScrollBarVisibility.Auto});
        Content=root;
    }
    protected virtual void Commit(){DialogResult=true;}
    internal static bool Confirm(Window owner,string title,string note,string action){
        var sheet=new Sheet(owner,title,action,308);
        sheet.Body.Children.Add(sheet.Note(note,16,"Ink"));
        sheet.Loaded+=(_,_)=>sheet.Dismiss.Focus();
        return sheet.ShowDialog()==true;
    }
}
internal sealed class NameSheet:Sheet
{
    readonly TextBox title=new(){MaxLength=110};
    internal string Result=>title.Text.Trim();
    internal NameSheet(Window owner,string initial):base(owner,"Rename chat","Rename",345){
        title.Text=initial;
        Field("New title",title);
        Loaded+=(_,_)=>{title.Focus();title.SelectAll();};
        title.PreviewKeyDown+=(_,e)=>{if(e.Key==Key.Enter){e.Handled=true;Commit();}};
    }
    protected override void Commit(){
        if(Result.Length==0 || Result.Length>110 || Privacy.Secret(Result)){Warn("Choose a short title without private credentials.");return;}
        base.Commit();
    }
}
internal sealed class OptionsSheet:Sheet
{
    readonly ComboBox backend=new(),size=new(),limit=new(),heat=new();
    readonly TextBox port=new();
    readonly CheckBox rain=new(){Content="Show digital rain at the edges of chat",Margin=new Thickness(0,18,0,3)};
    readonly CheckBox search=new(){Content="Offer web search on new chats",Margin=new Thickness(0,14,0,3)};
    readonly StackPanel files=new();
    readonly bool hasChild;
    readonly Options old;
    internal string? Engine,Model;
    internal bool KeepChild=>hasChild && backend.SelectedIndex==3;
    public Options Result {get;private set;}
    internal OptionsSheet(Window owner,Options opts,bool child):base(owner,"Settings","Apply",725){
        old=opts;Result=opts;hasChild=child;
        backend.ItemsSource=child?new[]{"Local server","Oracle Java","Load a GGUF file","Keep running GGUF"}:
                                   new[]{"Local server","Oracle Java","Load a GGUF file"};
        backend.SelectedIndex=child?3:opts.Java?1:0;
        Field("Connection",backend);
        port.Text=opts.Port.ToString();port.MaxLength=5;
        Field("Local server port on 127.0.0.1",port);
        var help=Note("");
        Body.Children.Add(help);
        foreach(bool engine in new[]{true,false}){
            var line=ActionButton(engine?"Choose llama-server.exe":"Choose a GGUF model",(_,_)=>{});
            line.Margin=new Thickness(0,7,0,1);
            line.Click+=(_,_)=>{
                var file=new OpenFileDialog{Filter=engine?"llama-server.exe|llama-server.exe":"GGUF model|*.gguf",
                    Multiselect=false,CheckFileExists=true,DereferenceLinks=false,AddToRecent=false,
                    Title=engine?"Choose llama-server.exe – Oracle":"Choose a GGUF model – Oracle"};
                if(file.ShowDialog(this)!=true)return;
                if(engine)Engine=file.FileName;else Model=file.FileName;
                line.Content=Privacy.Short(Path.GetFileName(file.FileName),47);
            };
            files.Children.Add(line);
        }
        Body.Children.Add(files);
        void ShowSource(){
            files.Visibility=backend.SelectedIndex==2?Visibility.Visible:Visibility.Collapsed;
            port.IsEnabled=backend.SelectedIndex==0;
            help.Text=backend.SelectedIndex switch{
                1=>"Start Oracle Java on port 18484. Borrowing may send your messages and photos to paired machines. Direct chat history stays on this PC.",
                2=>"Run a trusted llama.cpp binary on a private port. The GGUF loads offline for this session only. Changing connections unloads it.",
                3=>"The model will unload when you leave this connection or quit.",
                _=>"Connect to an OpenAI-compatible server you trust, such as llama.cpp. The default port is 8080. No credentials are sent."
            };
        }
        backend.SelectionChanged+=(_,_)=>ShowSource();ShowSource();
        heat.ItemsSource=Enumerable.Range(0,21).Select(i=>i/10d).ToArray();heat.SelectedItem=opts.Temperature;
        limit.ItemsSource=new[]{128,256,512,1024,2048,4096,8192};limit.SelectedItem=opts.Limit;
        size.ItemsSource=Enumerable.Range(13,14).ToArray();size.SelectedItem=opts.TextSize;
        Field("Temperature  ·  lower for more consistent replies",heat);
        Field("Maximum reply tokens",limit);Field("Conversation text size",size);
        rain.IsChecked=opts.Rain;Body.Children.Add(rain);
        search.IsChecked=opts.SearchDefault;Body.Children.Add(search);
        Body.Children.Add(Note("Review the exact terms each time before sending anything to Bing."));
        Status.Text="History is stored locally. Changing servers changes where the next conversation request goes.";
    }
    protected override void Commit(){
        int number=old.Port;
        if(backend.SelectedIndex==0 && (!int.TryParse(port.Text,out number)||number is <1024 or >65535)){
            Warn("Choose a port from 1024 to 65535.");return;
        }
        if(backend.SelectedIndex==2){
            if(Model==null||Engine==null){Warn("Choose a local executable and a model.");return;}
            if(!Confirm(this,"Start llama.cpp?",Engine+"\n\nOnly run an executable you trust. The selected GGUF will load into memory.","Start model"))return;
        }else{Model=Engine=null;}
        Result=new Options(number,backend.SelectedIndex==1 || (KeepChild && old.Java),(double)(heat.SelectedItem??.7),
            (int)(limit.SelectedItem??1024),(int)(size.SelectedItem??17),rain.IsChecked==true,
            backend.SelectedIndex==(old.Java?1:0) && old.Port==number?old.Model:"",search.IsChecked==true);
        base.Commit();
    }
}
internal sealed class SearchSheet:Sheet
{
    readonly TextBox terms=new(){MaxLength=150,TextWrapping=TextWrapping.Wrap};
    public bool Skip {get;private set;}
    public string Query=>terms.Text.Trim();
    internal SearchSheet(Window owner,string initial):base(owner,"Review web search","Search and send",380){
        Body.Children.Add(Note("Only the terms below go to Bing. Public excerpts accompany your message to the selected model. Your chat history is excluded from the search."));
        Field("Public search terms",terms);
        Actions.Children.Insert(1,ActionButton("Send without search",(_,_)=>{Skip=true;DialogResult=true;}));
        if(Privacy.Public(initial))terms.Text=initial;
        Status.Text="Remove personal details and private links. Skip search to send directly to your selected model.";
        Loaded+=(_,_)=>{terms.Focus();terms.SelectAll();};
        terms.PreviewKeyDown+=(_,e)=>{if(e.Key==Key.Enter)Commit();};
    }
    protected override void Commit(){
        if(!Privacy.Public(Query)){Warn("Enter a short public topic without private details, long numbers or links.");return;}
        base.Commit();
    }
}

internal sealed class MachinesSheet:Sheet
{
    readonly Gateway api;
    readonly CancellationTokenSource closed=new();
    readonly ComboBox mode=new(){ItemsSource=new[]{"Off","Same model","Any ready model"}};
    readonly ComboBox pool=new(){ItemsSource=new[]{"Off","Auto • only if needed","All eligible"}};
    readonly StackPanel helpers=new();
    readonly TextBlock info;
    readonly CheckBox master=new(){Content="Borrow from paired machines",Margin=new Thickness(0,12,0,4)};
    readonly Dictionary<string,CheckBox> checks=[];
    JsonArray? exclusions;
    readonly Button refresh;
    readonly string[] modes=["off","same","any"],pools=["off","auto","all"];
    int version=-1;
    bool busy,changed;
    public bool Changed=>changed;
    internal MachinesSheet(Window owner,Gateway api):base(owner,"Machines","Apply",710){
        this.api=api;
        Body.Children.Add(Note("These controls apply to Oracle Java on this PC. Pair a Mac or PC in original Oracle → Settings → Machines. Leave lending on, then choose Refresh here."));
        Body.Children.Add(master);
        Field("When this PC is busy",mode);Field("Pool memory",pool);
        info=Note("");Body.Children.Add(info);
        Body.Children.Add(Note("Paired helpers",18,"Ink"));Body.Children.Add(helpers);
        refresh=ActionButton("Refresh",(_,_)=>_=Load(true));
        Actions.Children.Insert(0,refresh);Apply.IsEnabled=false;
        Loaded+=(_,_)=>_=Load(false);
        Closed+=(_,_)=>closed.Cancel();
        Closing+=(_,e)=>{if(busy && !Dismiss.IsEnabled)e.Cancel=true;};
    }
    static string Clean(string? s)=>string.IsNullOrWhiteSpace(s) || Privacy.Secret(s)?"":Privacy.Short(s,160);
    void ShowData(JsonObject data){
        int next=data["version"]!.GetValue<int>();
        var rows=data["helpers"]!.AsArray();
        exclusions=data["disabled"]?.AsArray();
        if(next<0 || rows.Count>256)throw new InvalidDataException();
        master.IsChecked=data["enabled"]!.GetValue<bool>();
        mode.SelectedIndex=Array.IndexOf(modes,data["mode"]!.GetValue<string>());
        pool.SelectedIndex=Array.IndexOf(pools,data["pool"]!.GetValue<string>());
        if(mode.SelectedIndex<0 || pool.SelectedIndex<0)throw new InvalidDataException();
        pool.IsEnabled=data["rpcSupported"]!.GetValue<bool>();
        var used=string.Join(", ",data["active"]?.AsArray().Select(s=>Clean(s?.GetValue<string>()))??[]);
        info.Text=(!pool.IsEnabled?"Pooling is unavailable with this engine. ":"")+(used==""?"Manual model selection remains available when both options are off.":"Using "+used);
        checks.Clear();helpers.Children.Clear();
        foreach(var h in rows){
            var id=h!["id"]!.GetValue<string>();if(string.IsNullOrWhiteSpace(id))throw new InvalidDataException();
            string state=h["busy"]?.GetValue<bool>()==true?"In use":h["online"]?.GetValue<bool>()!=true?"Offline":h["ready"]?.GetValue<bool>()==true?"Ready":"Online";
            string name=Clean(h["name"]?.GetValue<string>());
            var check=new CheckBox{IsChecked=h["enabled"]!.GetValue<bool>(),Content=Privacy.Short(name==""?"Helper":name,33),Margin=new Thickness(0,10,0,3)};
            checks.Add(id,check);helpers.Children.Add(check);
            var memory=(h["memoryBytes"]?.GetValue<long>()??0)/1073741824.0;
            helpers.Children.Add(Note($"{state}   ·   {memory:F1} GiB   ·   {h["models"]?.GetValue<int>()??0} models    "+Clean(h["message"]?.GetValue<string>())));
        }
        if(rows.Count==0)helpers.Children.Add(Note("No paired helpers yet."));
        version=next;Status.Foreground=ColorOf("Soft");Status.Text=Clean(data["message"]?.GetValue<string>());
    }
    async Task Load(bool probe,object? update=null){
        if(busy)return;busy=true;
        Body.IsEnabled=refresh.IsEnabled=Apply.IsEnabled=false;
        Dismiss.IsEnabled=update==null;
        Status.Text=probe?"Checking helpers…":update!=null?"Applying changes…":"Reading settings…";
        try{
            var result=await api.Machines(probe,update,closed.Token);
            if(closed.IsCancellationRequested)return;
            if(update!=null && result["version"]?.GetValue<int>()!=version+1)throw new InvalidDataException();
            ShowData(result);changed|=probe || update!=null;
            if(update!=null)Status.Text="Saved to Oracle Java. "+Status.Text;
        }catch(Exception ex){
            version=-1;
            Warn(ex is Notice?ex.Message:"Open Oracle Java with Machines support on port 18484, then refresh.");
        }finally{
            busy=false;Dismiss.IsEnabled=refresh.IsEnabled=true;Body.IsEnabled=Apply.IsEnabled=version>=0;
        }
    }
    protected override void Commit(){
        if(busy || version<0)return;
        if(master.IsChecked==true && !Confirm(this,"Allow borrowing?",
            "Remote models can see conversations and images sent to them. Pooled machines receive model layers and computation data and may fetch a matching engine. Use only trusted helpers.","Allow"))return;
        _=Load(false,new{version,enabled=master.IsChecked==true,mode=modes[mode.SelectedIndex],pool=pools[pool.SelectedIndex],
            disabled=Gateway.Exclusions(exclusions,checks.ToDictionary(pair=>pair.Key,pair=>pair.Value.IsChecked==true))});
    }
}

