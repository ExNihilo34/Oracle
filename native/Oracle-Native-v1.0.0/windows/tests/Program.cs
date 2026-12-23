using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json.Nodes;
using OracleWindows;

internal sealed class Fake(Func<HttpRequestMessage,CancellationToken,Task<HttpResponseMessage>> respond):HttpMessageHandler
{
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)=>respond(request,token);
}

static class Tests
{
    static int checks;
    static void Verify(bool value,string what){
        if(!value)throw new Exception("Failed "+what);
        checks++;
    }
    static async Task Reject<T>(Func<Task> action,string check) where T:Exception{
        try{await action();}catch(T){checks++;return;}throw new Exception("Expected refusal "+check);
    }
    static HttpResponseMessage Reply(string value,string media="application/json")=>new(HttpStatusCode.OK){
        Content=new StringContent(value,Encoding.UTF8,media)
    };
    static void Storage(){
        string root=Directory.CreateTempSubdirectory("windows-oracle-fixture-").FullName;
        try{
            var storage=new Workspace(root);
            Verify(storage.History().Count==0,"empty storage");
            var prefs=storage.Settings();
            Verify(!prefs.Java && prefs.Port==8080 && prefs.Model=="","private defaults");
            Verify(prefs.SearchDefault,"search review starts enabled");
            storage.Save(prefs with{Java=true,TextSize=20,Model="one",SearchDefault=false});
            Verify(!new Workspace(root).Settings().SearchDefault,"search opt out persists");
            Verify(new Workspace(root).Settings().Java && storage.Settings().TextSize==20,"preferences");
            var chat=new Conversation{Title="Night sky",Draft="ephemeral",Search=false};
            chat.Turns.Add(new("user","What is a nebula?"));
            chat.Turns.Add(new("assistant","Gas and dust.","one",true,[new Citation("Example","https://example.org/","Test")]));
            storage.Save(chat);
            var reopened=new Workspace(root).History().Single();
            Verify(reopened.Search==false,"per-chat search override");
            Verify(reopened.Id==chat.Id && reopened.Turns[1].Partial && reopened.Turns[1].Sources![0].Title=="Example","round trip");
            Verify(reopened.Draft=="" && !File.ReadAllText(Directory.GetFiles(root).Single(f=>!f.EndsWith("options.json"))).Contains("ephemeral"),"draft remains in memory");
            chat.Title="Another title";storage.Save(chat);
            Verify(storage.History().Single().Title=="Another title","atomic replacement");
            string broken=Path.Combine(root,Guid.NewGuid().ToString("N")+".json");
            File.WriteAllText(broken,"{");
            var fresh=new Workspace(root);
            Verify(fresh.History().Count==1 && fresh.Unreadable==1 && File.ReadAllText(broken)=="{","broken record stays untouched");
            storage.Delete(chat);
            Verify(storage.History().Count==0 && File.Exists(broken),"delete exact local record");
        }finally{
            foreach(string file in Directory.EnumerateFiles(root))File.Delete(file);
            Directory.Delete(root);
        }
    }
    static async Task Loopback(){
        using var listener=new TcpListener(IPAddress.Loopback,0);listener.Start();
        int port=((IPEndPoint)listener.LocalEndpoint).Port;
        using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(10));
        using var api=new Gateway(port);
        async Task Serve(){
            using var peer=await listener.AcceptTcpClientAsync(timeout.Token);
            using var io=peer.GetStream();
            using var reader=new StreamReader(io);
            string first=(await reader.ReadLineAsync(timeout.Token))!;
            Verify(first.StartsWith("GET /v1/models "),"local route");
            while(!string.IsNullOrEmpty(await reader.ReadLineAsync(timeout.Token))){}
            await io.WriteAsync(Encoding.UTF8.GetBytes("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: application/json\r\n\r\n{\"data\":[{\"id\":\"alpha\"},{\"id\":\"alpha\"}]}"),timeout.Token);
        }
        var service=Serve();
        Verify((await api.Models(timeout.Token)).Single().Id=="alpha","actual loopback transport");
        await service;
    }
    static async Task Main(){
        var service=new OracleService(8484);
        Verify(service.Page(service.Start.AbsoluteUri) && service.Start.Fragment=="#/new","desktop launch route");
        Verify(service.Page("http://127.0.0.1:8484/#/projects"),"workspace navigation");
        Verify(service.Page("http://127.0.0.1:8484/index.html?w=app#/new"),"workspace reload");
        foreach(var invalid in new[]{"http://127.0.0.1:18484/","http://127.0.0.1:8484/api/status",
            "http://127.0.0.1:8484/?to=other","http://localhost:8484/","https://127.0.0.1:8484/",
            "http://user@127.0.0.1:8484/","file:///any","data:text/html,test","https://example.org/"})
            Verify(!service.Page(invalid),"reject non-workspace page");
        Verify(service.Export("blob:http://127.0.0.1:8484/"+Guid.NewGuid()),"local Blob");
        Verify(!service.Export("blob:http://127.0.0.1:8485/"+Guid.NewGuid()),"foreign Blob");
        Verify(!service.Export("https://example.org/setup.exe"),"external download");
        Verify(OracleService.External("https://example.org/doc") && !OracleService.External("file:///x") &&
            !OracleService.External("https://user@example.org/"),"links opened only after native confirmation");
        foreach(string page in new[]{"projects","models","machines","voice","council","settings","downloads"})
            Verify(OracleService.Section(page)?.StartsWith("#/")==true,"known destination");
        Verify(OracleService.Section("other")==null,"unknown workspace command ignored");
        Verify(OracleService.Identify("{\"app\":\"oracle\",\"version\":\"3.5.0\"}"u8.ToArray())=="3.5.0","reference version");
        Verify(OracleService.Identify("{\"app\":\"oracle\",\"version\":\"2.157.0\"}"u8.ToArray())==null,"standalone Java stays separate");
        Verify(OracleService.Identify("invalid"u8.ToArray())==null,"non-Oracle response");
        Verify(OracleService.Identify(new byte[4097])==null,"bounded discovery");
        Storage();
        await Loopback();
        var turns=new List<Turn>{new("user","How tall is the peak?")};
        var plain=new Options();
        int probes=0;
        using var discovery=new Fake((req,_)=>{
            Verify(req.Method==HttpMethod.Get && req.RequestUri!.AbsoluteUri=="http://127.0.0.1:18484/api/ping","fixed Java discovery");
            probes++;return Task.FromResult(Reply("{\"app\":\"oracle\"}"));
        });
        Verify(!(await Gateway.FirstRun(plain,true,discovery)).Java && probes==0,"respect explicit local connection");
        Verify((await Gateway.FirstRun(plain,false,discovery)).Java && probes==1,"new install uses verified Java");
        Verify(!(await Gateway.FirstRun(plain,false,new Fake((_,_)=>Task.FromResult(Reply("{}"))))).Java,"unrecognized service ignored");
        var fallback=await Gateway.FirstRun(plain,false,new Fake((_,_)=>Task.FromResult(Reply("{}"))),()=>Task.FromResult(true));
        Verify(!fallback.Java && fallback.Port==8484,"fall back to a verified original workspace");
        Verify(Gateway.Exclusions(new JsonArray("hidden","back"),new(){["back"]=true,["off"]=false})
            .SequenceEqual(new[]{"hidden","off"}),"preserve absent machine exclusions");
        var events=new List<string>();
        var ct=CancellationToken.None;
        using var api=new Gateway(8080,false,new Fake(async(req,token)=>{
            Verify(req.RequestUri!.Host=="127.0.0.1" && req.RequestUri.Port==8080 && req.Method==HttpMethod.Post,"loopback only");
            Verify(req.Headers.Authorization==null,"no authorization header");
            var sent=JsonNode.Parse(await req.Content!.ReadAsStringAsync(token))!;
            Verify(sent["stream"]!.GetValue<bool>() && sent["model"]!.ToString()=="small","streaming model");
            Verify(sent["oracle_helpers"]==null,"never send helper flags directly");
            Verify(sent["messages"]![0]!["content"]!.ToString()==turns[0].Text,"user text");
            return Reply(": keep-alive\r\n\r\ndata: {\"choices\":[{\"delta\":{\"reasoning_content\":\"internal\"}}]}\n\n"+
                "data: {\"choices\":[{\"delta\":{\"content\":\"First \"}}]}\r\n\r\n"+
                "data: {\"choices\":[{\"delta\":{\"content\":\"Ω\"}}]}\n\ndata: [DONE]\n\n","text/event-stream");
        }));
        var reply=await api.Reply("small",turns,plain,[],events.Add,ct);
        Verify(reply=="First Ω" && events.Count==2,"Unicode SSE and private reasoning");
        string jpeg=Privacy.ImagePrefix+"/9j/AAAB/9k=";
        var photoTurn=new Turn("user","Show me the horizon",Image:jpeg);
        int sentCount=0;
        using var vision=new Gateway(8080,false,new Fake(async(req,token)=>{
            var sent=JsonNode.Parse(await req.Content!.ReadAsStringAsync(token))!;
            var content=sent["messages"]![0]!["content"]!;
            if(++sentCount==1){
                Verify(content[0]!["type"]!.ToString()=="text" && content[0]!["text"]!.ToString()==photoTurn.Text,"vision prompt");
                Verify(content[1]!["type"]!.ToString()=="image_url" && content[1]!["image_url"]!["url"]!.ToString()==jpeg,"vision image bytes");
            }else Verify(content.ToString()==photoTurn.Text && !sent.ToString().Contains(jpeg),"follow-up only sends text");
            return Reply("{\"choices\":[{\"message\":{\"content\":\"Here\"}}]}");
        }));
        await vision.Reply("vision",[photoTurn],plain,[],_=>{},ct);
        await vision.Reply("vision",[photoTurn,new Turn("assistant","Here"),new Turn("user","And now?")],plain,[],_=>{},ct);
        foreach(string invalid in new[]{"https://example.org/test.jpg","file:///example.jpg",Privacy.ImagePrefix+"/9j/!!BAD==="}){
            await Reject<Notice>(()=>vision.Reply("vision",[photoTurn with{Image=invalid}],plain,[],_=>{},ct),"invalid data URL");
        }
        Verify(sentCount==2,"reject untrusted image input before sending");
        using var interrupted=new Gateway(8080,false,new Fake((_,_)=>Task.FromResult(Reply(
            "data: {\"choices\":[{\"delta\":{\"content\":\"unfinished\"}}]}\n\n","text/event-stream"))));
        await Reject<Notice>(()=>interrupted.Reply("small",turns,plain,[],_=>{},ct),"incomplete reply");
        using var cancelled=new Gateway(8080,false,new Fake(async(_,token)=>{await Task.Delay(3000,token);return Reply("{}");}));
        using(var stop=new CancellationTokenSource(25))
            await Reject<OperationCanceledException>(()=>cancelled.Reply("small",turns,plain,[],_=>{},stop.Token),"stop");
        using var ordinary=new Gateway(8080,false,new Fake((_,_)=>Task.FromResult(Reply("{\"choices\":[{\"message\":{\"content\":\"Plain\"}}]}"))));
        Verify(await ordinary.Reply("small",turns,plain,[],_=>{},ct)=="Plain","non-streaming server");
        int external=0;
        using var search=new Gateway(8080,false,new Fake((req,_)=>{
            external++;
            Verify(req.RequestUri!.GetLeftPart(UriPartial.Path)=="https://www.bing.com/search" &&
                req.RequestUri.Query.EndsWith("mountain%20heights") && req.Content==null,"approved search terms only");
            return Task.FromResult(Reply("<rss><channel><item><title>Mountain range</title><description>Public excerpt</description><link>https://example.org/peak?x=1</link></item>"+
                "<item><link>file:///example</link><description>unsafe</description></item></channel></rss>","application/rss+xml"));
        }));
        foreach(string query in new[]{"127.0.0.1:80","user@example.org","https://example.org/private",@"C:\test","555-555-1234"})
            await Reject<Notice>(()=>search.Search(query,ct),"private query");
        var sources=await search.Search("mountain heights",ct);
        Verify(external==1 && sources.Single().Address=="https://example.org/peak","bounded public references");
        int writes=0;
        using var java=new Gateway(8080,true,new Fake(async(req,token)=>{
            Verify(req.RequestUri!.IsLoopback && req.RequestUri.Port==18484,"fixed Java bridge");
            switch(req.RequestUri.AbsolutePath){
                case "/api/ping":return Reply("{\"app\":\"oracle\"}");
                case "/v1/chat/completions":
                    var chat=JsonNode.Parse(await req.Content!.ReadAsStringAsync(token))!;
                    Verify(chat["oracle_helpers"]!.GetValue<bool>(),"Java helper routing");
                    return Reply("{\"choices\":[{\"message\":{\"content\":\"Routed\"}}]}");
                case "/api/models":return Reply("{\"models\":[{\"id\":\"remote-a\",\"name\":\"Helper model\"}]}");
                case "/api/machines/refresh":Verify(req.Method==HttpMethod.Post && await req.Content!.ReadAsStringAsync(token)=="{}","explicit helper refresh");break;
                case "/api/machines":
                    if(req.Method==HttpMethod.Put){
                        writes++;
                        var body=JsonNode.Parse(await req.Content!.ReadAsStringAsync(token))!;
                        Verify(body["disabled"]![0]!.ToString()=="helper-two" && body["version"]!.GetValue<int>()==4,"machine version and exact helper");
                    }break;
                default:throw new Exception("Unexpected Java route");
            }
            return Reply("{\"version\":4,\"helpers\":[]}");
        }));
        Verify((await java.Models(ct)).Single().Label=="Helper model","Java catalog");
        Verify((await java.OracleHome(ct)).AbsoluteUri=="http://127.0.0.1:18484/","verified local Oracle home");
        await Reject<Notice>(()=>api.OracleHome(ct),"non-Java connection cannot open as Oracle");
        Verify(await java.Reply("remote-a",turns,plain,[],_=>{},ct)=="Routed","Java reply");
        await java.Machines(false,null,ct);await java.Machines(true,null,ct);
        await java.Machines(false,new{enabled=true,mode="same",pool="auto",disabled=new[]{"helper-two"},version=4},ct);
        Verify(writes==1,"one explicit write");
        var launch=LocalServer.Command("llama-server.exe","model with spaces.gguf",3456);
        Verify(!launch.UseShellExecute && launch.CreateNoWindow && launch.ArgumentList.Contains("--offline") &&
            launch.ArgumentList.Contains("127.0.0.1") && launch.ArgumentList.Contains("model with spaces.gguf"),"shell-free launcher");
        Console.WriteLine($"Passed {checks} synthetic checks. Only a private temporary folder and a loopback fixture were used.");
    }
}
