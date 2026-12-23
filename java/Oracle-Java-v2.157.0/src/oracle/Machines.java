package oracle;

import com.google.gson.*;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.function.Supplier;
import static oracle.Util.*;
import oracle.MachineTransport.Peer;

/** Borrow from previously paired Oracle hosts. Never listen for LAN connections. */
final class Machines implements AutoCloseable {
    interface Directory { List<Peer> read() throws IOException; }
    interface Reader { void accept(Engine.LocalResponse response) throws IOException; }
    private final Directory directory;
    private final Path file;
    private final String tag;
    private final MachineTransport io=new MachineTransport();
    private final ScheduledExecutorService timer=Executors.newSingleThreadScheduledExecutor(r->thread(r,"Oracle helper status"));
    private final ExecutorService probes=Executors.newFixedThreadPool(6,r->thread(r,"Oracle helper check"));
    private final AtomicBoolean closed=new AtomicBoolean();
    private final Object polling=new Object();
    private final List<MachineTransport.Relay> relays=new ArrayList<>();
    private final Map<String,String> answering=new ConcurrentHashMap<>();
    private volatile JsonObject settings;
    private volatile List<Host> hosts=Collections.emptyList();
    private volatile String message="";
    volatile Supplier<JsonObject> hardware=()->obj();
    private int planned=-1;
    private volatile boolean checked;
    private boolean waiting;

    static Thread thread(Runnable r,String name){Thread t=new Thread(r,name);t.setDaemon(true);return t;}
    static String build(Path binary){
        if(binary==null || binary.getParent()==null || binary.getParent().getFileName()==null)return "";
        String name=binary.getParent().getFileName().toString();
        if(!name.matches("b[0-9]{1,7}-[a-z0-9]+") || !Files.isRegularFile(binary.resolveSibling("ggml-rpc.dll")))return "";
        return name.split("-")[0];
    }
    Machines(Path data,Path binary)throws IOException{
        this(data,build(binary),()->{
            List<Peer> peers=new ArrayList<>();
            Path previous=Paths.get(System.getProperty("user.home"),"AppData","Local","Oracle","machines.json");
            for(HelperLink h:HelperLink.read(previous))peers.add(MachineTransport.paired(h));
            return peers;
        });
    }
    Machines(Path data,String tag,Directory directory)throws IOException{
        this.directory=directory;this.tag=tag;
        file=data.resolve("sharing.json");
        settings=read(file,obj("version",0,"enabled",false,"mode","off","pool","off","disabled",new JsonArray()));
    }
    void start(){
        timer.scheduleWithFixedDelay(()->{
            if(!closed.get() && enabled())try{refresh();}catch(RuntimeException ignored){}
        },0,20,TimeUnit.SECONDS);
    }
    private boolean enabled(){return !closed.get() && bool(settings,"enabled",false);}
    String mode(){return enabled()?str(settings,"mode","off"):"off";}
    private String pool(){return enabled() && !tag.isEmpty()?str(settings,"pool","off"):"off";}
    private int version(){return num(settings,"version",0);}
    private boolean allowed(Peer peer){
        JsonArray disabled=array(settings,"disabled");
        return enabled() && !disabled.contains(new JsonPrimitive(peer.id()));
    }
    private static JsonObject section(JsonObject o,String key){
        return o.has(key)&&o.get(key).isJsonObject()?o.getAsJsonObject(key):obj();
    }
    private static JsonArray array(JsonObject o,String key){
        return o.has(key)&&o.get(key).isJsonArray()?o.getAsJsonArray(key):new JsonArray();
    }
    static final class Remote {
        final Peer peer;
        final String inner,id,name;
        final boolean loaded,vision;
        final int context;
        final long bytes;
        Remote(Peer p,String key,JsonObject row){
            peer=p;inner=key;id=key+"@"+p.id().substring(0,12);
            name=key+" \u00b7 "+p.name();
            loaded="loaded".equals(str(row,"status",str(section(row,"status"),"value","")));
            vision=array(section(row,"architecture"),"input_modalities").contains(new JsonPrimitive("image"))
                    ||array(row,"capabilities").contains(new JsonPrimitive("vision")) || bool(row,"vision",false);
            context=Math.max(0,num(row,"context_length",num(row,"n_ctx",0)));
            bytes=BorrowPlan.bytes(row,"size");
        }
        JsonObject description(boolean current){
            JsonObject who=obj("id",peer.id(),"name",peer.name());
            JsonObject row=obj("id",id,"name",name,"current",current,"source","machine","machine",who,"where",who,
                    "sizeBytes",bytes,"fit","unknown","settings",obj(),"vision",vision,"state",loaded?"loaded":"unloaded",
                    "progress",loaded?1:0,"contextSetting",0,"quant","","path","");
            if(context>0)row.addProperty("contextSize",context);
            return row;
        }
    }
    private static List<Remote> models(Peer p,JsonObject result){
        List<Remote> list=new ArrayList<>();
        Set<String> ids=new HashSet<>();
        for(JsonElement item:array(result,"data")){
            if(!item.isJsonObject() || list.size()>=256)continue;
            JsonObject row=item.getAsJsonObject();
            String key=str(row,"id","");
            String state=str(row,"status",str(section(row,"status"),"value",""));
            if("downloading".equals(state) || "incomplete".equals(state))continue;
            if(!key.matches("[A-Za-z0-9_][A-Za-z0-9._:/-]{0,199}") || key.matches("^[a-zA-Z]:.*")
                    || key.contains("..") || key.contains("://") || !ids.add(key))continue;
            list.add(new Remote(p,key,row));
        }
        return list;
    }
    private static final class Host {
        final Peer peer;
        boolean online,busy,ready,router;
        JsonObject memory=obj();
        List<Remote> models=Collections.emptyList();
        String info="";
        Host(Peer peer){this.peer=peer;}
        JsonObject view(boolean selected){
            return obj("id",peer.id(),"name",peer.name(),"enabled",selected,"online",online,"busy",busy,
                    "ready",ready,"router",router,"models",models.size(),"message",info,"memoryBytes",BorrowPlan.bytes(memory,"bytes"));
        }
    }
    private Host check(Peer p,JsonObject policy){
        Host h=new Host(p);
        if(policy!=settings || !allowed(p))return h;
        try{
            JsonObject s=p.status("off".equals(pool())?"":tag);
            h.online=true;h.busy=bool(s,"busy",false);
            if(!bool(s,"lend",false)){h.info="Lending is off on this machine.";return h;}
            h.memory=section(s,"memory");
            JsonObject engine=section(s,"engine");
            h.ready=!tag.isEmpty() && tag.equals(str(engine,"readyTag","")) && !h.busy && BorrowPlan.bytes(h.memory,"bytes")>0;
            h.router=p.hasRouter() && bool(section(s,"router"),"running",false);
            if(h.busy)h.info="Busy";
            else if(h.ready)h.info="Memory available";
            else if(!"off".equals(pool()))h.info=engine.has("installing")&&!engine.get("installing").isJsonNull()?
                    "Preparing matching engine":"Waiting for matching engine";
            else h.info=h.router?"Model server available":"Connected";
            if(h.router && policy==settings && allowed(p))try{h.models=models(p,io.models(p,closed));}
            catch(IOException | RuntimeException unavailable){h.router=false;h.info="Could not list helper models.";}
        }catch(IOException | RuntimeException offline){h.info="Unavailable. Check Oracle and the connection.";}
        return h;
    }
    private List<Peer> paired()throws IOException{
        List<Peer> result=directory.read();
        Set<String> seen=new HashSet<>();
        for(Peer p:result)if(!seen.add(p.id().substring(0,12)))throw new IOException();
        return result;
    }
    void refresh(){
        synchronized(polling){
            JsonObject policy=settings;
            List<Host> next=new ArrayList<>();
            String note="";
            try{
                List<Peer> list=paired();
                List<Callable<Host>> jobs=new ArrayList<>();
                for(Peer p:list)jobs.add(()->check(p,policy));
                List<Future<Host>> results=probes.invokeAll(jobs,9,TimeUnit.SECONDS);
                for(int i=0;i<results.size();i++){
                    try{next.add(results.get(i).get());}
                    catch(CancellationException | ExecutionException e){
                        Host h=new Host(list.get(i));h.info="Did not respond in time.";next.add(h);
                    }
                }
            }catch(InterruptedException e){Thread.currentThread().interrupt();return;}
            catch(IOException | RuntimeException failure){note="Cannot read previous pairings. Check the original Oracle installation.";}
            synchronized(this){
                if(policy!=settings || closed.get())return;
                hosts=Collections.unmodifiableList(next);message=note;checked=true;
                if(waiting && next.stream().anyMatch(h->h.ready)){
                    planned=-1;waiting=false;
                }
                for(MachineTransport.Relay relay:relays)
                    if(next.stream().noneMatch(h->h.peer.id().equals(relay.id) && allowed(h.peer))){
                        release();planned=-1;break;
                    }
            }
        }
    }
    synchronized JsonObject view(){
        JsonObject result=settings.deepCopy();
        result.addProperty("tag",tag);result.addProperty("rpcSupported",!tag.isEmpty());
        result.addProperty("message",message);
        JsonArray rows=new JsonArray();
        for(Host h:hosts)rows.add(h.view(!array(settings,"disabled").contains(new JsonPrimitive(h.peer.id()))));
        result.add("helpers",rows);
        Set<String> names=new LinkedHashSet<>(answering.values());
        for(MachineTransport.Relay r:relays)names.add(r.name);
        result.add("active",GSON.toJsonTree(names));
        return result;
    }
    void configure(JsonObject change)throws IOException{
        synchronized(this){
            if(num(change,"version",-1)!=version())throw new Problem(409,"Sharing settings changed. Refresh and try again.");
            String mode=str(change,"mode",""), pool=str(change,"pool","");
            if(!Arrays.asList("off","same","any").contains(mode) || !Arrays.asList("off","auto","all").contains(pool)
                    || !change.has("enabled") || !change.get("enabled").isJsonPrimitive() || !change.getAsJsonPrimitive("enabled").isBoolean()
                    || !change.has("disabled") || !change.get("disabled").isJsonArray())
                throw new Problem(400,"Invalid machine settings.");
            Set<String> disabled=new LinkedHashSet<>();
            for(JsonElement id:array(change,"disabled")){
                if(!id.isJsonPrimitive() || !id.getAsJsonPrimitive().isString() || !id.getAsString().matches("[0-9a-f]{32}"))
                    throw new Problem(400,"Invalid helper selection.");
                disabled.add(id.getAsString());
            }
            JsonObject next=obj("version",version()+1,"enabled",bool(change,"enabled",false),"mode",mode,"pool",pool,"disabled",disabled);
            save(file,next);
            settings=next;hosts=Collections.emptyList();checked=false;
            release();io.disconnect();
        }
        refresh();
    }
    boolean handle(Request r)throws IOException{
        if(r.path.equals("/api/machines")){
            if("PUT".equals(r.method))configure(r.body());
            else if(!"GET".equals(r.method))throw new Problem(405,"Use GET or PUT for Machines.");
            else if(!enabled() || hosts.isEmpty())refresh();
        }else if(r.path.equals("/api/machines/refresh")){
            if(!"POST".equals(r.method))throw new Problem(405,"Use POST to refresh Machines.");
            refresh();
        }else return false;
        r.json(view());return true;
    }
    List<Remote> remotes(){
        List<Remote> result=new ArrayList<>();
        for(Host h:hosts)if(allowed(h.peer) && h.router)result.addAll(h.models);
        return result;
    }
    Remote remote(String id){
        if(id.indexOf('@')<0)return null;
        for(Remote r:remotes())if(r.id.equals(id))return r;
        return null;
    }
    static String base(String name){
        String stem=name.replaceFirst("(?i)(-00001-of-\\d{5})?\\.gguf$","")
                .replaceAll("[^A-Za-z0-9._-]+","-").replaceAll("^[-.]+|[-.]+$","");
        // A truncated id could remove the quantization. Do not guess.
        return stem.length()>100?"":stem;
    }
    Remote overflow(String base,boolean vision){
        String mode=mode();
        if("off".equals(mode) || base.isEmpty())return null;
        List<Remote> options=remotes();
        options.removeIf(r->!r.loaded || vision && !r.vision || (!base.equalsIgnoreCase(r.inner) && !"any".equals(mode)));
        options.sort(Comparator.comparing((Remote r)->!base.equalsIgnoreCase(r.inner)).thenComparingLong(r->-r.bytes));
        for(Remote r:options){
            if(answering.containsKey(r.peer.id()) || busy(r.peer.id()))continue;
            try{
                JsonObject live=r.peer.live();
                if(!bool(live,"busy",true) && array(live,"loaded").contains(new JsonPrimitive(r.inner)) && allowed(r.peer))return r;
            }catch(IOException | RuntimeException ignored){}
        }
        return null;
    }
    private synchronized boolean busy(String id){
        for(MachineTransport.Relay relay:relays)if(relay.id.equals(id))return true;
        for(Host h:hosts)if(h.peer.id().equals(id))return h.busy;
        return true;
    }
    private synchronized void verify(Remote r,JsonObject policy)throws IOException{
        if(policy!=settings || !allowed(r.peer) || remote(r.id)==null)throw new IOException("Helper unavailable.");
    }
    void run(Remote remote,JsonObject request,AtomicBoolean cancelled,Reader reader)throws IOException,InterruptedException{
        Peer p=remote.peer;
        JsonObject policy=settings;
        synchronized(this){
            verify(remote,policy);
            if(answering.putIfAbsent(p.id(),p.name())!=null)throw new Problem(409,"That machine is busy. Try again shortly.");
        }
        try{
            if(cancelled.get())return;
            if(!remote.loaded){
                io.load(p,remote.inner,cancelled);
                long deadline=System.nanoTime()+TimeUnit.MINUTES.toNanos(4);
                while(!cancelled.get()){
                    verify(remote,policy);
                    if(models(p,io.models(p,cancelled)).stream().anyMatch(m->m.loaded && m.inner.equals(remote.inner)))break;
                    if(System.nanoTime()>deadline)throw new IOException("Helper load timed out.");
                    Thread.sleep(500);
                }
            }
            if(cancelled.get())return;
            request.addProperty("model",remote.inner);
            try(MachineTransport.Call c=io.new Call(p,cancelled,300000)){
                verify(remote,policy);
                reader.accept(c.send(p,"/v1/chat/completions",request));
            }
        }finally{answering.remove(p.id());}
    }
    void awaitFirstCheck(){
        if(enabled() && !checked && !"off".equals(pool()))refresh();
    }
    synchronized boolean currentPlan(){return planned==version();}
    synchronized boolean addArguments(List<String> argv,long size,int context){
        release();planned=version();waiting=false;
        if("off".equals(pool()))return false;
        List<BorrowPlan.Lender> lenders=new ArrayList<>();
        Map<String,Peer> peers=new LinkedHashMap<>();
        for(Host h:hosts)if(h.ready && allowed(h.peer) && !answering.containsKey(h.peer.id())){
            peers.put(h.peer.id(),h.peer);
            lenders.add(new BorrowPlan.Lender(h.peer.id(),h.memory,false));
        }
        long own=BorrowPlan.own(hardware.get());
        if(own==0 && "auto".equals(pool()) && context>=0 && context<=32768){
            planned=-1;
            return false;
        }
        waiting=lenders.isEmpty() && (BorrowPlan.needed(size)>own || context<0 || context>32768 || "all".equals(pool()));
        BorrowPlan plan=BorrowPlan.choose(pool(),size,own,context,lenders);
        if(plan.uses.isEmpty())return false;
        List<String> endpoints=new ArrayList<>();
        try{
            for(BorrowPlan.Use u:plan.uses){
                MachineTransport.Relay relay=io.new Relay(peers.get(u.lender.id),tag,u.gpuOnly);
                relays.add(relay);endpoints.add(relay.endpoint());
            }
        }catch(IOException failure){release();message="Could not open a helper connection. Running locally.";return false;}
        Collections.addAll(argv,"--rpc",String.join(",",endpoints));
        if(!plan.fitTarget.isEmpty())Collections.addAll(argv,"--fit-target",plan.fitTarget);
        return true;
    }
    synchronized void localOnly(){
        release();planned=version();
        message="Shared model startup failed. Retrying locally. Reload to retry sharing.";
    }
    synchronized void release(){
        for(MachineTransport.Relay r:relays)r.close();
        relays.clear();
    }
    @Override public synchronized void close(){
        closed.set(true);timer.shutdownNow();probes.shutdownNow();hosts=Collections.emptyList();release();io.close();
    }
}
