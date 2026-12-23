using System.Collections.Concurrent;
using System.ComponentModel;
using System.IO;
using System.Net.Http;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow:Window
{
    readonly Workspace db;
    readonly List<Conversation> history=[];
    readonly LocalServer owned=new();
    readonly Dictionary<Guid,bool> expanded=[];
    Options options=new();
    Conversation current=new();
    Gateway api=new(8080);
    CancellationTokenSource? operation;
    bool loaded,exiting,readingModels;
    bool follow=true;
    string serverAdvice="";
    bool Busy=>operation!=null;
    Brush B(string key)=>(Brush)FindResource(key);
    Model? Selected=>Models.SelectedItem as Model;
    internal MainWindow(Workspace workspace){
        db=workspace;InitializeComponent();
        Width=Math.Min(SystemParameters.WorkArea.Width,Math.Min(1590,SystemParameters.WorkArea.Width*.85));
        Height=Math.Min(SystemParameters.WorkArea.Height,Math.Min(1120,Math.Max(720,SystemParameters.WorkArea.Height*.88)));
    }
    async void Opened(object sender,RoutedEventArgs e){
        if(loaded)return;
        SetStatus("Opening local history…");
        try{
            var (prefs,recent,configured)=await Task.Run(()=>(db.Settings(),db.History(),db.Configured));
            options=await Gateway.FirstRun(prefs,configured);
            if(exiting)return;
            history.AddRange(recent);
            loaded=true;OpenConversation(new());ChangeApi(new(options.Port,options.Java));
            await ReadModels();
            if(db.Unreadable>0)SetStatus("Some local files could not be read. They were left in place.",true);
        }catch{SetStatus("Unable to read the preview’s local storage.",true);}
    }
    void ChangeApi(Gateway next){
        api.Dispose();api=next;
        Endpoint.Text=$"127.0.0.1:{api.Port}";
        Connection.Text=api.Java?"Oracle Java":owned.Running?"GGUF session":"Local server";
        Lamp.Fill=B("Soft");
    }
    void SetStatus(string text,bool error=false){
        Status.Text=text;Status.Foreground=B(error?"Warn":"Soft");
    }
    static string Friendly(Exception e)=>e switch{
        Notice n=>n.Message,
        HttpRequestException=>"No local server response. Check Settings, then refresh.",
        UnauthorizedAccessException or IOException=>"Read or write failed. Check the local server and storage.",
        OperationCanceledException=>"The request timed out. Try again.",
        _=>"This operation could not finish. Check your local settings."
    };
    CancellationTokenSource Begin(string description){
        operation=new CancellationTokenSource(TimeSpan.FromMinutes(6));
        Controls();SetStatus(description);
        return operation;
    }
    void Finish(){
        operation?.Dispose();operation=null;Controls();
    }
    void Controls(){
        if(!loaded)return;
        Models.IsEnabled=Refresh.IsEnabled=Web.IsEnabled=Delete.IsEnabled=!Busy;
        Draft.IsReadOnly=Busy;
        Send.Content=Busy?"Stop":"Send  ↑";
        Send.Background=B(Busy?"Warn":"Mint");
        Send.IsEnabled=Busy || (Selected!=null && !string.IsNullOrWhiteSpace(Draft.Text));
        Send.ToolTip=Busy?"Stop this operation  ·  Esc":"Enter sends. Shift+Enter adds a line.";
        Retry.Visibility=current.Turns.Any(t=>t.Role=="user")?Visibility.Visible:Visibility.Collapsed;
        Retry.IsEnabled=!Busy && Selected!=null;
    }
    async Task ReadModels(){
        if(!loaded || Busy)return;
        var last=Selected?.Id??options.Model;
        var run=Begin("Checking local models…");
        readingModels=true;
        try{
            Models.ItemsSource=null;
            var list=await api.Models(run.Token);
            if(exiting)return;
            Models.ItemsSource=list;
            Models.SelectedItem=list.FirstOrDefault(x=>x.Id==last)??list.FirstOrDefault();
            if(Selected==null)throw new Notice("No models found. Start a local server or load a GGUF in Settings.");
            Lamp.Fill=B("Mint");Intro.Text=api.Java?"Connected to Oracle Java":"Ready to chat";
            SetStatus(api.Java?"Oracle Java can use paired helpers. Check Machines before sharing private content.":"Saved locally   ·   Enter to send   ·   Shift+Enter for a new line");
        }catch(Exception ex){
            Lamp.Fill=B("Warn");
            serverAdvice=api.Java?"Start Oracle Java, then refresh.":"Open Settings to load a GGUF or connect to a local server.";
            Intro.Text=serverAdvice;SetStatus(run.IsCancellationRequested?"Stopped.":Friendly(ex),true);
        }finally{readingModels=false;Finish();}
    }
    async void Reload(object? sender,RoutedEventArgs? e){await ReadModels();}
    void ModelChanged(object sender,SelectionChangedEventArgs e){
        if(!loaded)return;
        Models.ToolTip=Selected?.Label;
        if(!readingModels && Selected!=null && !owned.Running){
            options=options with {Model=Selected.Id};SaveSettings();
        }
        Controls();
    }
    void SaveSettings(){try{db.Save(options);}catch(Exception e){SetStatus(Friendly(e),true);}}
    async void Settings(object? sender,RoutedEventArgs? e){
        if(Busy || !loaded){SetStatus("Stop the current operation before changing the server.");return;}
        var window=new OptionsSheet(this,options,owned.Running);
        if(window.ShowDialog()!=true)return;
        if(current.Turns.Count==0 && options.SearchDefault!=window.Result.SearchDefault)Web.IsChecked=window.Result.SearchDefault;
        options=window.Result;
        SaveSettings();
        RenderChat();
        if(window.KeepChild)return;
        try{owned.Dispose();}catch{SetStatus("The loaded GGUF could not be stopped.",true);return;}
        ChangeApi(new(options.Port,options.Java));
        if(window.Engine!=null && window.Model!=null){
            var run=Begin("Starting llama.cpp and loading the model…");
            try{
                var child=await owned.Start(window.Engine,window.Model,run.Token);
                if(exiting){child.Dispose();return;}
                ChangeApi(child);
            }catch(Exception ex){
                Models.ItemsSource=null;Intro.Text="Open Settings to load a GGUF or connect to a local server.";
                SetStatus(run.IsCancellationRequested?"Loading stopped.":Friendly(ex),true);return;
            }finally{Finish();}
        }
        await ReadModels();
    }
    async void OpenJava(object sender,RoutedEventArgs e){
        if(!loaded || Busy)return;
        using var bridge=new Gateway(18484,true);
        var run=Begin("Checking Oracle Java on this PC…");
        try{
            var home=await bridge.OracleHome(run.Token);
            run.Token.ThrowIfCancellationRequested();
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(home.AbsoluteUri){UseShellExecute=true});
            SetStatus("Opened Oracle Java in your browser. Your preview connection has not changed.");
        }catch{
            SetStatus(run.IsCancellationRequested?"Stopped.":"Start Oracle Java on this PC, then open http://127.0.0.1:18484/ or try again.",true);
        }finally{Finish();}
    }
    async void Machines(object? sender,RoutedEventArgs? e){
        if(!loaded || Busy){SetStatus("Finish the current operation before opening Machines.");return;}
        if(!api.Java){
            if(!Sheet.Confirm(this,"Machines needs Oracle Java","Switch to Oracle Java in Settings to use pre-paired helpers. Your direct local server stays independent.","Open settings"))return;
            Settings(null,null);return;
        }
        var sheet=new MachinesSheet(this,api);sheet.ShowDialog();
        if(sheet.Changed)await ReadModels();
    }
    void Sidebar(object? sender,RoutedEventArgs? e)=>SideBar.Visibility=SideBar.IsVisible?Visibility.Collapsed:Visibility.Visible;
    void Keys(object sender,KeyEventArgs e){
        if(!loaded)return;
        if(Keyboard.Modifiers==ModifierKeys.Control){
            switch(e.Key){
                case Key.N:NewChat(null,null);break;
                case Key.B:Sidebar(null,null);break;
                case Key.K:SideBar.Visibility=Visibility.Visible;Filter.Focus();Filter.SelectAll();break;
                case Key.OemComma:Settings(null,null);break;
                case Key.D8:Machines(null,null);break;
                case Key.D1:Draft.Focus();break;
                default:return;
            }
        }else if(Keyboard.Modifiers==ModifierKeys.None){
            if(e.Key==Key.Escape && Busy)operation?.Cancel();
            else if(e.Key==Key.F5)Reload(null,null);
            else if(e.Key==Key.Enter && Draft.IsKeyboardFocused){
                if(!Busy && Selected!=null)SendOrStop(null,null);
                else if(!Busy)Settings(null,null);
            }else return;
        }else return;
        e.Handled=true;
    }
    void Starter(object sender,RoutedEventArgs e){
        if(Busy)return;
        Draft.SelectedText=(string)((Button)sender).Tag;Draft.CaretIndex=Draft.Text.Length;Draft.Focus();
    }
    void DraftChanged(object sender,TextChangedEventArgs e){
        if(!loaded)return;
        Placeholder.Visibility=Draft.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
        current.Draft=Draft.Text;Controls();
    }
    void FilterChanged(object sender,TextChangedEventArgs e){if(loaded)RenderHistory();}
    void RenderHistory(){
        History.Children.Clear();
        string term=Filter.Text.Trim();
        FindHint.Visibility=Filter.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
        var selection=history.Where(c=>term=="" || c.Title.Contains(term,StringComparison.OrdinalIgnoreCase) ||
            c.Turns.Any(t=>t.Text.Contains(term,StringComparison.OrdinalIgnoreCase)));
        foreach(var c in selection){
            var button=new Button{Style=(Style)FindResource("Quiet"),HorizontalContentAlignment=HorizontalAlignment.Stretch,
                Content=new TextBlock{Text=c.Title,TextTrimming=TextTrimming.CharacterEllipsis},ToolTip=c.Title,
                Padding=new Thickness(10,9,9,9),Margin=new Thickness(0,1,0,1)};
            if(current.Id==c.Id){button.Background=B("Raised");button.Foreground=B("Mint");}
            button.Click+=(_,_)=>OpenConversation(c);History.Children.Add(button);
        }
        if(History.Children.Count==0)History.Children.Add(new TextBlock{Text=term!=""?"No matching chats":"Your chats will appear here.",
            Foreground=B("Soft"),TextWrapping=TextWrapping.Wrap,Margin=new Thickness(9,6,5,0),FontSize=14});
    }
    void NewChat(object? sender,RoutedEventArgs? e){
        if(Busy || !loaded)return;
        Filter.Clear();
        if(current.Turns.Count==0){Draft.Focus();return;}
        OpenConversation(new());
    }
    void OpenConversation(Conversation next){
        if(Busy || !loaded){SetStatus("Stop the current operation to switch chats.");return;}
        if(current!=next && current.Turns.Count==0 && current.Draft.Length>0 &&
            !Sheet.Confirm(this,"Discard this draft?","Your unsent text is not saved to a conversation.","Discard"))return;
        current=next;Draft.Text=current.Draft;Draft.CaretIndex=Draft.Text.Length;
        Web.IsChecked=current.Search??options.SearchDefault;RenderHistory();RenderChat();Controls();Draft.Focus();
    }
    void DeleteChat(object sender,RoutedEventArgs e){
        if(Busy || current.Turns.Count==0 || !Sheet.Confirm(this,"Delete conversation?",
            "This permanently removes this conversation from the Windows preview on this PC.","Delete"))return;
        try{db.Delete(current);history.Remove(current);expanded.Remove(current.Id);OpenConversation(new());}
        catch{SetStatus("Could not delete the conversation. The history list has been kept.",true);}
    }
    void RenderChat(){
        bool empty=current.Turns.Count==0;
        Hero.Visibility=Starters.Visibility=empty?Visibility.Visible:Visibility.Collapsed;
        Rain.Visibility=empty && options.Rain?Visibility.Visible:Visibility.Collapsed;
        ThreadView.Visibility=empty?Visibility.Collapsed:Visibility.Visible;
        Grid.SetRow(ComposeArea,empty?1:2);
        ThreadTitle.Text=current.Title;
        Draft.FontSize=options.TextSize;Messages.Children.Clear();
        int start=expanded.ContainsKey(current.Id)?0:Math.Max(0,current.Turns.Count-100);
        if(start>0){
            var more=new Button{Content="Show earlier messages"};
            more.Click+=(_,_)=>{expanded[current.Id]=true;RenderChat();Reader.ScrollToHome();};
            Messages.Children.Add(more);
        }
        foreach(var turn in current.Turns.Skip(start))Append(turn);
        follow=true;Latest.Visibility=Visibility.Collapsed;Reader.ScrollToEnd();
    }
    TextBox Selectable(string text,bool code=false){
        return new TextBox{Text=text,IsReadOnly=true,IsReadOnlyCaretVisible=false,TextWrapping=TextWrapping.Wrap,
            FontSize=code?Math.Max(13,options.TextSize-1):options.TextSize,Background=Brushes.Transparent,
            BorderThickness=new Thickness(0),Padding=new Thickness(0),FontFamily=(FontFamily)FindResource(code?"Mono":"Face"),
            Foreground=B("Ink"),HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Disabled};
    }
    Button Copy(string text){
        var copy=new Button{Content="Copy",FontSize=13,Style=(Style)FindResource("Quiet"),ToolTip="Copy this message"};
        copy.Click+=(_,_)=>{try{Clipboard.SetText(text);SetStatus("Copied.");}catch{SetStatus("Clipboard is busy.",true);}};
        return copy;
    }
    TextBox? Append(Turn turn,bool waiting=false){
        bool mine=turn.Role=="user";
        var outer=new StackPanel{Margin=new Thickness(0,6,0,14)};
        var content=new StackPanel();
        var header=new DockPanel{Margin=new Thickness(0,0,0,6)};
        if(!waiting){var copy=Copy(turn.Text);DockPanel.SetDock(copy,Dock.Right);header.Children.Add(copy);}
        if(!mine)header.Children.Add(new Image{Source=Icon,Width=20,Height=20,Margin=new Thickness(0,0,9,0)});
        header.Children.Add(new TextBlock{Text=mine?"You":"Oracle     ·     "+turn.Model+(turn.Partial?"    ·    Stopped":""),
            Foreground=B(mine?"Soft":"Mint"),FontSize=14,FontWeight=FontWeights.SemiBold,
            TextTrimming=TextTrimming.CharacterEllipsis,VerticalAlignment=VerticalAlignment.Center});
        content.Children.Add(header);
        TextBox? live=null;
        if(waiting){
            live=Selectable("Working…");live.Foreground=B("Soft");content.Children.Add(live);
        }else if(mine)content.Children.Add(Selectable(turn.Text));
        else{
            string[] chunks=turn.Text.Split(new[]{"\x60\x60\x60"},45,StringSplitOptions.None);
            for(int i=0;i<chunks.Length;i++){
                if(i%2==0){
                    var part=chunks[i].Trim('\n','\r');
                    if(part!="")content.Children.Add(Selectable(part));
                }else{
                    string snippet=chunks[i];
                    int newline=snippet.IndexOf('\n');
                    if(newline is >=0 and <=25 && Regex.IsMatch(snippet[..newline],@"^[\w+.#-]*\s*$"))snippet=snippet[(newline+1)..];
                    var panel=new StackPanel();var copy=Copy(snippet);copy.HorizontalAlignment=HorizontalAlignment.Right;
                    panel.Children.Add(copy);panel.Children.Add(Selectable(snippet.TrimEnd('\r','\n'),true));
                    content.Children.Add(new Border{Background=B("Panel"),BorderBrush=B("Edge"),BorderThickness=new Thickness(1),
                        CornerRadius=new CornerRadius(10),Padding=new Thickness(14,3,14,13),Margin=new Thickness(0,10,0,10),Child=panel});
                }
            }
        }
        if(turn.Sources is {Length:>0}){
            int number=0;
            foreach(var source in turn.Sources){
                if(!Uri.TryCreate(source.Address,UriKind.Absolute,out var uri) || uri.Scheme!="https" || uri.IsLoopback || uri.UserInfo!="")continue;
                var link=new Button{Style=(Style)FindResource("Quiet"),Content=new TextBlock{Text=$"[{++number}]   {uri.Host}   ·   {source.Title}",TextTrimming=TextTrimming.CharacterEllipsis},
                    HorizontalContentAlignment=HorizontalAlignment.Left,Foreground=B("Mint"),ToolTip=source.Address};
                link.Click+=(_,_)=>{
                    if(Sheet.Confirm(this,"Open in your browser?",source.Address,"Open")){
                        try{System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(uri.AbsoluteUri){UseShellExecute=true});}
                        catch{SetStatus("Could not open your browser.",true);}
                    }
                };
                content.Children.Add(link);
            }
        }
        if(mine)outer.Children.Add(new Border{HorizontalAlignment=HorizontalAlignment.Right,Background=B("Raised"),BorderBrush=B("Edge"),BorderThickness=new Thickness(1),
            MaxWidth=620,MinWidth=156,CornerRadius=new CornerRadius(14,14,3,14),Padding=new Thickness(15,9,15,13),Child=content});
        else outer.Children.Add(content);
        Messages.Children.Add(outer);
        return live;
    }
    void ToEnd(object sender,RoutedEventArgs e){follow=true;Reader.ScrollToEnd();}
    void Scrolled(object sender,ScrollChangedEventArgs e){
        if(e.ExtentHeightChange==0)follow=Reader.ScrollableHeight-Reader.VerticalOffset<46;
        else if(follow)Reader.ScrollToEnd();
        Latest.Visibility=!follow && Reader.ScrollableHeight>0?Visibility.Visible:Visibility.Collapsed;
    }
    async void SendOrStop(object? sender,RoutedEventArgs? e){
        if(Busy){operation?.Cancel();return;}
        await Ask(false);
    }
    async void RetryReply(object sender,RoutedEventArgs e){await Ask(true);}
    async Task Ask(bool retry){
        if(!loaded || Busy || Selected is not Model model)return;
        int last=current.Turns.FindLastIndex(t=>t.Role=="user");
        if(retry && last<0)return;
        string text=retry?current.Turns[last].Text:Draft.Text.Trim();
        if(text=="")return;
        if(Privacy.Secret(text)){SetStatus("Remove private credentials before sending.",true);return;}
        string? query=null;
        if(Web.IsChecked==true){
            var sheet=new SearchSheet(this,text);
            if(sheet.ShowDialog()!=true)return;
            if(!sheet.Skip)query=sheet.Query;
        }
        var run=Begin(query==null?"Waiting for the local server…":"Looking up your approved terms…");
        var queue=new ConcurrentQueue<string>();
        var timer=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(65)};
        var partial=new System.Text.StringBuilder();
        TextBox? live=null;
        void Flush(){
            if(live==null)return;
            var chunk=new System.Text.StringBuilder();
            while(queue.TryDequeue(out var item))chunk.Append(item);
            if(chunk.Length==0)return;
            if(partial.Length==0){live.Clear();live.Foreground=B("Ink");SetStatus("Receiving reply   ·   Esc to stop");}
            partial.Append(chunk);live.AppendText(chunk.ToString());
            if(follow)Reader.ScrollToEnd();
        }
        timer.Tick+=(_,_)=>Flush();
        var before=current.Turns.ToList();
        var sources=Array.Empty<Citation>();
        bool started=false;
        try{
            if(query!=null){
                try{sources=await api.Search(query,run.Token);}
                catch(Exception) when(!run.IsCancellationRequested){sources=[];}
                run.Token.ThrowIfCancellationRequested();
                if(sources.Length==0 && !Sheet.Confirm(this,"Web search unavailable",
                    "No usable results came back. Send your original message to the selected model without web results?",
                    "Send without search")){
                    SetStatus("Message kept. Review your search or switch off web search.");
                    return;
                }
                SetStatus("Waiting for the model…");
            }
            if(run.IsCancellationRequested || exiting)return;
            current.Search=Web.IsChecked==true;
            if(retry)current.Turns.RemoveRange(last+1,current.Turns.Count-last-1);
            else{
                if(current.Turns.Count==0)current.Title=Privacy.Short(text,64);
                current.Turns.Add(new Turn("user",text));
                db.Save(current);Draft.Clear();
            }
            started=true;
            history.Remove(current);history.Insert(0,current);Filter.Clear();
            RenderHistory();RenderChat();
            live=Append(new Turn("assistant","",model.Label),true);timer.Start();
            var historyCopy=current.Turns.ToList();
            var answer=await Task.Run(()=>api.Reply(model.Id,historyCopy,options,sources,queue.Enqueue,run.Token));
            run.Token.ThrowIfCancellationRequested();
            if(Privacy.Secret(answer))throw new Notice("Reply withheld due to possible credentials.");
            current.Turns.Add(new Turn("assistant",answer,model.Label,false,sources));
            db.Save(current);
            SetStatus($"Saved on this PC   ·   {model.Label}   ·   {answer.Length:N0} characters");
        }catch(Exception err){
            if(!started || retry){current.Turns.Clear();current.Turns.AddRange(before);}
            else if(run.IsCancellationRequested && partial.Length!=0 && !Privacy.Secret(partial.ToString())){
                current.Turns.Add(new Turn("assistant",partial.ToString(),model.Label,true,sources));
                try{db.Save(current);}catch{SetStatus("Could not save the partial answer.",true);return;}
            }
            SetStatus(run.IsCancellationRequested?"Stopped.":Friendly(err),!run.IsCancellationRequested);
        }finally{
            timer.Stop();Finish();
            if(!exiting){RenderChat();RenderHistory();Draft.Focus();}
        }
    }
    void ClosingApp(object? sender,CancelEventArgs e){
        if(Busy && !Sheet.Confirm(this,"Quit Oracle?","Stop the current request and close the preview?","Quit")){e.Cancel=true;return;}
        exiting=true;operation?.Cancel();api.Dispose();
        try{owned.Dispose();}catch{}
    }
}
