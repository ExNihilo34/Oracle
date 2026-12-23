package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.atomic.*;
import java.util.concurrent.*;
import static oracle.Util.*;

/** Integration from the settings route through the model exchange and local memory relay.
 * The pairing directory and the helper are in-memory fixtures. No discovery or configuration is read.
 */
public final class MachinesTest {
    private static final String TAG="b13560", TEXT="toy-Q4_K_M", IMAGE="large-Q5_K_M", COLD="sleeping-Q6_K";
    private static final long GIB=1L<<30;
    private static void check(boolean condition,String label){if(!condition)throw new AssertionError(label);}
    private static byte[] bytes(String value){return value.getBytes(StandardCharsets.UTF_8);}
    private static String line(InputStream in)throws IOException{
        ByteArrayOutputStream out=new ByteArrayOutputStream();
        while(out.size()<4096){
            int b=in.read();if(b<0)throw new EOFException();
            if(b=='\r'){check(in.read()=='\n',"HTTP line end");return out.toString("US-ASCII");}
            out.write(b);
        }
        throw new IOException("Line too long");
    }
    private static final class Peer implements MachineTransport.Peer {
        final String id;
        final AtomicInteger calls=new AtomicInteger(),loads=new AtomicInteger(),replies=new AtomicInteger(),probes=new AtomicInteger();
        volatile boolean liveBusy, missing, unavailable, coldLoaded, statusBusy, pending;
        volatile String requested="",answer="",tag=TAG;
        volatile boolean failed;
        Peer(int n){id=String.format(Locale.ROOT,"%012x%020x",n,n);}
        public String id(){return id;}
        public String name(){return "Fixture "+id.substring(11,12);}
        public boolean hasRouter(){return true;}
        public JsonObject status(String build){
            calls.incrementAndGet();requested=build;
            return obj("lend",true,"busy",statusBusy,"engine",obj("readyTag",tag),
                    "router",obj("running",true),"memory",obj("kind","gpu+ram","bytes",30*GIB,
                            "gpuBytes",10*GIB,"lentRamBytes",20*GIB,"gpuOnly",true,"ramFirst",true));
        }
        public JsonObject live()throws IOException{
            calls.incrementAndGet();probes.incrementAndGet();
            if(unavailable)throw new IOException("Synthetic reading unavailable");
            return obj("busy",liveBusy,"loaded",missing?new String[0]:new String[]{TEXT,IMAGE});
        }
        public void authorize(OutputStream out)throws IOException {
            out.write(bytes("X-Synthetic-Peer: local\r\n"));
        }
        private JsonObject models(){
            return obj("data",new Object[]{
                obj("id",TEXT,"status",obj("value","loaded","args",new String[]{"-m","omitted-path"}),
                    "context_length",8192,"size",4*GIB),
                obj("id",IMAGE,"status","loaded","size",9*GIB,"architecture",obj("input_modalities",new String[]{"text","image"})),
                obj("id",COLD,"status",coldLoaded?"loaded":"unloaded","size",16*GIB),
                obj("id",TEXT,"status","loaded"),obj("id","../omitted-path","status","loaded"),obj("id","")});
        }
        public void bridge(Socket s,String service,String build,boolean gpuOnly)throws IOException{
            calls.incrementAndGet();
            try{
                check(s.getLocalAddress().isLoopbackAddress() && s.getInetAddress().isLoopbackAddress(),"Local pair");
                s.setSoTimeout(4000);
                DataInputStream in=new DataInputStream(s.getInputStream());
                OutputStream out=s.getOutputStream();
                if(service.equals("rpc")){
                    check(TAG.equals(build) && gpuOnly && in.read()==41,"Expected GPU-only RPC");
                    out.write(42);out.flush();return;
                }
                check("router".equals(service) && build.isEmpty() && !gpuOnly,"Router tunnel");
                String first=line(in);
                int n=0,auth=0;
                for(String h;!(h=line(in)).isEmpty();){
                    if(h.startsWith("Content-Length: "))n=Integer.parseInt(h.substring(16));
                    if(h.equals("X-Synthetic-Peer: local"))auth++;
                }
                check(auth==1 && n>=0 && n<=4096,"Bounded helper request and authorization");
                byte[] raw=new byte[n];in.readFully(raw);
                JsonObject request=n==0?obj():parse(new StringReader(new String(raw,StandardCharsets.UTF_8)));
                String type="application/json",payload;
                if(first.equals("GET /models HTTP/1.1"))payload=GSON.toJson(models());
                else if(first.equals("POST /models/load HTTP/1.1")){
                    check(COLD.equals(str(request,"model","")),"Only explicitly selected unloaded model may load");
                    loads.incrementAndGet();coldLoaded=true;payload="{}";
                }else{
                    check(first.equals("POST /v1/chat/completions HTTP/1.1"),"Unexpected route");
                    answer=str(request,"model","");
                    check((answer.equals(TEXT)||answer.equals(COLD)) && bool(request,"stream",false),"Helper sees inner id");
                    check(request.getAsJsonArray("messages").size()==1,"Synthetic request messages");
                    replies.incrementAndGet();type="text/event-stream";
                    payload="data: {\"choices\":[{\"delta\":{\"content\":\"Hello\"}}]}\n\ndata: [DONE]\n\n";
                }
                out.write(bytes("HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Type: "+type+
                        "\r\nContent-Length: "+bytes(payload).length+"\r\n\r\n"));
                out.write(bytes(payload));out.flush();
            }catch(RuntimeException | AssertionError e){failed=true;throw new IOException("Unexpected fixture request.");}
        }
    }
    private static JsonObject settings(int version,boolean enabled,String mode,String pool,Peer ignored){
        return obj("version",version,"enabled",enabled,"mode",mode,"pool",pool,"disabled",
                ignored==null?new String[0]:new String[]{ignored.id()});
    }
    private static JsonObject api(HttpServer server,String method,String path,JsonObject payload,int expected)throws Exception{
        try(Socket c=new Socket(Proxy.NO_PROXY)){
            c.connect(server.getAddress(),2000);c.setSoTimeout(12000);
            String body=payload==null?"":GSON.toJson(payload);
            String request=method+" "+path+" HTTP/1.1\r\nHost: 127.0.0.1:"+server.getAddress().getPort()
                    +"\r\nConnection: close\r\nContent-Type: application/json\r\nContent-Length: "
                    +bytes(body).length+"\r\n\r\n"+body;
            c.getOutputStream().write(bytes(request));
            DataInputStream in=new DataInputStream(c.getInputStream());
            check(line(in).startsWith("HTTP/1.1 "+expected+" "),"Unexpected status on "+method+" "+path);
            int size=-1;
            for(String h;!(h=line(in)).isEmpty();)
                if(h.toLowerCase(Locale.ROOT).startsWith("content-length: "))size=Integer.parseInt(h.substring(16));
            check(size>0 && size<=16384,"Bounded settings response");
            byte[] result=new byte[size];in.readFully(result);
            return parse(new StringReader(new String(result,StandardCharsets.UTF_8)));
        }
    }
    private static void endpoints(Machines machines,Peer first,Peer second)throws Exception {
        String path="/api/machines";
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),2);
        server.createContext(path,x->{
            Request r=new Request(x);
            try{r.validate();if(!machines.handle(r))r.error(404,"Unknown route");}
            catch(Problem problem){r.error(problem.code,"Invalid request");}
            finally{x.close();}
        });
        server.start();
        try{
            JsonObject initial=api(server,"GET",path,null,200);
            check(!bool(initial,"enabled",true) && num(initial,"version",-1)==0 &&
                    initial.getAsJsonArray("helpers").size()==2 && machines.remotes().isEmpty(),"Default off");
            api(server,"POST",path+"/refresh",obj(),200);
            api(server,"GET",path+"/refresh",null,405);
            api(server,"POST",path,obj(),405);
            api(server,"PUT",path,settings(0,true,"unrecognized","auto",second),400);
            JsonObject invalid=settings(0,true,"same","auto",second);invalid.add("disabled",GSON.toJsonTree(new String[]{"invalid"}));
            api(server,"PUT",path,invalid,400);
            check(first.calls.get()==0 && second.calls.get()==0,"No peer calls before consent");
            JsonObject enable=settings(0,true,"same","auto",second);
            JsonObject active=api(server,"PUT",path,enable,200);
            check(num(active,"version",0)==1 && bool(active,"enabled",false) && "same".equals(machines.mode()),"Saved sharing");
            check(active.getAsJsonArray("helpers").get(0).getAsJsonObject().get("ready").getAsBoolean(),"Matching RPC build");
            check(first.requested.equals(TAG) && first.calls.get()>0 && second.calls.get()==0,"Disabled peer untouched");
            int before=first.calls.get();
            api(server,"PUT",path,enable,409);
            check(first.calls.get()==before && second.calls.get()==0,"Stale write not applied");
        }finally{server.stop(0);}
    }
    private static void run(Machines machines,Machines.Remote remote)throws Exception{
        AtomicBoolean callback=new AtomicBoolean();
        machines.run(remote,obj("stream",true,"model",remote.id,"messages",
                new Object[]{obj("role","user","content","Say hello.")}),new AtomicBoolean(),response->{
            check(machines.view().getAsJsonArray("active").size()==1,"Running helper shown");
            check(machines.overflow(TEXT,false)==null,"Avoid routing into our own active helper");
            BufferedReader events=new BufferedReader(new InputStreamReader(response,StandardCharsets.UTF_8));
            String first=events.readLine();
            check(first.startsWith("data: ") && first.contains("Hello"),"SSE reply");
            check(events.readLine().isEmpty() && "data: [DONE]".equals(events.readLine()),"SSE completion");
            callback.set(true);
        });
        check(callback.get() && machines.view().getAsJsonArray("active").size()==0,"Reply cleaned up");
    }
    private static void routing(Machines m,Peer p,Peer second)throws Exception {
        check(m.remotes().size()==3 && m.remote(TEXT)==null,"Usable and unique remote identifiers");
        String suffix="@"+p.id().substring(0,12);
        Machines.Remote text=m.remote(TEXT+suffix),image=m.remote(IMAGE+suffix),cold=m.remote(COLD+suffix);
        check(text!=null && text.loaded && !text.vision && image.vision && !cold.loaded,"Model metadata");
        check(text.context==8192 && !text.description(false).toString().contains("omitted-path"),"Hide remote file paths");
        check(TEXT.equals(Machines.base(TEXT+"-00001-of-00003.gguf")),"Split GGUF name");
        check(m.overflow("toy-q4_k_m",false)==text && m.overflow(TEXT,true)==null,"Case-insensitive same model and images");
        check(m.overflow("toy-Q8_0",false)==null && m.overflow(COLD,false)==null,"Respect quantization and loaded state");
        check(p.loads.get()==0,"No automatic model loading");
        p.liveBusy=true;check(m.overflow(TEXT,false)==null,"Already busy");p.liveBusy=false;
        p.missing=true;check(m.overflow(TEXT,false)==null,"Missing from live list");p.missing=false;
        p.unavailable=true;check(m.overflow(TEXT,false)==null,"Unknown availability");p.unavailable=false;
        run(m,text);check(p.answer.equals(TEXT) && p.loads.get()==0,"Warm chat");
        run(m,cold);check(p.answer.equals(COLD) && p.loads.get()==1,"Explicit cold model load");
        m.run(text,obj(),new AtomicBoolean(true),r->{throw new AssertionError("Cancelled callback");});
        check(p.replies.get()==2 && m.view().getAsJsonArray("active").size()==0,"Cancel before sending");
        m.configure(settings(1,true,"any","auto",second));
        check(m.overflow(TEXT,false).inner.equals(TEXT),"Same model ranks first");
        check(m.overflow("other",true).inner.equals(IMAGE),"Eligible image alternative");
        check(m.overflow("other",false).inner.equals(IMAGE),"Largest live model only");
        p.statusBusy=true;m.refresh();check(m.overflow(TEXT,false)==null,"Helper reports memory in use");p.statusBusy=false;
        m.refresh();
    }
    private static void memory(Machines m,Peer p,Peer second)throws Exception{
        m.hardware=()->obj("gpus",new Object[]{obj("vramBytes",8*GIB)});
        List<String> args=new ArrayList<>();
        check(!m.addArguments(args,3*GIB,8192) && args.isEmpty(),"Fits locally");
        p.tag="b13400";m.refresh();
        check(!m.addArguments(args,10*GIB,8192) && args.isEmpty(),"Incompatible RPC build excluded");
        p.tag=TAG;m.refresh();
        check(m.addArguments(args,10*GIB,8192) && args.size()==2 && args.get(0).equals("--rpc"),"GPU-only loan");
        check(m.overflow(TEXT,false)==null && m.view().getAsJsonArray("active").size()==1,"Active lender excluded");
        String ep=args.get(1);check(ep.matches("127\\.0\\.0\\.1:[0-9]{1,5}"),"Local-only RPC endpoint");
        try(Socket s=new Socket(Proxy.NO_PROXY)){
            s.connect(new InetSocketAddress("127.0.0.1",Integer.parseInt(ep.substring(ep.indexOf(':')+1))),1500);
            s.setSoTimeout(2500);s.getOutputStream().write(41);check(s.getInputStream().read()==42,"RPC echo");
        }
        m.release();check(m.view().getAsJsonArray("active").size()==0,"Release loan");
        args.clear();
        check(m.addArguments(args,20*GIB,8192) && args.contains("--fit-target") && args.contains("5120,1024"),"RAM fit target");
        Machines.Remote prior=m.remote(TEXT+"@"+p.id().substring(0,12));
        m.configure(settings(2,false,"any","auto",second));
        int calls=p.calls.get();
        check(m.view().getAsJsonArray("active").size()==0 && m.remotes().isEmpty(),"Disable removes backing resources");
        try{m.run(prior,obj(),new AtomicBoolean(),r->{});throw new AssertionError("Stale routing");}catch(IOException expected){}
        m.refresh();
        check(!m.addArguments(new ArrayList<>(),48*GIB,8192) && m.overflow(TEXT,false)==null &&
                p.calls.get()==calls && second.calls.get()==0,"No new requests when off");
    }
    private static void concurrentReply(Path scratch)throws Exception {
        Peer helper=new Peer(3);
        HttpServer local=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        CountDownLatch started=new CountDownLatch(1),done=new CountDownLatch(1);
        local.createContext("/v1/models",x->{
            byte[] data=bytes("{\"data\":[{\"id\":\""+TEXT+"\"}]}");
            x.sendResponseHeaders(200,data.length);x.getResponseBody().write(data);x.close();
        });
        local.createContext("/v1/chat/completions",x->{
            started.countDown();
            try{done.await(8,TimeUnit.SECONDS);}catch(InterruptedException e){Thread.currentThread().interrupt();}
            byte[] data=bytes("data: [DONE]\n\n");
            x.sendResponseHeaders(200,data.length);x.getResponseBody().write(data);x.close();
        });
        local.start();
        System.setProperty("oracle.backend","http://127.0.0.1:"+local.getAddress().getPort());
        ExecutorService pool=Executors.newSingleThreadExecutor();
        try(Machines machines=new Machines(scratch,"",()->Collections.singletonList(helper));
            Engine engine=new Engine(scratch,machines)){
            machines.configure(settings(num(machines.view(),"version",0),true,"same","auto",new Peer(2)));
            JsonObject request=obj("model",TEXT,"messages",new Object[]{obj("role","user","content","test")});
            Future<?> first=pool.submit(()->{engine.generate(request,x->{},new AtomicBoolean());return null;});
            check(started.await(3,TimeUnit.SECONDS),"First request reached local model");
            AtomicInteger chunks=new AtomicInteger();
            AtomicReference<String> route=new AtomicReference<>();
            try{
                engine.generateRouted(request,x->chunks.incrementAndGet(),new AtomicBoolean(),r->route.set(r.inner));
                check(!first.isDone() && helper.replies.get()==1 && TEXT.equals(route.get()) && chunks.get()==1,
                        "Concurrent reply dispatched to exact model while first still local");
                check(TEXT.equals(str(engine.models(),"current","")),"Overflow left local model selected");
            }finally{done.countDown();}
            first.get(3,TimeUnit.SECONDS);
            JsonObject selected=request.deepCopy();
            selected.addProperty("model",machines.remotes().get(0).id);
            try{engine.generateIsolated(selected,x->{},new AtomicBoolean());throw new AssertionError("Private isolation");}
            catch(Problem problem){check(problem.code==409 && helper.replies.get()==1,"No helper routing from paired text");}
            check(Machines.base("Test Model-Q4_K_M-00001-of-00003.gguf").equals("Test-Model-Q4_K_M"),"Shard id");
            check(Machines.base(String.join("",Collections.nCopies(102,"s"))+"Q4.gguf").isEmpty(),"No truncated ids");
        }finally{
            done.countDown();pool.shutdownNow();local.stop(0);System.clearProperty("oracle.backend");
        }
    }
    public static void main(String[] args)throws Exception {
        Peer first=new Peer(1),second=new Peer(2);
        Machines.Directory directory=()->Arrays.asList(first,second);
        Path scratch=Files.createTempDirectory("oracle-test-borrow-");
        try{
            try(Machines machines=new Machines(scratch,TAG,directory)){
                endpoints(machines,first,second);routing(machines,first,second);memory(machines,first,second);
            }
            int before=first.calls.get();
            try(Machines restored=new Machines(scratch,"",directory)){
                restored.refresh();check(num(restored.view(),"version",-1)==3 && first.calls.get()==before,"Restored disabled settings");
                restored.configure(settings(3,true,"off","auto",second));
                check(!bool(restored.view(),"rpcSupported",true) && first.requested.isEmpty(),"Passive router without RPC build");
                check(!restored.remotes().isEmpty() && restored.overflow(TEXT,false)==null && !restored.addArguments(
                        new ArrayList<>(),48*GIB,8192),"Manual routing without automatic sharing");
            }
            check(!first.failed && !second.failed && second.calls.get()==0,"Selected helper only");
            JsonObject saved=read(scratch.resolve("sharing.json"),obj());
            check(saved.size()==5 && !saved.has("helpers") && !saved.toString().contains("omitted-path"),"Persist settings only");
            concurrentReply(scratch);
        }finally{
            Files.deleteIfExists(scratch.resolve("sharing.json"));Files.deleteIfExists(scratch);
        }
        System.out.println("Machine consent, stale settings, remote chat, loaded-model overflow, borrowing, disable and restart passed.");
    }
}
