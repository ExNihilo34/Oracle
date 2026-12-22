package oracle;

import com.google.gson.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import static oracle.Util.*;

public final class PairingTest {
    private static void check(boolean ok){if(!ok)throw new AssertionError();}
    private static String base;
    private static JsonObject call(String route,JsonObject body,int code)throws Exception{
        return call(route,body,code,base);
    }
    private static JsonObject call(String route,JsonObject body,int code,String origin)throws Exception{
        HttpURLConnection c=(HttpURLConnection)new URL(base+route).openConnection(Proxy.NO_PROXY);
        c.setUseCaches(false);c.setConnectTimeout(2000);c.setReadTimeout(3000);
        try{
            if(body!=null){
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type","application/json");
                c.setRequestProperty("X-Oracle-Device","1");c.setRequestProperty("Origin",origin);
                byte[] b=GSON.toJson(body).getBytes(StandardCharsets.UTF_8);c.setFixedLengthStreamingMode(b.length);
                try(OutputStream o=c.getOutputStream()){o.write(b);}
            }
            if(c.getResponseCode()!=code)throw new AssertionError("Unexpected status "+c.getResponseCode()+" for "+route);
            if(code!=200)return obj();
            try(InputStream in=c.getInputStream()){
                String content=new String(Request.bytes(in,1<<20),StandardCharsets.UTF_8);
                if(route.equals("/")||route.endsWith("js")||route.endsWith("css")){check(content.length()>100);return obj();}
                return parse(new StringReader(content));
            }
        }finally{c.disconnect();}
    }
    public static void main(String[] args)throws Exception{
        System.setProperty("sun.net.http.allowRestrictedHeaders","true");
        AtomicLong time=new AtomicLong(1);
        AtomicReference<String> id=new AtomicReference<>("phoneA");
        AtomicBoolean cancelled=new AtomicBoolean();
        CountDownLatch working=new CountDownLatch(1);
        RemoteAccess.Directory directory=new RemoteAccess.Directory(){
            public InetAddress local(){return InetAddress.getLoopbackAddress();}
            public RemoteAccess.Identity identify(InetAddress ip)throws IOException{
                if(id.get()==null)throw new IOException();
                return new RemoteAccess.Identity(id.get(),ip.getHostAddress(),"Phone");
            }
        };
        try(RemoteAccess remote=new RemoteAccess(directory,0,(request,chunk,stop)->{
            JsonArray history=request.getAsJsonArray("messages");
            if(history.size()==1){
                JsonArray choices=new JsonArray();choices.add(obj("delta",obj("content","Good")));
                chunk.accept(obj("choices",choices));return;
            }
            working.countDown();
            while(!stop.get())Thread.sleep(10);
            cancelled.set(true);
        },time::get)){
            check(remote.address().isEmpty());remote.enable();base=remote.address();
            call("/",null,200);call("/device.css",null,200);call("/device.js",null,200);
            call("/api/status",null,404);call("/api/chats",null,404);call("/v1/chat/completions",obj(),404);
            call("/pair",obj(),403,"https://example.invalid");
            call("/ask",obj("message","Hello"),403);
            check(str(call("/pair",obj(),200),"state","").equals("pending"));
            RemoteAccess.Device expired=remote.list().get(0);
            time.addAndGet(TimeUnit.MINUTES.toNanos(3));remote.approve(expired);check(remote.list().isEmpty());
            call("/pair",obj(),200);RemoteAccess.Device current=remote.list().get(0);
            remote.approve(current);check(remote.waiting()==0);
            call("/ask",obj("message","Hello","model","any"),400);
            call("/ask",obj("message","Hello"),200);
            JsonObject reply=call("/state",null,200);
            for(int i=0;i<25 && bool(reply,"busy",false);i++){Thread.sleep(15);reply=call("/state",null,200);}
            check(reply.getAsJsonArray("messages").size()==2);
            id.set("otherPhone");
            check(!call("/state",null,200).has("messages"));call("/ask",obj("message","Hello"),403);
            id.set(null);call("/state",null,403);id.set("phoneA");
            call("/ask",obj("message","Again"),200);check(working.await(2,TimeUnit.SECONDS));
            remote.revoke(current);
            for(int n=0;n<50&&!cancelled.get();n++)Thread.sleep(15);
            check(cancelled.get() && !call("/state",null,200).has("messages"));
            time.addAndGet(TimeUnit.HOURS.toNanos(1));check(remote.list().isEmpty()&&remote.address().isEmpty());
        }
        String ip="100.64.20.17";
        check(Tailnet.valid(ip)&&!Tailnet.valid("192.168.1.1")&&!Tailnet.valid("100.128.0.3")&&!Tailnet.valid("100.64.0.300"));
        JsonArray ips=new JsonArray();ips.add(ip+"/32");
        byte[] b=GSON.toJson(obj("Node",obj("StableID","A","Addresses",ips,"Hostinfo",obj("Hostname","Sample")))).getBytes("UTF-8");
        check(Tailnet.parse(new ByteArrayInputStream(b),ip).name.equals("Sample"));
        try{Tailnet.parse(new ByteArrayInputStream(b),"100.64.20.18");throw new AssertionError();}catch(IOException expected){}
        System.out.println("Pairing, desktop-only approvals, isolated chat, revocation, expiry, origin and identity checks passed.");
    }
}
