using System.IO;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace OracleWindows;

internal sealed class Notice(string text) : Exception(text);

internal sealed record Options(int Port=8080, bool Java=false, double Temperature=.7, int Limit=1024,
    int TextSize=17, bool Rain=true, string Model="",bool SearchDefault=true)
{
    public Options Validate()
    {
        if (Port is <1024 or >65535 || Temperature is <0 or >2 || !double.IsFinite(Temperature) ||
            Limit is <64 or >8192 || TextSize is <13 or >26 || Model is null || Model.Length>512 || Privacy.Secret(Model))
            throw new Notice("Check the port, response length and model settings.");
        return this;
    }
}

internal sealed record Citation(string Title,string Address,string Excerpt);
internal sealed record Turn(string Role,string Text,string Model="",bool Partial=false, Citation[]? Sources=null,string? Image=null,double Seconds=0);
internal sealed class Conversation
{
    public Guid Id {get;init;}=Guid.NewGuid();
    public string Title {get;set;}="New conversation";
    public DateTimeOffset Updated {get;set;}=DateTimeOffset.UtcNow;
    public bool? Search {get;set;}
    public List<Turn> Turns {get;init;}=[];
    [System.Text.Json.Serialization.JsonIgnore] public string Draft {get;set;}="";
    [System.Text.Json.Serialization.JsonIgnore] public string? PendingImage {get;set;}
    [System.Text.Json.Serialization.JsonIgnore]
    public bool Valid => Id!=Guid.Empty && Title is {Length:<=250} && Turns!=null &&
        Turns.All(t=>t!=null && t.Text is {Length:<=1_000_000} && t.Role is "user" or "assistant" &&
            t.Model!=null && (t.Image==null || t.Role=="user" && Privacy.Image(t.Image)) &&
            (t.Sources==null || t.Sources.All(s=>s!=null && s.Address!=null && s.Title!=null && s.Excerpt!=null)));
}
internal static partial class Privacy
{
    public const string ImagePrefix="data:image/jpeg;base64,";
    public static bool Image(string url){
        if(url.Length is <32 or >4_194_304 || !url.StartsWith(ImagePrefix+"/9j/",StringComparison.Ordinal))return false;
        return System.Buffers.Text.Base64.IsValid(url.AsSpan(ImagePrefix.Length));
    }
    [GeneratedRegex(@"(?i)\b(?:password|passwd|access[_ -]?token|api[_ -]?key|authorization|secret|private[_ -]?key)\s*[:=]|\bbearer\s+[a-z\d._-]{8,}|(?:sk-|ghp_|github_pat_|AKIA)[\w-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY")]
    private static partial Regex Sensitive();
    [GeneratedRegex(@"(?i)@|://|\\\\|[a-z]:[\\/]|\b(?:\d{1,3}\.){3}\d{1,3}\b|(?:\d[\s()+.-]*){7}|[\w-]{30,}|\b(?:localhost|www\.)|\b[\w-]+\.(?:local|internal|com|org|dev|net|io|ai)\b|(?:^|\s)/[\w.-]+/")]
    private static partial Regex Personal();
    public static bool Secret(string text)=>Sensitive().IsMatch(text);
    public static bool Public(string text)=>text.Trim().Length is >=2 and <=150 && !text.Any(char.IsControl) && !Secret(text) && !Personal().IsMatch(text);
    public static string Short(string text,int max)
    {
        var s=string.Join(' ',text.Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries));
        if(s.Length<=max)return s;
        int end=max-1;
        if(char.IsHighSurrogate(s[end-1]))end--;
        return s[..end]+"…";
    }
}

internal sealed class Workspace
{
    readonly string folder;
    public int Unreadable {get;private set;}
    public Workspace(string root){folder=Directory.CreateDirectory(root).FullName;}
    string FileFor(Guid id)=>Path.Combine(folder,id.ToString("N")+".json");
    static T Read<T>(string file)
    {
        if(new FileInfo(file).Length>16_777_216 || File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint))
            throw new InvalidDataException();
        return JsonSerializer.Deserialize<T>(File.ReadAllBytes(file))??throw new InvalidDataException();
    }
    static void Write<T>(string path,T value)
    {
        var bytes=JsonSerializer.SerializeToUtf8Bytes(value);
        if(bytes.Length>16_777_216)throw new Notice("This chat has reached its storage limit. Start another conversation.");
        var tmp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        try {
            using(var file=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                file.Write(bytes);file.Flush(true);
            }
            File.Move(tmp,path,true);
        } finally {if(File.Exists(tmp))File.Delete(tmp);}
    }
    string Config=>Path.Combine(folder,"options.json");
    public bool Configured=>File.Exists(Config);
    public Options Settings(){
        try{return File.Exists(Config)?Read<Options>(Config).Validate():new();}
        catch{Unreadable++;return new();}
    }
    public List<Conversation> History(){
        var all=new List<Conversation>();
        foreach(var path in Directory.EnumerateFiles(folder,"*.json")){
            if(!Guid.TryParseExact(Path.GetFileNameWithoutExtension(path),"N",out var key))continue;
            try{
                var item=Read<Conversation>(path);
                if(!item.Valid || item.Id!=key)throw new InvalidDataException();
                all.Add(item);
            }catch{Unreadable++;}
        }
        return all.OrderByDescending(c=>c.Updated).ToList();
    }
    public void Save(Options options)=>Write(Config,options.Validate());
    public void Save(Conversation chat){
        if(!chat.Valid || Privacy.Secret(chat.Title) || chat.Turns.Any(t=>Privacy.Secret(t.Text)))
            throw new Notice("This looks like a private credential. Remove it before saving.");
        chat.Updated=DateTimeOffset.UtcNow;
        Write(FileFor(chat.Id),chat);
    }
    public void Delete(Conversation chat)=>File.Delete(FileFor(chat.Id));
}
