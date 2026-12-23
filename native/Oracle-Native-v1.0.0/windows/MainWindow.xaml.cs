using System.Collections.Concurrent;
using System.ComponentModel;
using System.IO;
using System.Net.Http;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Automation;
using System.Windows.Documents;
using System.Diagnostics;
using System.Windows.Threading;

namespace OracleWindows;

public partial class MainWindow:Window
{
    internal static Action? ShowFull {get;set;}
    internal static Action<string>? ShowPage {get;set;}
    readonly DispatcherTimer activityTimer=new(){Interval=TimeSpan.FromSeconds(2)};
    readonly Queue<double> samples=new();
    TimeSpan previousTime;
    long previousSample;
    dynamic? speaker;
    Button? speaking;
    readonly Workspace db;
    readonly List<Conversation> history=[];
    readonly LocalServer owned=new();
    readonly Dictionary<Guid,bool> expanded=[];
    readonly System.Runtime.CompilerServices.ConditionalWeakTable<Turn,BitmapSource> pictures=new();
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
            options=await Gateway.FirstRun(prefs,configured,original:async ()=>
                await new OracleService(OracleService.DefaultPort).Probe(CancellationToken.None)!=null);
            if(exiting)return;
            history.AddRange(recent);
            loaded=true;OpenConversation(new());ChangeApi(new(options.Port,options.Java));
            activityTimer.Tick+=Sample;Sample(null,EventArgs.Empty);activityTimer.Start();
            await ReadModels();
            if(db.Unreadable>0)SetStatus("Some local files could not be read. They were left in place.",true);
        }catch{SetStatus("Unable to read direct chat’s local storage.",true);}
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
        Models.IsEnabled=Refresh.IsEnabled=Plus.IsEnabled=Remove.IsEnabled=Delete.IsEnabled=!Busy;
        Rename.IsEnabled=!Busy;
        Connect.Visibility=Selected==null && !Busy?Visibility.Visible:Visibility.Collapsed;
        Web.IsEnabled=!Busy && current.PendingImage==null;
        Web.Visibility=current.PendingImage==null?Visibility.Visible:Visibility.Collapsed;
        Draft.IsReadOnly=Busy;
        Send.Content=Busy?"■":"↑";
        AutomationProperties.SetName(Send,Busy?"Stop operation":"Send message");
        Send.Background=B(Busy?"Warn":"Mint");
        Send.IsEnabled=Busy || (Selected!=null && (current.PendingImage!=null || !string.IsNullOrWhiteSpace(Draft.Text)));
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
    void Full(object? sender,RoutedEventArgs? e){
        try{
            if(sender is Button{Tag:string page} && ShowPage!=null)ShowPage(page);
            else if(ShowFull!=null)ShowFull();
            else SetStatus("Full Oracle is unavailable in this session.",true);
        }catch{SetStatus("Full Oracle could not open. Direct chat is still available.",true);}
    }
    void Sample(object? sender,EventArgs e){
        if(!IsVisible || WindowState==WindowState.Minimized)return;
        try{
            using var process=Process.GetCurrentProcess();
            long now=Stopwatch.GetTimestamp();
            var time=process.TotalProcessorTime;
            if(previousSample!=0){
                var pct=Math.Clamp(100*(time-previousTime).TotalSeconds/(Stopwatch.GetElapsedTime(previousSample,now).TotalSeconds*Environment.ProcessorCount),0,100);
                samples.Enqueue(pct);
                if(samples.Count>25)samples.Dequeue();
                LoadGraph.Points=new PointCollection(samples.Select((v,i)=>new Point(72-(samples.Count-1-i)*3,20-1.85*Math.Sqrt(v))));
                Activity.Text=$"{(Busy?"Working":"Idle")}    ·    App CPU {pct:0.0}%";
            }
            previousTime=time;previousSample=now;
        }catch{activityTimer.Stop();Activity.Text="Open Monitor";}
    }
    async void Machines(object? sender,RoutedEventArgs? e){
        if(!loaded || Busy){SetStatus("Finish the current operation before opening Machines.");return;}
        if(!api.Java){
            if(api.Port==OracleService.DefaultPort && ShowPage!=null){ShowPage("machines");return;}
            if(!Sheet.Confirm(this,"Machines needs Oracle Java","Switch to Oracle Java in Settings to use pre-paired helpers. Your direct local server stays independent.","Open settings"))return;
            Settings(null,null);return;
        }
        var sheet=new MachinesSheet(this,api);sheet.ShowDialog();
        if(sheet.Changed)await ReadModels();
    }
    void Sidebar(object? sender,RoutedEventArgs? e)=>SideBar.Visibility=SideBar.IsVisible?Visibility.Collapsed:Visibility.Visible;
    void Keys(object sender,KeyEventArgs e){
        if(!loaded)return;
        if(Keyboard.Modifiers==(ModifierKeys.Control|ModifierKeys.Shift) && e.Key==Key.O)Full(null,null);
        else if(Keyboard.Modifiers==ModifierKeys.Control){
            switch(e.Key){
                case Key.O:Attach(null,null);break;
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
            else if(e.Key==Key.Escape && speaking!=null)StopSpeech();
            else if(e.Key==Key.F5)Reload(null,null);
            else if(e.Key==Key.F2)RenameChat(null,null);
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
    // Restrict WIC to two built-in decoders. Re-encoding pixels removes EXIF location and other metadata.
    static BitmapSource Decode(Stream file,int edge,bool attachment){
        Span<byte> magic=stackalloc byte[8];
        file.ReadExactly(magic);file.Position=0;
        const BitmapCreateOptions flags=BitmapCreateOptions.DelayCreation|BitmapCreateOptions.IgnoreColorProfile;
        BitmapDecoder decoder;
        if(magic[0]==255 && magic[1]==216 && magic[2]==255)
            decoder=new JpegBitmapDecoder(file,flags,BitmapCacheOption.None);
        else if(attachment && magic.SequenceEqual(new byte[]{137,80,78,71,13,10,26,10}))
            decoder=new PngBitmapDecoder(file,flags,BitmapCacheOption.None);
        else throw new Notice("Choose a JPEG or PNG picture.");
        var raw=decoder.Frames[0];
        if(raw.PixelWidth is <1 or >16000 || raw.PixelHeight is <1 or >16000 ||
            (long)raw.PixelWidth*raw.PixelHeight>32_000_000)
            throw new Notice("Choose a picture up to 32 megapixels and 16,000 pixels per side.");
        int orientation=1;
        if(attachment && decoder is JpegBitmapDecoder){
            try{
                if(raw.Metadata is BitmapMetadata m && m.GetQuery("/app1/ifd/{ushort=274}") is ushort value)
                    orientation=value;
            }catch{ /* Optional camera orientation. */ }
        }
        double scale=Math.Min(1,edge/(double)Math.Max(raw.PixelWidth,raw.PixelHeight));
        BitmapSource picture=raw;
        if(scale<1)picture=new TransformedBitmap(picture,new ScaleTransform(scale,scale));
        if(orientation is 2 or 4 or 5 or 7)
            picture=new TransformedBitmap(picture,new ScaleTransform(-1,1));
        int angle=orientation switch {3 or 4=>180,6 or 7=>90,5 or 8=>270,_=>0};
        if(angle!=0)picture=new TransformedBitmap(picture,new RotateTransform(angle));
        // Materialize a detached thumbnail or image without retaining the original decoder.
        picture=new FormatConvertedBitmap(picture,PixelFormats.Pbgra32,null,0);
        int width=picture.PixelWidth,height=picture.PixelHeight;
        byte[] pixels=new byte[checked(width*height*4)];
        picture.CopyPixels(pixels,width*4,0);
        for(int i=0;i<pixels.Length;i+=4){
            int white=255-pixels[i+3];
            if(white==0)continue;
            for(int j=0;j<3;j++)pixels[i+j]=(byte)Math.Min(255,pixels[i+j]+white);
            pixels[i+3]=255;
        }
        var result=BitmapSource.Create(width,height,96,96,PixelFormats.Bgr32,null,pixels,width*4);
        result.Freeze();return result;
    }
    internal static string EncodePicture(string path){
        if(!System.IO.Path.IsPathFullyQualified(path) || path.StartsWith(@"\\",StringComparison.Ordinal) ||
            new DriveInfo(System.IO.Path.GetPathRoot(path)!).DriveType==DriveType.Network ||
            (File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)
            throw new Notice("Choose a picture saved on your PC.");
        using var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read);
        if(file.Length>24*1024*1024)throw new Notice("Choose a picture smaller than 24 MB.");
        var encoder=new JpegBitmapEncoder{QualityLevel=90};
        encoder.Frames.Add(BitmapFrame.Create(Decode(file,1536,true)));
        using var buffer=new MemoryStream();
        encoder.Save(buffer);
        if(buffer.Length>3_000_000)throw new Notice("The photo is too large. Try a smaller version.");
        return Privacy.ImagePrefix+Convert.ToBase64String(buffer.GetBuffer(),0,(int)buffer.Length);
    }
    internal static BitmapSource? Picture(string? url,int size){
        if(url==null || !Privacy.Image(url))return null;
        try{
            using var stream=new MemoryStream(Convert.FromBase64String(url[Privacy.ImagePrefix.Length..]));
            return Decode(stream,Math.Clamp(size,64,420),false);
        }catch{return null;}
    }
    void DisplayImage(){
        Thumbnail.Source=Picture(current.PendingImage,112);
        Preview.Visibility=current.PendingImage==null?Visibility.Collapsed:Visibility.Visible;
    }
    async void Attach(object? sender,RoutedEventArgs? e){
        if(Busy || !loaded)return;
        var picker=new Microsoft.Win32.OpenFileDialog{Title="Attach a picture – Oracle",Filter="JPEG or PNG|*.jpg;*.jpeg;*.png",AddToRecent=false};
        if(picker.ShowDialog(this)!=true)return;
        var pending=Begin("Preparing photo…");
        try{
            string path=picker.FileName;
            var image=await Task.Run(()=>EncodePicture(path));
            if(pending.IsCancellationRequested || exiting)return;
            current.PendingImage=image;
            DisplayImage();
            SetStatus("Photo ready   ·   Web search paused for this message");
        }catch(Exception ex){SetStatus(ex is Notice?ex.Message:"Could not open that image. Choose a valid JPEG or PNG.",true);}
        finally{Finish();Draft.Focus();}
    }
    void RemoveImage(object sender,RoutedEventArgs e){
        if(Busy)return;
        current.PendingImage=null;DisplayImage();Controls();Draft.Focus();
        SetStatus("Photo removed.");
    }
    void StopSpeech(){
        speechTimer.Stop();
        if(speaking!=null)speaking.Content="Read aloud";
        speaking=null;
        try{if(speaker!=null)speaker.Speak("",18);}catch{}
    }
    readonly DispatcherTimer speechTimer=new(){Interval=TimeSpan.FromMilliseconds(500)};
    void Speak(Button toggle,string text){
        bool stop=speaking==toggle;
        StopSpeech();
        if(stop)return;
        try{
            if(speaker==null){
                var voice=Type.GetTypeFromProgID("SAPI.SpVoice",true)!;
                speaker=Activator.CreateInstance(voice)!;
                speechTimer.Tick+=(_,_)=>{
                    try{if(speaker!.WaitUntilDone(0))StopSpeech();}
                    catch{StopSpeech();}
                };
            }
            // SVSFlagsAsync | SVSFIsNotXML. Never interpret arbitrary model text as SSML.
            speaker!.Speak(text,17);
            speaking=toggle;toggle.Content="Stop reading";speechTimer.Start();
        }catch{StopSpeech();SetStatus("Windows speech is unavailable. Check your installed voices.",true);}
    }
    void FilterChanged(object sender,TextChangedEventArgs e){if(loaded)RenderHistory();}
    void RenderHistory(){
        History.Children.Clear();
        string term=Filter.Text.Trim();
        FindHint.Visibility=Filter.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
        var selection=history.Where(c=>term=="" || c.Title.Contains(term,StringComparison.OrdinalIgnoreCase) ||
            c.Turns.Any(t=>t.Text.Contains(term,StringComparison.OrdinalIgnoreCase)));
        string group="";
        foreach(var c in selection){
            int days=(DateTime.Today-c.Updated.LocalDateTime.Date).Days;
            string label=days switch{<=0=>"Today",1=>"Yesterday",<=7=>"Previous 7 days",<=30=>"Previous 30 days",_=>"Older"};
            if(group!=label){
                group=label;
                History.Children.Add(new TextBlock{Text=group,Foreground=B("Soft"),FontSize=12,Margin=new Thickness(10,12,0,6)});
            }
            var button=new Button{Style=(Style)FindResource("Quiet"),HorizontalContentAlignment=HorizontalAlignment.Stretch,
                Content=new TextBlock{Text=c.Title,TextTrimming=TextTrimming.CharacterEllipsis},ToolTip=c.Title,
                FontSize=14,Foreground=B("Ink"),Padding=new Thickness(9,6,9,6),Margin=new Thickness(0,1,0,1)};
            if(current.Id==c.Id)button.Background=B("Raised");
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
        if(current!=next && current.Turns.Count==0 && (current.Draft.Length>0 || current.PendingImage!=null) &&
            !Sheet.Confirm(this,"Discard this draft?","Your unsent text and photo will be lost.","Discard"))return;
        if(current!=next)pictures.Clear();
        current=next;Draft.Text=current.Draft;Draft.CaretIndex=Draft.Text.Length;
        DisplayImage();
        Web.IsChecked=current.Search??options.SearchDefault;RenderHistory();RenderChat();Controls();Draft.Focus();
    }
    void DeleteChat(object sender,RoutedEventArgs e){
        if(Busy || current.Turns.Count==0 || !Sheet.Confirm(this,"Delete conversation?",
            "This permanently removes the direct chat and its saved photos from this PC.","Delete"))return;
        try{db.Delete(current);history.Remove(current);expanded.Remove(current.Id);OpenConversation(new());}
        catch{SetStatus("Could not delete the conversation. The history list has been kept.",true);}
    }
    void RenameChat(object? sender,RoutedEventArgs? e){
        if(!loaded || Busy || current.Turns.Count==0)return;
        var dialog=new NameSheet(this,current.Title);
        if(dialog.ShowDialog()!=true || dialog.Result==current.Title)return;
        string old=current.Title;
        var updated=current.Updated;
        current.Title=dialog.Result;
        try{
            db.Save(current);history.Remove(current);history.Insert(0,current);
            ThreadTitle.Text=current.Title;RenderHistory();
        }catch{
            current.Title=old;current.Updated=updated;
            SetStatus("Could not save this title.",true);
        }
    }
    void RenderChat(){
        bool empty=current.Turns.Count==0;
        Hero.Visibility=Starters.Visibility=empty?Visibility.Visible:Visibility.Collapsed;
        StopSpeech();
        Rain.Visibility=options.Rain?Visibility.Visible:Visibility.Collapsed;
        ThreadView.Visibility=empty?Visibility.Collapsed:Visibility.Visible;
        Rename.Visibility=Delete.Visibility=empty?Visibility.Collapsed:Visibility.Visible;
        ThreadTitle.Text=empty?"Direct chat":current.Title;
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
    static readonly Regex InlineMarkup=new(@"\*\*([^*\n]+)\*\*|\x60([^\x60\n]+)\x60|(?<!\w)\*([^*\n]+)\*(?!\w)",RegexOptions.CultureInvariant,TimeSpan.FromMilliseconds(75));
    // Plain text runs only. Never interpret model output as HTML, XAML or active links.
    FrameworkElement Prose(string text){
        if(text.Length>48_000 || text.Count(c=>c=='\n')>250)return Selectable(text);
        var doc=new FlowDocument{PagePadding=new Thickness(0),FontFamily=(FontFamily)FindResource("Face"),
            FontSize=options.TextSize,Foreground=B("Ink"),LineHeight=options.TextSize*1.42};
        int runs=0;
        try{
            bool gap=false;
            foreach(var raw in text.Replace("\r\n","\n").Split('\n')){
                var line=raw.TrimEnd();
                if(line.Length==0){gap=true;continue;}
                int heading=0;
                while(heading<line.Length && line[heading]=='#')heading++;
                if(heading>6 || heading==line.Length || line[heading]!=' ')heading=0;
                var para=new Paragraph{Margin=new Thickness(0,doc.Blocks.Count==0?0:gap?13:heading>0?8:1,0,0)};
                gap=false;
                if(heading!=0){
                    para.FontSize=options.TextSize+Math.Max(2,7-heading*2);
                    para.FontWeight=FontWeights.SemiBold;para.LineHeight=para.FontSize*1.4;
                    line=line[(heading+1)..];
                }else if(line.StartsWith("- ") || line.StartsWith("* ")){
                    para.Margin=new Thickness(22,para.Margin.Top+2,0,0);
                    para.TextIndent=-18;
                    para.Inlines.Add(new Run("•  "){Foreground=B("Soft")});line=line[2..];
                }else if(line.StartsWith("> ")){
                    para.BorderThickness=new Thickness(2,0,0,0);para.BorderBrush=B("Edge");
                    para.Padding=new Thickness(12,0,0,0);para.Foreground=B("Soft");line=line[2..];
                }
                int pos=0;
                foreach(Match m in InlineMarkup.Matches(line)){
                    if(++runs>512)return Selectable(text);
                    if(m.Index>pos)para.Inlines.Add(new Run(line[pos..m.Index]));
                    if(m.Groups[1].Success)para.Inlines.Add(new Run(m.Groups[1].Value){FontWeight=FontWeights.Bold});
                    else if(m.Groups[2].Success)para.Inlines.Add(new Run(m.Groups[2].Value){
                        FontFamily=(FontFamily)FindResource("Mono"),Background=B("Raised")});
                    else para.Inlines.Add(new Run(m.Groups[3].Value){FontStyle=FontStyles.Italic});
                    pos=m.Index+m.Length;
                }
                if(pos<line.Length)para.Inlines.Add(new Run(line[pos..]));
                doc.Blocks.Add(para);
            }
        }catch(RegexMatchTimeoutException){return Selectable(text);}
        return new RichTextBox(doc){IsReadOnly=true,IsUndoEnabled=false,IsDocumentEnabled=false,IsReadOnlyCaretVisible=false,
            BorderThickness=new Thickness(0),Padding=new Thickness(0),Background=Brushes.Transparent,Foreground=B("Ink"),
            HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Disabled};
    }
    Button Copy(string text){
        var copy=new Button{Content="Copy",FontSize=13,Style=(Style)FindResource("Quiet"),ToolTip="Copy this message"};
        copy.Click+=(_,_)=>{try{Clipboard.SetText(text);SetStatus("Copied.");}catch{SetStatus("Clipboard is busy.",true);}};
        return copy;
    }
    Button ActionButton(string label,string hint,Action<Button> action){
        var btn=new Button{Content=label,FontSize=13,Style=(Style)FindResource("Quiet"),ToolTip=hint};
        btn.Click+=(_,_)=>action(btn);
        return btn;
    }
    void Reuse(Turn turn){
        if(Busy)return;
        if((Draft.Text.Length>0 || current.PendingImage!=null) &&
            !Sheet.Confirm(this,"Replace draft?","This puts the message in the composer. Any unsent draft and photo will be replaced.","Replace"))return;
        current.PendingImage=turn.Image;
        Draft.Text=turn.Text;Draft.CaretIndex=Draft.Text.Length;
        DisplayImage();Controls();Draft.Focus();
    }
    TextBox? Append(Turn turn,bool waiting=false){
        bool mine=turn.Role=="user";
        var outer=new StackPanel{Margin=new Thickness(0,6,0,14)};
        var content=new StackPanel();
        if(mine && turn.Image!=null){
            if(!pictures.TryGetValue(turn,out var src)){
                src=Picture(turn.Image,400);
                if(src!=null)pictures.Add(turn,src);
            }
            if(src!=null){
                var photo=new Image{Source=src,HorizontalAlignment=HorizontalAlignment.Right,StretchDirection=StretchDirection.DownOnly,
                    MaxHeight=170,MaxWidth=275,Margin=new Thickness(0,3,0,9)};
                AutomationProperties.SetName(photo,"Attached picture");
                content.Children.Add(photo);
            }else content.Children.Add(new TextBlock{Text="Image unavailable",Foreground=B("Soft")});
        }
        TextBox? live=null;
        if(waiting){
            live=Selectable("Working…");live.Foreground=B("Soft");content.Children.Add(live);
        }else if(mine)content.Children.Add(Selectable(turn.Text));
        else{
            string[] chunks=turn.Text.Split(new[]{"\x60\x60\x60"},45,StringSplitOptions.None);
            for(int i=0;i<chunks.Length;i++){
                if(i%2==0){
                    var part=chunks[i].Trim('\n','\r');
                    if(part!="")content.Children.Add(Prose(part));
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
        if(mine)outer.Children.Add(new Border{HorizontalAlignment=HorizontalAlignment.Right,Background=B("Panel"),
            MaxWidth=575,CornerRadius=new CornerRadius(19),Padding=new Thickness(14,11,14,12),Child=content});
        else outer.Children.Add(content);
        if(!waiting){
            var actions=new WrapPanel{HorizontalAlignment=mine?HorizontalAlignment.Right:HorizontalAlignment.Left,
                Margin=new Thickness(0,4,0,1)};
            actions.Children.Add(Copy(turn.Text));
            if(mine)actions.Children.Add(ActionButton("Reuse","Edit this message and any photo in your draft",_=>Reuse(turn)));
            else{
                actions.Children.Add(ActionButton("Read aloud","Read this answer using Windows speech  ·  Esc to stop",button=>Speak(button,turn.Text)));
                if(ReferenceEquals(turn,current.Turns.LastOrDefault()))
                    actions.Children.Add(ActionButton("Retry","Replace this reply with a new answer",b=>RetryReply(b,new RoutedEventArgs())));
                string timing=turn.Seconds>0?$"{turn.Seconds:0.0}s   ·   ":"";
                actions.Children.Add(new TextBlock{Text=timing+turn.Model+(turn.Partial?"   ·   Stopped":""),ToolTip=turn.Model,
                    TextTrimming=TextTrimming.CharacterEllipsis,MaxWidth=265,Margin=new Thickness(8,0,0,0),
                    VerticalAlignment=VerticalAlignment.Center,Foreground=B("Soft"),FontSize=12});
            }
            outer.Children.Add(actions);
        }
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
        string? photo=retry?current.Turns[last].Image:current.PendingImage;
        if(photo!=null && text.Length==0)text="Describe this picture.";
        if(text=="")return;
        if(Privacy.Secret(text)){SetStatus("Remove private credentials before sending.",true);return;}
        if(retry && photo!=null && !Sheet.Confirm(this,"Send the saved photo again?",
            "This sends the last photo and its message to "+model.Label+". Any paired helpers in use may see them. Your current draft stays in the composer.",
            "Retry with photo"))return;
        string? query=null;
        if(photo==null && Web.IsChecked==true){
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
        string beforeTitle=current.Title;
        var beforeSearch=current.Search;
        var beforeDate=current.Updated;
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
                current.Turns.Add(new Turn("user",text,Image:photo));
                db.Save(current);Draft.Clear();current.PendingImage=null;DisplayImage();
            }
            started=true;
            history.Remove(current);history.Insert(0,current);Filter.Clear();
            RenderHistory();RenderChat();
            live=Append(new Turn("assistant","",model.Label),true);timer.Start();
            var historyCopy=current.Turns.ToList();
            var clock=Stopwatch.StartNew();
            var answer=await Task.Run(()=>api.Reply(model.Id,historyCopy,options,sources,queue.Enqueue,run.Token));
            run.Token.ThrowIfCancellationRequested();
            if(Privacy.Secret(answer))throw new Notice("Reply withheld due to possible credentials.");
            current.Turns.Add(new Turn("assistant",answer,model.Label,false,sources,Seconds:clock.Elapsed.TotalSeconds));
            db.Save(current);
            SetStatus($"Saved on this PC   ·   {model.Label}   ·   {answer.Length:N0} characters");
        }catch(Exception err){
            if(!started || retry){
                current.Turns.Clear();current.Turns.AddRange(before);
                current.Title=beforeTitle;current.Search=beforeSearch;current.Updated=beforeDate;
            }
            else if(run.IsCancellationRequested && partial.Length!=0 && !Privacy.Secret(partial.ToString())){
                current.Turns.Add(new Turn("assistant",partial.ToString(),model.Label,true,sources));
                try{db.Save(current);}catch{SetStatus("Could not save the partial answer.",true);return;}
            }
            SetStatus(run.IsCancellationRequested?"Stopped.":Friendly(err)+(photo!=null?" Choose a vision model for pictures.":""),!run.IsCancellationRequested);
        }finally{
            timer.Stop();Finish();
            if(!exiting){RenderChat();RenderHistory();Draft.Focus();}
        }
    }
    void ClosingApp(object? sender,CancelEventArgs e){
        if(Busy && !Sheet.Confirm(this,"Close direct chat?","Stop the current request and close direct chat?","Close")){e.Cancel=true;return;}
        StopSpeech();activityTimer.Stop();
        exiting=true;operation?.Cancel();api.Dispose();
        try{owned.Dispose();}catch{}
    }
}
