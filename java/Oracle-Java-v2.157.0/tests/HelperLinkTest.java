package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import static oracle.Util.*;
import static oracle.HelperWire.*;

/** Entirely synthetic, in memory. Never opens the installed pairing file or connects to any device. */
public final class HelperLinkTest {
    private static final String ME=String.format("%032x",1), PEER=String.format("%032x",2);
    private static final InetAddress LOOP=InetAddress.getLoopbackAddress();
    private static byte[] sample(int n,int seed){
        byte[] data=new byte[n];for(int i=0;i<n;i++)data[i]=(byte)(seed+i*31);return data;
    }
    private static void require(boolean ok){if(!ok)throw new AssertionError("Helper compatibility check failed.");}
    private interface Step {void run()throws Exception;}
    private static void rejected(Step step)throws Exception{
        try{step.run();throw new AssertionError("Expected rejection.");}catch(IOException expected){}
    }
    private static byte[] sha(byte[] bytes)throws Exception{return MessageDigest.getInstance("SHA-256").digest(bytes);}
    private static String hex(byte[] data){
        StringBuilder s=new StringBuilder();for(byte b:data)s.append(String.format("%02x",b&255));return s.toString();
    }
    private static byte[] mac(byte[] key,byte[] data)throws Exception{
        Mac h=Mac.getInstance("HmacSHA256");h.init(new SecretKeySpec(key,"HmacSHA256"));return h.doFinal(data);
    }
    private static JsonObject helper(int port){
        return obj("address",LOOP.getHostAddress(),"port",port,"name","  Test\ncomputer  ",
                "secret",Base64.getEncoder().encodeToString(sample(32,1)),"enabled",true);
    }
    private static HelperLink pairing(int port)throws Exception{
        JsonObject off=helper(port),bad=helper(port),unknown=helper(port),broken=helper(port);
        off.addProperty("enabled",false);
        bad.addProperty("address","203.0.113.8");
        broken.remove("secret");unknown.addProperty("port",65535);
        JsonObject root=obj("id",ME,"version",1,"helpers",obj(PEER,helper(port),ME,helper(port),
                String.format("%032x",3),off,String.format("%032x",4),bad,String.format("%032x",5),unknown,
                String.format("%032x",6),broken),"users",obj(String.format("%032x",7),helper(port)));
        List<HelperLink> links=HelperLink.paired(root);
        require(links.size()==1 && links.get(0).name.equals("Test computer"));
        HelperLink link=links.get(0);
        require(link.id.equals(PEER) && !link.hasRouter() && GSON.toJsonTree(link).getAsJsonObject().size()==2);
        rejected(()->link.writeRouterAuthorization(new ByteArrayOutputStream()));
        return link;
    }
    private static void records()throws Exception{
        // Digest of a deterministic v1 transcript and both streams from an independent HKDF,
        // SHAKE256 and HMAC implementation. Contains no stored credentials or message data.
        String text="oracle-tunnel-fixture-v1";
        MessageDigest check=MessageDigest.getInstance("SHA-256");
        Channel[] pair=channels(sample(32,1),text);
        for(Channel channel:pair){
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            DataOutputStream out=new DataOutputStream(bytes);
            for(int n:new int[]{3,197,262144,0})channel.write(out,sample(n,5),n);
            rejected(()->channel.write(out,new byte[0],0));
            check.update(bytes.toByteArray());
            channel.clear();
        }
        check.update(ascii(proof(sample(32,1),"tunnel-user",text)));
        check.update(ascii(proof(sample(32,1),"tunnel-helper",text)));
        require(hex(check.digest()).equals("227db1bc5e35c4cdb2eb079a0770ae39e8dcdbaa2e72d4ddd7d13cea5540301f"));
        for(int mode=0;mode<4;mode++){
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();
            Channel writer=channels(sample(32,1),text)[0],reader=channels(sample(32,1),text)[0];
            writer.write(new DataOutputStream(bytes),sample(17,4),17);
            byte[] wire=bytes.toByteArray();
            if(mode==0)wire[wire.length-1]^=1;
            if(mode==1)wire[0]=1;
            if(mode==2)wire[5]^=1;
            if(mode==3)wire=Arrays.copyOf(wire,wire.length-2);
            DataInputStream in=new DataInputStream(new ByteArrayInputStream(wire));
            rejected(()->reader.read(in,new byte[262144]));
        }
    }

    private static final class Fixture implements AutoCloseable {
        final HttpServer http;
        final ServerSocket tunnel;
        final int port;
        final AtomicInteger requests=new AtomicInteger();
        volatile boolean sign=true,redirect=false;
        Fixture()throws IOException{
            HttpServer server;
            ServerSocket candidate;
            for(int i=0;;i++){
                candidate=new ServerSocket(0,2,LOOP);
                int p=candidate.getLocalPort()-1;
                try{
                    server=HttpServer.create(new InetSocketAddress(LOOP,p),2);break;
                }catch(BindException e){candidate.close();if(i>=9)throw e;}
            }
            http=server;tunnel=candidate;port=candidate.getLocalPort()-1;
            tunnel.setSoTimeout(3500);
            http.createContext("/cluster/",this::reply);http.start();
        }
        @Override public void close()throws IOException{http.stop(0);tunnel.close();}
        private JsonObject router()throws Exception{
            byte[] nonce=sample(16,3), pad=mac(mac(nonce,sample(32,1)),ascii("oracle router key\u0001"));
            byte[] demo=Base64.getEncoder().encode(sample(15,8));
            for(int i=0;i<demo.length;i++)demo[i]^=pad[i];
            return obj("running",true,"keyNonce",hex(nonce),"key",hex(demo));
        }
        void reply(HttpExchange x){
            try{
                requests.incrementAndGet();
                Headers h=x.getRequestHeaders();
                String path=x.getRequestURI().getPath(),stamp=h.getFirst("X-Oracle-Time"),n=h.getFirst("X-Oracle-Nonce");
                require(x.getRequestMethod().equals("POST") && ME.equals(h.getFirst("X-Oracle-Id")));
                require(Math.abs(System.currentTimeMillis()/1000-Long.parseLong(stamp))<60 && n.matches("[a-f0-9]{24}"));
                int size=Integer.parseInt(h.getFirst("Content-Length"));
                require(size<200 && size>0);
                byte[] raw=new byte[size];new DataInputStream(x.getRequestBody()).readFully(raw);
                String input="request|POST|"+path+"|"+stamp+"|"+n+"|"+hex(sha(raw));
                require(hex(mac(sample(32,1),ascii(input))).equals(h.getFirst("X-Oracle-Proof")));
                JsonObject body=HelperWire.parse(raw),response;
                if(path.equals("/cluster/status")){
                    require(!bool(body,"chats",true) && !body.has("name") && body.has("tag") &&
                            Arrays.asList("","b13560").contains(str(body,"tag","bad")));
                    response=obj("id",PEER,"name","Server","os","macos","version","3.6.0","lend",true,
                            "busy",obj("id","omitted"),"router",router(),"home",obj("key","omitted"),
                            "reach",obj("screen","omitted"),"other","omitted",
                            "memory",obj("bytes",48L<<30,"kind","apple","label","Apple chip","key","omitted"),
                            "engine",obj("readyTag","b13560","tag","b13560","backend","metal","problem","omitted"));
                }else{
                    require(path.equals("/cluster/live") && body.size()==0);
                    response=obj("cpu",obj("threads",12,"percent",42.5),"ram",obj("totalBytes",64L<<30),
                            "gpus",new Object[]{obj("vendor","apple","shared",true,"private","omitted")},
                            "models",obj("forOthers",3,"replies",new Object[]{obj("machine",""),obj("machine","omitted")},
                                "loaded",new Object[]{obj("state","loaded","id","toy"),obj("state","loading","id","omitted")},
                                "last",obj("content","omitted")));
                }
                byte[] bytes=GSON.toJson(response).getBytes(StandardCharsets.UTF_8);
                String signed=hex(mac(sample(32,1),ascii("reply|"+n+"|"+hex(sha(bytes)))));
                x.getResponseHeaders().set("X-Oracle-Proof",sign?signed:"invalid");
                if(redirect)x.getResponseHeaders().set("Location","/cluster/live");
                x.sendResponseHeaders(redirect?307:200,bytes.length);
                x.getResponseBody().write(bytes);
            }catch(Exception e){throw new AssertionError("Fixture rejected a helper request.");}
            finally{x.close();}
        }
    }
    private static void status(Fixture f,HelperLink link)throws Exception{
        JsonObject status=link.status("b13560");
        require(link.hasRouter() && status.get("busy").getAsBoolean());
        require(!status.has("home") && !status.has("reach") && !status.toString().contains("omitted"));
        require(status.getAsJsonObject("memory").get("bytes").getAsLong()==(48L<<30));
        require("b13560".equals(str(status.getAsJsonObject("engine"),"readyTag","")));
        require(status.getAsJsonObject("router").size()==1);
        ByteArrayOutputStream expected=new ByteArrayOutputStream(),header=new ByteArrayOutputStream();
        expected.write(ascii("Authorization: Bearer "));expected.write(Base64.getEncoder().encode(sample(15,8)));
        expected.write(ascii("\r\n"));link.writeRouterAuthorization(header);
        require(MessageDigest.isEqual(expected.toByteArray(),header.toByteArray()));
        require(GSON.toJsonTree(link).getAsJsonObject().size()==2);
        JsonObject live=link.live();
        require(live.get("busy").getAsBoolean() && num(live,"inFlight",-1)==4 && num(live,"ownReplies",-1)==1);
        require(live.getAsJsonArray("loaded").size()==1 && live.getAsJsonArray("loaded").get(0).getAsString().equals("toy"));
        require(live.getAsJsonObject("cpu").get("percent").getAsDouble()==42.5 && !live.toString().contains("omitted"));
        f.sign=false;rejected(()->link.status("b13560"));require(!link.hasRouter());rejected(()->link.live());
        f.sign=true;f.redirect=true;
        int count=f.requests.get();rejected(()->link.status("b13560"));require(f.requests.get()==count+1);
        f.redirect=false;link.status("");require(link.hasRouter());
    }

    private static void httpExchange(String path,HelperLink link,Socket client,DataInputStream in,
                                     DataOutputStream out,Channel[] pair,byte[] buf)throws Exception{
        boolean get="/models".equals(path);
        boolean chat="/v1/chat/completions".equals(path);
        String body=get?"":GSON.toJson(obj("model","sample","stream",chat));
        String start=(get?"GET ":"POST ")+path+" HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n";
        if(!get)start+="Content-Type: application/json\r\nContent-Length: "+body.length()+"\r\n";
        OutputStream request=client.getOutputStream();
        request.write(ascii(start));
        link.writeRouterAuthorization(request);
        request.write(ascii("\r\n"+body));request.flush();
        ByteArrayOutputStream expected=new ByteArrayOutputStream(),actual=new ByteArrayOutputStream();
        expected.write(ascii(start+"Authorization: Bearer "));
        expected.write(Base64.getEncoder().encode(sample(15,8)));expected.write(ascii("\r\n\r\n"+body));
        while(actual.size()<expected.size()){
            int count=pair[0].read(in,buf);require(count>0);actual.write(buf,0,count);
        }
        require(MessageDigest.isEqual(expected.toByteArray(),actual.toByteArray()));
        String content=chat?"data: {}\n\ndata: [DONE]\n\n":get?"{\"models\":[{\"id\":\"sample\"}]}":"{\"ok\":true}";
        String header="HTTP/1.1 200 OK\r\nContent-Length: "+content.length()+"\r\n\r\n";
        DataInputStream answer=new DataInputStream(client.getInputStream());
        for(String fragment:new String[]{header,content.substring(0,5),content.substring(5)}){
            pair[1].write(out,ascii(fragment),fragment.length());
            byte[] chunk=new byte[fragment.length()];
            answer.readFully(chunk);require(Arrays.equals(chunk,ascii(fragment)));
        }
        pair[1].write(out,buf,0);
        require(answer.read()==-1 && pair[0].read(in,buf)==0);
    }

    private static void tunnel(Fixture fixture,HelperLink link,String service,boolean gpu,String test)throws Exception {
        ExecutorService pool=Executors.newSingleThreadExecutor();
        try(ServerSocket loop=new ServerSocket(0,1,LOOP);
            Socket client=new Socket(LOOP,loop.getLocalPort());Socket local=loop.accept()){
            client.setSoTimeout(4000);
            String tag="router".equals(service)?"":"b13560";
            Future<Boolean> task=pool.submit(()->{
                try{link.bridge(local,service,tag,gpu);return true;}
                catch(IOException closed){return false;}
            });
            try(Socket peer=fixture.tunnel.accept()){
                peer.setSoTimeout(4000);
                DataInputStream in=new DataInputStream(peer.getInputStream());
                DataOutputStream out=new DataOutputStream(peer.getOutputStream());
                byte[] magic=new byte[5];in.readFully(magic);require(Arrays.equals(magic,new byte[]{65,82,67,84,1}));
                JsonObject hello=frame(in);
                require(service.equals(str(hello,"service","rpc")) && (gpu?"gpu":"").equals(str(hello,"only","")));
                require(ME.equals(str(hello,"id","")) && tag.equals(str(hello,"tag","missing")));
                String nonce=hex(sample(16,6));
                frame(out,obj("id",PEER,"nonce",nonce));
                String transcript=str(hello,"nonce","")+"|"+nonce+"|"+PEER+"|"+ME+"|"+
                        ("rpc".equals(service)?"b13560"+(gpu?"|gpu":""):"router");
                require(proof(sample(32,1),"tunnel-user",transcript).equals(str(frame(in),"proof","")));
                if("refused".equals(test)){
                    frame(out,obj("proof","invalid"));require(!task.get(4,TimeUnit.SECONDS));return;
                }
                frame(out,obj("ok",true,"proof",proof(sample(32,1),"tunnel-helper",transcript)));
                Channel[] pair=channels(sample(32,1),transcript);
                byte[] buf=new byte[262144];
                if(test.startsWith("/")){
                    httpExchange(test,link,client,in,out,pair,buf);
                    require(task.get(4,TimeUnit.SECONDS) && local.isClosed());return;
                }
                client.getOutputStream().write(35);
                require(pair[0].read(in,buf)==1 && buf[0]==35);
                if("cancel".equals(test)){
                    local.close();require(!task.get(4,TimeUnit.SECONDS));return;
                }
                if("truncated".equals(test)){
                    peer.shutdownOutput();require(!task.get(4,TimeUnit.SECONDS));return;
                }
                if("half".equals(test)){
                    client.shutdownOutput();require(pair[0].read(in,buf)==0);
                }
                DataInputStream answer=new DataInputStream(client.getInputStream());
                for(int n:new int[]{113,262144}){
                    pair[1].write(out,sample(n,7),n);
                    byte[] result=new byte[n];answer.readFully(result);require(Arrays.equals(result,sample(n,7)));
                }
                pair[1].write(out,buf,0);
                require(answer.read()==-1);
                if(!"half".equals(test))require(pair[0].read(in,buf)==0);
                require(task.get(4,TimeUnit.SECONDS) && local.isClosed());
            }
        }finally{pool.shutdownNow();}
    }
    public static void main(String[] args)throws Exception{
        for(String ip:new String[]{"127.0.0.1","::1","10.9.8.7","172.31.9.7","192.168.1.3","100.64.0.1","100.127.255.255","fd7a:115c:a1e0::1"})
            require(HelperLink.localAddress(ip)!=null);
        for(String ip:new String[]{"localhost","host.local","100.63.1.1","100.128.0.1","169.254.1.1","192.168.010.1","::","2001:db8::1","127.1","0.0.0.0","224.0.0.1"})
            require(HelperLink.localAddress(ip)==null);
        records();
        try(Fixture fixture=new Fixture()){
            HelperLink link=pairing(fixture.port);
            status(fixture,link);
            tunnel(fixture,link,"router",false,"half");
            tunnel(fixture,link,"rpc",true,"complete");
            tunnel(fixture,link,"rpc",false,"complete");
            for(String path:new String[]{"/models","/models/load","/v1/chat/completions"})
                tunnel(fixture,link,"router",false,path);
            for(String test:new String[]{"refused","truncated","cancel"})tunnel(fixture,link,"router",false,test);
        }
        System.out.println("Paired helper filtering, authenticated status and live readings, router, RPC, signed ends and cancellation passed on synthetic loopback fixtures.");
    }
}
