using Microsoft.Web.WebView2.Core;
using OracleWindows;
using System.IO;
using System.Net.Http;
using System.Text.Json;
using System.Windows;

internal static class HostCheck
{
    [STAThread]
    static int Main(string[] args){
        if(args.Length!=1)throw new ArgumentException("Supply a scratch directory for the synthetic workspace.");
        var app=new Application{ShutdownMode=ShutdownMode.OnExplicitShutdown};
        app.Startup+=async (_,_)=>{
            try{
                await Check(Path.GetFullPath(args[0]));
                app.Shutdown(0);
            }catch(Exception ex){
                Console.Error.WriteLine(ex.GetType().Name+" "+ex.Message);app.Shutdown(1);
            }
        };
        return app.Run();
    }
    static async Task Check(string path){
        var service=new OracleService(19483);
        using var http=new HttpClient(new HttpClientHandler{UseCookies=false,UseProxy=false,AllowAutoRedirect=false}){
            Timeout=TimeSpan.FromSeconds(2),MaxResponseContentBufferSize=4096};
        using var mock=JsonDocument.Parse(await http.GetByteArrayAsync(new Uri(service.Root,"api/status")));
        if(mock.RootElement.GetProperty("hardware").GetProperty("text").GetString()!="Local UI preview")
            throw new InvalidOperationException("This check requires the synthetic server.");
        var window=new Workbench(service,path,()=>{}){ShowActivated=false,ShowInTaskbar=false,
            WindowStartupLocation=WindowStartupLocation.Manual,Left=-6000,Top=40,Width=1280,Height=840};
        try{
            window.Show();
            for(int n=0;n<150 && !window.Connected;n++)await Task.Delay(120);
            if(!window.Connected || window.TestSurface?.CoreWebView2 is not {} web)
                throw new Exception("Workspace failed to load. "+window.ConnectionState);
            if(!web.Profile.IsInPrivateModeEnabled || web.Settings.AreHostObjectsAllowed || web.Settings.IsWebMessageEnabled)
                throw new Exception("Browser isolation");
            async Task AssertPage(string expression,string label){
                for(int i=0;i<45;i++){
                    if(await web.ExecuteScriptAsync("Boolean("+expression+")")=="true"){Console.WriteLine("OK "+label);return;}
                    await Task.Delay(120);
                }
                throw new Exception("Failed "+label);
            }
            await AssertPage("document.querySelector('.projects-nav') && document.querySelector('textarea,[contenteditable=true]')","workspace");
            foreach(var section in new[]{"projects","settings","models","machines","council","new"}){
                window.OpenPage(section);
                await AssertPage("location.hash.startsWith('"+OracleService.Section(section)+"')",section);
            }
            await web.ExecuteScriptAsync("location.hash='#/chat/0000000000000001'");
            await AssertPage("document.body.innerText.includes('What can I test in this window?')","fixture conversation");
            await Task.Delay(700);
            await using var image=File.Create(Path.Combine(path,"workspace-sample.png"));
            await web.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,image);
            Console.WriteLine("OK WebView2 workspace and local demo");
        }finally{window.Close();}
    }
}
