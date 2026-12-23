package oracle;

import com.google.gson.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import static oracle.Util.*;

/** Real loopback socket pairs to a synthetic peer. No discovery, network peers or profiles. */
public final class MachineTransportTest {
    private static void require(boolean ok,String what){if(!ok)throw new AssertionError(what);}
    private static byte[] utf(String text){return text.getBytes(StandardCharsets.UTF_8);}
    private static final String MODEL="test-\u03a9";
    private static final String FIRST="data: {\"choices\":[{\"delta\":{\"content\":\"\u03a9\"}}]}\n\n";
    private static final String LAST="data: [DONE]\n\n";
    private interface Action {void run()throws Exception;}
    private static void rejected(Action f)throws Exception{
        try{f.run();throw new AssertionError("Expected transport failure");}
        catch(IOException expected){}
    }
    private static void waitFor(CountDownLatch latch)throws Exception{
        require(latch.await(5,TimeUnit.SECONDS),"Timed out waiting for synthetic peer");
    }
    private static String line(InputStream input)throws IOException {
        StringBuilder result=new StringBuilder();
        while(result.length()<4096){
            int c=input.read();
            if(c<0)throw new EOFException();
            if(c=='\r'){require(input.read()=='\n',"Expected HTTP delimiter");return result.toString();}
            result.append((char)c);
        }
        throw new IOException("Too long");
    }
    private static void chunk(OutputStream out,String text)throws IOException{
        byte[] data=utf(text);
        out.write(utf(Integer.toHexString(data.length)+"\r\n"));out.write(data);out.write(utf("\r\n"));out.flush();
    }
    private static final class Peer implements MachineTransport.Peer {
        final CountDownLatch started=new CountDownLatch(1),release=new CountDownLatch(1),done=new CountDownLatch(1);
        final String mode;
        volatile boolean failed;
        final AtomicInteger headers=new AtomicInteger();
        Peer(String mode){this.mode=mode;}
        public String id(){return "fixture";}
        public String name(){return "Synthetic helper";}
        public JsonObject status(String tag){return obj();}
        public JsonObject live(){return obj();}
        public boolean hasRouter(){return !"off".equals(mode);}
        private String marker(){return "Authorization: Bearer "+String.format("%032x",17);}
        public void authorize(OutputStream out)throws IOException{
            headers.incrementAndGet();out.write(utf(marker()+"\r\n"));
        }
        void verify()throws Exception{
            waitFor(done);require(!failed,"Peer failed during "+mode);
        }
        private void request(InputStream in)throws Exception{
            boolean load=mode.equals("load"), chat=mode.equals("chat");
            String route=load?"POST /models/load":chat?"POST /v1/chat/completions":"GET /models";
            require(line(in).equals(route+" HTTP/1.1"),"Route");
            int bytes=-1,auth=0;
            boolean closing=false,host=false;
            for(String h;!(h=line(in)).isEmpty();){
                if(h.equals(marker()))auth++;
                else if(h.equalsIgnoreCase("Host: 127.0.0.1"))host=true;
                else if(h.equalsIgnoreCase("Connection: close"))closing=true;
                else if(h.startsWith("Content-Length: "))bytes=Integer.parseInt(h.substring(16));
                else require(h.equalsIgnoreCase("Content-Type: application/json"),"Unexpected HTTP header");
            }
            require(auth==1 && closing && host,"One local authorization and connection close");
            if(load||chat){
                require(bytes>0 && bytes<=512,"Request length");
                byte[] body=new byte[bytes];new DataInputStream(in).readFully(body);
                JsonObject sent=parse(new InputStreamReader(new ByteArrayInputStream(body),StandardCharsets.UTF_8));
                require(MODEL.equals(str(sent,"model","")) && bool(sent,"stream",false)==chat,"UTF-8 body");
            }else require(bytes<0,"No GET content");
        }
        public void bridge(Socket socket,String service,String tag,boolean gpuOnly){
            try{
                require(socket.getInetAddress().isLoopbackAddress() && socket.getLocalAddress().isLoopbackAddress(),"Local pair");
                socket.setSoTimeout(6000);
                InputStream input=socket.getInputStream();OutputStream output=socket.getOutputStream();
                if("rpc".equals(mode)){
                    require("rpc".equals(service) && gpuOnly && "b13560".equals(tag),"RPC choice");
                    require(input.read()==101,"RPC request");output.write(102);output.flush();
                    started.countDown();
                    try{require(input.read()<0,"Unexpected RPC data");}catch(SocketException closed){}
                    return;
                }
                require("router".equals(service) && !gpuOnly && tag.isEmpty(),"Router choice");
                if("unsupported".equals(mode)){
                    started.countDown();
                    try{require(input.read()<0,"Unsupported route sent data");}catch(SocketException closed){}
                    return;
                }
                request(input);
                if("stall".equals(mode)){
                    started.countDown();
                    try{require(input.read()<0,"Unexpected bytes");}catch(SocketException closed){}
                }else if("chat".equals(mode)){
                    output.write(utf("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Type: text/event-stream\r\n\r\n"));
                    chunk(output,FIRST);
                    started.countDown();
                    waitFor(release);
                    chunk(output,LAST);chunk(output,"");
                }else if("decline".equals(mode)){
                    output.write(utf("HTTP/1.1 503 Busy\r\nContent-Length: 0\r\n\r\n"));
                }else if("short".equals(mode)){
                    output.write(utf("HTTP/1.1 200 OK\r\nContent-Length: 16\r\n\r\n{}"));
                }else{
                    byte[] body=utf("load".equals(mode)?"{}":GSON.toJson(obj("models",new Object[]{obj("id",MODEL)})));
                    output.write(utf("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "+body.length+"\r\n\r\n"));
                    output.write(body);output.flush();
                }
            }catch(Exception | AssertionError error){failed=true;}
            finally{done.countDown();}
        }
    }
    private static void blocked(MachineTransport transport,boolean disable)throws Exception{
        Peer peer=new Peer("stall");AtomicBoolean cancelled=new AtomicBoolean();
        ExecutorService worker=Executors.newSingleThreadExecutor();
        try{
            Future<Boolean> f=worker.submit(()->{
                try{transport.models(peer,cancelled);return false;}catch(IOException stopped){return true;}
            });
            waitFor(peer.started);
            if(disable)transport.disconnect();else cancelled.set(true);
            require(f.get(3,TimeUnit.SECONDS),"Cancellation should close a blocked request");peer.verify();
        }finally{worker.shutdownNow();}
    }
    private static void chat(MachineTransport transport)throws Exception{
        Peer peer=new Peer("chat");
        try(MachineTransport.Call call=transport.new Call(peer,new AtomicBoolean(),7000)){
            InputStream reply=call.send(peer,"/v1/chat/completions",obj("model",MODEL,"stream",true));
            byte[] data=new byte[utf(FIRST).length];
            new DataInputStream(reply).readFully(data);
            require(Arrays.equals(data,utf(FIRST)),"First event arrives before completion");
            peer.release.countDown();
            require(Arrays.equals(Request.bytes(reply,128),utf(LAST)),"Streaming completion");
        }finally{peer.release.countDown();}
        peer.verify();
    }
    private static void rpc(MachineTransport transport)throws Exception{
        Peer peer=new Peer("rpc");
        try(MachineTransport.Relay relay=transport.new Relay(peer,"b13560",true);
            Socket plain=new Socket(Proxy.NO_PROXY)){
            require(relay.endpoint().equals("127.0.0.1:"+relay.server.getLocalPort()),"Loopback-only endpoint");
            require(relay.server.getInetAddress().isLoopbackAddress(),"No external RPC listener");
            plain.connect(relay.server.getLocalSocketAddress(),1500);
            plain.setSoTimeout(3000);plain.getOutputStream().write(101);
            require(plain.getInputStream().read()==102,"Bidirectional RPC bytes");
            waitFor(peer.started);
            transport.disconnect();
            require(relay.server.isClosed(),"Disable must close listener");
            try{require(plain.getInputStream().read()<0,"Open relay");}catch(SocketException closed){}
            peer.verify();require(peer.headers.get()==0,"Router credentials must never go to RPC");
        }
    }
    public static void main(String[] args)throws Exception{
        AtomicBoolean active=new AtomicBoolean();
        try(MachineTransport transport=new MachineTransport()){
            Peer models=new Peer("models"),load=new Peer("load"),inactive=new Peer("off");
            rejected(()->transport.models(inactive,active));
            rejected(()->transport.models(models,new AtomicBoolean(true)));
            require(models.headers.get()==0 && inactive.headers.get()==0,"Rejected before authorization");
            JsonObject response=transport.models(models,active);models.verify();
            require(MODEL.equals(str(response.getAsJsonArray("models").get(0).getAsJsonObject(),"id","")),"Model list");
            transport.load(load,MODEL,active);load.verify();
            Peer unsupported=new Peer("unsupported");
            try(MachineTransport.Call call=transport.new Call(unsupported,active,3000)){
                waitFor(unsupported.started);
                rejected(()->call.send(unsupported,"/v1/other",obj()));
                rejected(()->call.send(unsupported,"/models/load",null));
            }
            unsupported.verify();require(unsupported.headers.get()==0,"Route blocked before authorization");
            Peer decline=new Peer("decline");
            try{transport.models(decline,active);throw new AssertionError("Expected helper error");}
            catch(Problem expected){require(expected.code==502,"Sanitized helper response");}
            decline.verify();
            Peer truncation=new Peer("short");rejected(()->transport.models(truncation,active));truncation.verify();
            chat(transport);blocked(transport,false);blocked(transport,true);rpc(transport);
            Peer next=new Peer("models");transport.models(next,active);next.verify();
        }
        System.out.println("Helper model list, load, chunked streaming, cancellation, disable, reconnect and local RPC passed.");
    }
}
