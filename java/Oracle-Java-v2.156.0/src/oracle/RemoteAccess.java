package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.*;
import static oracle.Util.*;

/** A second listener with an independent, text-only API. The desktop owns every approval. */
final class RemoteAccess implements AutoCloseable {
    interface Directory {
        InetAddress local()throws IOException;
        Identity identify(InetAddress ip)throws IOException;
    }
    interface Model {
        void ask(JsonObject body,Consumer<JsonObject> chunk,AtomicBoolean cancelled)throws Exception;
    }
    static final class Identity {
        final String id,ip,name;
        Identity(String id,String ip,String name){this.id=id;this.ip=ip;this.name=name;}
        String key(){return ip+"@"+id;}
    }
    static final class Device {
        final Identity who;
        private final long requested;
        private final JsonArray messages=new JsonArray();
        private AtomicBoolean running;
        private String note="";
        private boolean allowed;
        Device(Identity who,long requested){this.who=who;this.requested=requested;}
        boolean paired(){return allowed;}
        String label(){return who.name+"   ·   "+who.ip;}
        void cancel(){if(running!=null)running.set(true);running=null;}
        void clear(){cancel();while(messages.size()>0)messages.remove(messages.size()-1);note="";}
    }
    private final Directory directory;
    private final Model model;
    private final int port;
    private final LongSupplier clock;
    private final Map<String,Device> devices=new LinkedHashMap<>();
    private final ThreadPoolExecutor answers=new ThreadPoolExecutor(1,1,0,TimeUnit.SECONDS,
        new ArrayBlockingQueue<>(8),r->daemon(r,"Paired device reply"));
    private final ScheduledExecutorService timer=Executors.newSingleThreadScheduledExecutor(r->daemon(r,"Sharing expiry"));
    private final Semaphore lookups=new Semaphore(3);
    private HttpServer server;
    private ExecutorService pool;
    private long until;
    private String address="";
    private boolean closed;
    private static Thread daemon(Runnable r,String title){Thread t=new Thread(r,title);t.setDaemon(true);return t;}
    RemoteAccess(Engine engine){this(new Tailnet(),18486,engine::generateIsolated,System::nanoTime);}
    RemoteAccess(Directory directory,int port,Model model,LongSupplier clock){
        this.directory=directory;this.port=port;this.model=model;this.clock=clock;
        timer.scheduleWithFixedDelay(this::sweep,1,1,TimeUnit.SECONDS);
    }
    private synchronized void sweep(){
        if(server!=null && until-clock.getAsLong()<=0){stop();return;}
        long now=clock.getAsLong();
        devices.values().removeIf(d->!d.allowed && now-d.requested>=TimeUnit.MINUTES.toNanos(2));
    }
    void enable()throws IOException{
        InetAddress local=directory.local();
        if(local==null || local.isAnyLocalAddress() || local.isMulticastAddress())throw new IOException("No private device address.");
        synchronized(this){
            if(closed)throw new IOException("Oracle is closing.");
            if(server!=null)return;
            HttpServer s=HttpServer.create(new InetSocketAddress(local,port),8);
            pool=new ThreadPoolExecutor(2,8,20,TimeUnit.SECONDS,new ArrayBlockingQueue<>(12),
                r->daemon(r,"Private device request"),new ThreadPoolExecutor.AbortPolicy());
            try{
                address="http://"+local.getHostAddress()+":"+s.getAddress().getPort();
                until=clock.getAsLong()+TimeUnit.HOURS.toNanos(1);
                s.createContext("/",x->handle(s,x));s.setExecutor(pool);s.start();server=s;
            }catch(RuntimeException failure){s.stop(0);pool.shutdownNow();address="";throw failure;}
        }
    }
    synchronized String address(){return address;}
    synchronized long minutes(){return Math.max(0,TimeUnit.NANOSECONDS.toMinutes(until-clock.getAsLong()+TimeUnit.MINUTES.toNanos(1)-1));}
    synchronized List<Device> list(){sweep();return new ArrayList<>(devices.values());}
    synchronized int waiting(){int n=0;for(Device d:devices.values())if(!d.allowed)n++;return n;}
    synchronized void approve(Device request){
        sweep();
        if(request!=null && devices.get(request.who.key())==request)request.allowed=true;
    }
    synchronized void revoke(Device d){
        if(d!=null && devices.remove(d.who.key(),d)){d.allowed=false;d.clear();}
    }
    synchronized void stop(){
        if(server==null)return;
        for(Device d:devices.values()){d.allowed=false;d.clear();}
        devices.clear();address="";until=0;
        server.stop(0);server=null;pool.shutdownNow();pool=null;
    }
    public synchronized void close(){
        closed=true;stop();timer.shutdownNow();answers.shutdownNow();
    }
    private static boolean one(Headers h,String key,String value){
        return h.containsKey(key) && h.get(key).size()==1 && value.equals(h.getFirst(key));
    }
    private void validate(Request r){
        HttpExchange x=r.exchange;
        Headers h=x.getRequestHeaders();
        String host=x.getLocalAddress().getAddress().getHostAddress()+":"+x.getLocalAddress().getPort();
        String origin="http://"+host;
        URI uri=x.getRequestURI();
        boolean post="POST".equals(r.method);
        if(uri.isAbsolute()||uri.getRawQuery()!=null||!uri.getRawPath().equals(r.path)||
           !one(h,"Host",host)||h.containsKey("Forwarded")||h.containsKey("X-Forwarded-For")||
           h.containsKey("X-Forwarded-Host")||h.containsKey("Transfer-Encoding")||
           (h.containsKey("Origin")&&!one(h,"Origin",origin))||
           (h.containsKey("Sec-Fetch-Site")&&!one(h,"Sec-Fetch-Site","same-origin")&&!one(h,"Sec-Fetch-Site","none")))
            throw new Problem(403,"Open the device address directly.");
        if(post){
            if(!one(h,"Origin",origin)||!one(h,"X-Oracle-Device","1")||!one(h,"Content-Type","application/json"))
                throw new Problem(403,"Use the device page to send a message.");
            String length=h.getFirst("Content-Length");
            if(length==null||!one(h,"Content-Length",length)||!length.matches("[0-9]{1,5}")||Integer.parseInt(length)>24576)
                throw new Problem(413,"Use a shorter message.");
        }else if(!"GET".equals(r.method) || h.containsKey("Content-Length")&&!one(h,"Content-Length","0"))
            throw new Problem(405,"Unsupported request.");
    }
    private void handle(HttpServer current,HttpExchange x){
        Request r=new Request(x);
        x.getResponseHeaders().set("Content-Security-Policy","default-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'; object-src 'none'");
        x.getResponseHeaders().set("Permissions-Policy","camera=(), microphone=(), geolocation=()");
        try{
            validate(r);
            // Device chat uses the same bundled typefaces, without exposing the desktop asset tree.
            if("GET".equals(r.method) && Arrays.asList("/assets/fonts/ChakraPetch-Regular.ttf",
                    "/assets/fonts/ChakraPetch-SemiBold.ttf","/assets/fonts/ShareTechMono-Regular.ttf").contains(r.path)){
                try(InputStream file=RemoteAccess.class.getResourceAsStream("/web"+r.path)){
                    if(file==null)throw new Problem(404,"Missing device font.");
                    r.send(200,"font/ttf",Request.bytes(file,1<<20));
                }
                return;
            }
            if("GET".equals(r.method)&&Arrays.asList("/","/device.css","/device.js").contains(r.path)){
                String name="/".equals(r.path)?"/device.html":r.path;
                String type=name.endsWith(".html")?"text/html":name.endsWith(".css")?"text/css":"application/javascript";
                try(InputStream file=RemoteAccess.class.getResourceAsStream("/web/device"+name)){
                    if(file==null)throw new Problem(404,"Missing device page.");
                    r.send(200,type+"; charset=utf-8",Request.bytes(file,1<<18));
                }
                return;
            }
            boolean poll="GET".equals(r.method)&&"/state".equals(r.path);
            if(!poll && (!"POST".equals(r.method)||!r.path.matches("/(pair|ask|clear|cancel|leave)")))
                throw new Problem(404,"This page is unavailable.");
            JsonObject body=poll?obj():r.body();
            if(body.size()!=("/ask".equals(r.path)?1:0))throw new Problem(400,"Unexpected fields.");
            if(!lookups.tryAcquire())throw new Problem(429,"Please retry shortly.");
            Identity peer;
            try{peer=directory.identify(x.getRemoteAddress().getAddress());}
            catch(Exception fail){throw new Problem(403,"Could not verify this Tailscale device.");}
            finally{lookups.release();}
            if(!peer.ip.equals(x.getRemoteAddress().getAddress().getHostAddress()))throw new Problem(403,"Different device.");
            r.json(action(current,peer,r.path,body));
        }catch(Problem p){try{r.error(p.code,p.getMessage());}catch(IOException ignored){}}
        catch(Exception e){try{r.error(500,"Unable to finish this request.");}catch(IOException ignored){}}
        finally{x.close();}
    }
    private synchronized JsonObject action(HttpServer current,Identity peer,String path,JsonObject body){
        sweep();
        if(server!=current)throw new Problem(403,"Sharing has ended.");
        Device d=devices.get(peer.key());
        if("/pair".equals(path)&&d==null){
            if(devices.size()>=8)throw new Problem(429,"Too many requests. Try again later.");
            d=new Device(peer,clock.getAsLong());devices.put(peer.key(),d);
        }
        if("/leave".equals(path)){revoke(d);d=null;}
        if(d==null||!d.allowed){
            if(!path.matches("/(pair|state|leave)"))throw new Problem(403,"Request approval on the PC first.");
            return obj("state",d==null?"unpaired":"pending","name",peer.name);
        }
        switch(path){
            case "/ask":submit(d,str(body,"message","").trim());break;
            case "/cancel":d.cancel();d.note="Reply stopped.";break;
            case "/clear":d.clear();break;
        }
        return obj("state","paired","name",peer.name,"minutes",minutes(),"busy",d.running!=null,"note",d.note,"messages",d.messages.deepCopy());
    }
    private void submit(Device d,String message){
        if(message.isEmpty()||message.length()>4000||Chats.CREDENTIAL.matcher(message).find()||message.indexOf(0)>=0)
            throw new Problem(400,"Write up to 4,000 characters without private credentials.");
        if(d.running!=null)throw new Problem(409,"Wait for the current answer.");
        if(answers.getQueue().remainingCapacity()==0)
            throw new Problem(429,"Try again after the current answers finish.");
        if(d.messages.size()>0 && "user".equals(str(d.messages.get(d.messages.size()-1).getAsJsonObject(),"role","")))
            d.messages.remove(d.messages.size()-1);
        while(d.messages.size()>=20){d.messages.remove(0);d.messages.remove(0);}
        d.messages.add(obj("role","user","content",message));
        JsonArray history=new JsonArray();
        int start=d.messages.size()-1,size=message.length();
        while(start>=2){
            int next=size+str(d.messages.get(start-1).getAsJsonObject(),"content","").length()+str(d.messages.get(start-2).getAsJsonObject(),"content","").length();
            if(next>10000)break;
            size=next;start-=2;
        }
        for(int i=start;i<d.messages.size();i++)history.add(d.messages.get(i));
        JsonObject request=obj("messages",history,"stream",true,"max_tokens",1024,"chat_template_kwargs",obj("enable_thinking",false));
        AtomicBoolean stop=new AtomicBoolean();
        d.running=stop;d.note="";
        answers.execute(()->answer(d,stop,request));
    }
    private void answer(Device d,AtomicBoolean stop,JsonObject request){
        StringBuilder text=new StringBuilder();
        String issue="";
        try{
            if(stop.get())return;
            model.ask(request,chunk->{
                JsonArray choices=chunk.getAsJsonArray("choices");
                if(choices==null||choices.size()==0)return;
                JsonObject first=choices.get(0).getAsJsonObject();
                JsonObject delta=first.getAsJsonObject(first.has("delta")?"delta":"message");
                if(delta!=null)text.append(str(delta,"content",""));
                if(text.length()>16000)throw new Problem(413,"Reply too long.");
            },stop);
            if(text.toString().trim().isEmpty()||Chats.CREDENTIAL.matcher(text).find())issue="No shareable reply. Try a different question.";
        }catch(Exception e){issue="The local model could not answer. Check Oracle on the PC.";}
        synchronized(this){
            if(d.running!=stop||stop.get()||!d.allowed)return;
            if(issue.isEmpty())d.messages.add(obj("role","assistant","content",text.toString().trim()));
            d.running=null;d.note=issue;
        }
    }
}
