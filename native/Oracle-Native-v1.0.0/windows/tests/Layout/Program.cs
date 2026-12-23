using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Reflection;
using OracleWindows;

// No desktop surfaces or servers. Never call Application.Run, Window.Show, or the real startup.
static class Layout
{
    static void Draw(MainWindow window,int width,int height,string name,string? output){
        var visual=(FrameworkElement)window.Content;
        visual.Measure(new Size(width,height));visual.Arrange(new Rect(0,0,width,height));visual.UpdateLayout();
        if(window.IsVisible || window.IsLoaded)throw new Exception("The test must stay offscreen");
        foreach(var c in new FrameworkElement[]{window.Draft,window.Send,window.Models,window.Web,window.SideBar,window.Plus,window.Preview,window.Remove}){
            if(c.Visibility==Visibility.Collapsed || c==window.Remove && window.Preview.Visibility==Visibility.Collapsed)continue;
            var p=c.TranslatePoint(new Point(),visual);
            if(c.ActualWidth<35 || c.ActualHeight<12 || p.X<0 || p.Y<0 || p.X+c.ActualWidth>width+1 || p.Y+c.ActualHeight>height+1)
                throw new Exception("Layout overflow in "+c.Name+" at "+width+", position "+p+" size "+c.RenderSize);
        }
        Save(visual,width,height,name,output);
    }
    static string SampleImage(string folder){
        string path=Path.Combine(folder,"fixture.png");
        var png=new PngBitmapEncoder();
        const int width=2048,height=1024;
        byte[] pixels=new byte[width*height*4];
        for(int y=0;y<height;y++)for(int x=0;x<width;x++){
            int i=4*(y*width+x);
            pixels[i]=(byte)(140+x*100/width);
            pixels[i+1]=(byte)(40+y*200/height);
            pixels[i+2]=(byte)(200-x*140/width);pixels[i+3]=255;
        }
        png.Frames.Add(BitmapFrame.Create(BitmapSource.Create(width,height,96,96,PixelFormats.Bgra32,null,pixels,width*4)));
        using(var file=File.Create(path))png.Save(file);
        var data=Task.Run(()=>MainWindow.EncodePicture(path)).GetAwaiter().GetResult();
        if(!Privacy.Image(data) || MainWindow.Picture(data,320) is not {PixelWidth:320,PixelHeight:160} ||
            MainWindow.Picture("https://example.org/",100)!=null)throw new Exception("Local photo conversion failed.");
        using var stream=new MemoryStream(Convert.FromBase64String(data[Privacy.ImagePrefix.Length..]));
        var frame=new JpegBitmapDecoder(stream,BitmapCreateOptions.None,BitmapCacheOption.OnLoad).Frames[0];
        if(frame.PixelWidth!=1536 || frame.PixelHeight!=768)throw new Exception("Wrong photo bound.");
        File.WriteAllText(path,"This is a file, not a picture");
        try{MainWindow.EncodePicture(path);throw new Exception("Expected invalid picture rejection.");}
        catch(Notice){}
        return data;
    }
    static void SheetLayout(Window window,int width,int height,string name,string? output){
        var visual=(FrameworkElement)window.Content;
        visual.Measure(new Size(width,height));visual.Arrange(new Rect(0,0,width,height));visual.UpdateLayout();
        if(window.IsVisible || window.IsLoaded || visual.ActualWidth<380 || visual.ActualHeight<250)
            throw new Exception("Offscreen sheet failed: "+name);
        Save(visual,width,height,name,output);
    }
    static void Save(FrameworkElement visual,int width,int height,string name,string? output){
        if(output==null)return;
        var bitmap=new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);
        bitmap.Render(visual);
        var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(bitmap));
        using var file=File.Create(Path.Combine(output,name+"-"+width+".png"));
        png.Save(file);
    }
    [STAThread]
    static void Main(string[] args){
        var host=new App{LayoutOnly=true};host.InitializeComponent();
        var root=Directory.CreateTempSubdirectory("preview-layout-");
        try{
            var w=new MainWindow(new Workspace(root.FullName));
            if(w.Title!="Direct chat – Oracle")throw new Exception("Direct chat needs the screen control exclusion suffix.");
            var flags=BindingFlags.Instance|BindingFlags.NonPublic;
            typeof(MainWindow).GetField("loaded",flags)!.SetValue(w,true);
            w.Models.ItemsSource=new Model[]{new("sample","Example local model")};
            w.Models.SelectedIndex=0;
            w.Intro.Text="Ready to chat";
            w.Endpoint.Text="127.0.0.1:8080";
            w.Status.Text="Saved locally   ·   Enter to send   ·   Shift+Enter for a new line";
            string? output=args.Length>0?args[0]:null;
            var render=typeof(MainWindow).GetMethod("OpenConversation",flags)!;
            render.Invoke(w,[new Conversation()]);
            if(w.Web.IsChecked!=true)throw new Exception("Default web search requires visible review");
            Draw(w,790,540,"home",output);Draw(w,1280,800,"home",output);
            var chat=new Conversation{Title="Exploring the evening sky",Search=false};
            chat.Turns.Add(new("user","How do I spot the brightest planets tonight?"));
            chat.Turns.Add(new("assistant","Start just after sunset. Look west for a bright, steady point of light. Planets usually twinkle less than stars.\n\nIf you have binoculars, try Jupiter. Its four brightest moons often appear in a line beside it.","Example local model"));
            ((List<Conversation>)typeof(MainWindow).GetField("history",flags)!.GetValue(w)!).Add(chat);
            render.Invoke(w,[chat]);
            if(w.Web.IsChecked!=false)throw new Exception("Must honor a chat's search opt out.");
            Draw(w,790,540,"chat",output);Draw(w,1280,800,"chat",output);Draw(w,3440,1400,"chat",null);
            var photo=SampleImage(root.FullName);
            var vision=new Conversation{Title="Review a picture",PendingImage=photo};
            vision.Turns.Add(new("user","Where is the brightest part?",Image:photo));
            vision.Turns.Add(new("assistant","## Colour and light\n\nThe **brightest region** is in the lower right.\n\n- Green increases vertically.\n- Blue increases horizontally.","Example vision model",Seconds:1.2));
            render.Invoke(w,[vision]);
            var reply=(StackPanel)w.Messages.Children[1];
            var parts=(StackPanel)reply.Children[0];
            if(parts.Children[0] is not RichTextBox prose || !prose.IsReadOnly || prose.Document.Blocks.Count!=4)
                throw new Exception("Expected selectable, inert formatted answer.");
            if(w.Web.IsEnabled || w.Web.Visibility!=Visibility.Collapsed || !w.Send.IsEnabled || w.Thumbnail.Source==null)
                throw new Exception("Picture review must be visible and web search paused.");
            Draw(w,750,510,"vision",output);Draw(w,1280,800,"vision",output);
            var workspace=new Workspace(root.FullName);
            workspace.Save(vision);
            var saved=workspace.History().Single();
            if(saved.PendingImage!=null || saved.Turns[0].Image!=photo)throw new Exception("Only submitted pictures persist.");
            w.Remove.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if(!w.Web.IsEnabled || w.Web.IsChecked!=true || w.Send.IsEnabled || w.Thumbnail.Source!=null)
                throw new Exception("Removing an image must restore web preference and clear preview.");
            SheetLayout(new NameSheet(w,"A title"),530,320,"rename",output);
            SheetLayout(new OptionsSheet(w,new Options(),false),530,630,"settings",output);
            var review=new SearchSheet(w,"Public sample");
            if(!review.Title.EndsWith(" – Oracle"))throw new Exception("Review sheet needs screen control exclusion suffix.");
            if(review.Query!="Public sample" || review.Skip)throw new Exception("Review the original public terms.");
            SheetLayout(review,530,330,"query",output);
            using var gateway=new Gateway(8080,true);
            var sheet=new MachinesSheet(w,gateway);
            var data=System.Text.Json.JsonSerializer.SerializeToNode(new{version=2,enabled=true,mode="same",pool="auto",rpcSupported=true,
                active=new[]{"Studio Mac"},helpers=new[]{new{id="test-a",name="Studio Mac",enabled=true,online=true,ready=true,
                memoryBytes=64L<<30,models=3,message="Available"}}});
            typeof(MachinesSheet).GetMethod("ShowData",flags)!.Invoke(sheet,[data]);
            SheetLayout(sheet,530,615,"machines",output);
            Console.WriteLine("WPF layouts, image processing and local storage passed. No window displayed.");
        }finally{
            foreach(var file in root.GetFiles())file.Delete();
            root.Delete();
        }
    }
}
