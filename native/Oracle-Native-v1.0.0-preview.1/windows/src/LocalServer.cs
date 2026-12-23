using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;

namespace OracleWindows;

/// <summary>Own only the child launched by this preview. Never discover or terminate external servers.</summary>
internal sealed class LocalServer : IDisposable
{
    Process? child;
    public bool Running=>child is {HasExited:false};
    public int Port {get;private set;}
    static string LocalPath(string path,string suffix){
        if(!Path.IsPathFullyQualified(path) || path.StartsWith('\\') || new Uri(path).IsUnc ||
            !File.Exists(path) || !path.EndsWith(suffix,StringComparison.OrdinalIgnoreCase) ||
            File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint) ||
            new DriveInfo(Path.GetPathRoot(path)!).DriveType==DriveType.Network)
            throw new Notice("Select a trusted local llama-server.exe and a local GGUF file.");
        return Path.GetFullPath(path);
    }
    internal static ProcessStartInfo Command(string program,string gguf,int port){
        if(!string.Equals(Path.GetFileName(program),"llama-server.exe",StringComparison.OrdinalIgnoreCase))
            throw new Notice("Choose llama-server.exe from a trusted llama.cpp installation.");
        var launch=new ProcessStartInfo(program){UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Path.GetDirectoryName(program)!};
        foreach(var key in launch.Environment.Keys.ToArray())
            if(key.StartsWith("LLAMA_",StringComparison.OrdinalIgnoreCase) || key.Contains("TOKEN",StringComparison.OrdinalIgnoreCase) ||
               key.Contains("SECRET",StringComparison.OrdinalIgnoreCase) || key.Contains("KEY",StringComparison.OrdinalIgnoreCase) ||
               key.Contains("PASSWORD",StringComparison.OrdinalIgnoreCase))launch.Environment.Remove(key);
        foreach(var arg in new[]{"--host","127.0.0.1","--port",port.ToString(),"--offline","--no-webui",
            "--log-disable","--parallel","1","--ctx-size","8192","--model",gguf,"--alias","oracle-local"})
            launch.ArgumentList.Add(arg);
        return launch;
    }
    public async Task<Gateway> Start(string program,string model,CancellationToken token){
        if(Running)throw new Notice("Unload your current GGUF before loading another.");
        var command=LocalPath(program,".exe");var gguf=LocalPath(model,".gguf");
        using(var listener=new TcpListener(IPAddress.Loopback,0)){
            listener.Start();
            Port=((IPEndPoint)listener.LocalEndpoint).Port;
        }
        child=Process.Start(Command(command,gguf,Port))??throw new Notice("Could not launch llama.cpp.");
        var api=new Gateway(Port);
        try{
            while(Running){
                token.ThrowIfCancellationRequested();
                try{
                    var choices=await api.Models(token);
                    if(Running && choices.Any(m=>m.Id=="oracle-local"))return api;
                }catch(Exception ex)when(ex is HttpRequestException or Notice or OperationCanceledException){}
                await Task.Delay(500,token);
            }
            throw new Notice("llama-server closed. Check the executable, free memory and GGUF compatibility.");
        }catch{api.Dispose();Dispose();throw;}
    }
    public void Dispose(){
        if(child==null)return;
        try{if(!child.HasExited)child.Kill();}catch(InvalidOperationException){}
        finally{child.Dispose();child=null;}
    }
}
