package oracle;

import com.google.gson.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import static oracle.Util.*;

/** Local side of the existing authenticated Oracle tunnels. No public listener. */
final class MachineTransport implements AutoCloseable {
    interface Peer {
        String id();
        String name();
        JsonObject status(String tag) throws IOException;
        JsonObject live() throws IOException;
        boolean hasRouter();
        void authorize(OutputStream out)throws IOException;
        void bridge(Socket socket,String service,String tag,boolean gpuOnly)throws IOException;
    }
    static Peer paired(HelperLink link){
        return new Peer(){
            public String id(){return link.id;}
            public String name(){return link.name;}
            public JsonObject status(String tag)throws IOException{return link.status(tag);}
            public JsonObject live()throws IOException{return link.live();}
            public boolean hasRouter(){return link.hasRouter();}
            public void authorize(OutputStream out)throws IOException{link.writeRouterAuthorization(out);}
            public void bridge(Socket socket,String service,String tag,boolean gpuOnly)throws IOException{
                link.bridge(socket,service,tag,gpuOnly);
            }
        };
    }

    private static final InetAddress LOOPBACK;
    static {
        try{LOOPBACK=InetAddress.getByName("127.0.0.1");}
        catch(UnknownHostException e){throw new ExceptionInInitializerError(e);}
    }
    private final ExecutorService workers=new ThreadPoolExecutor(0,32,15,TimeUnit.SECONDS,
            new SynchronousQueue<Runnable>(),r->Machines.thread(r,"Oracle helper tunnel"));
    private final ScheduledThreadPoolExecutor timer=new ScheduledThreadPoolExecutor(1,r->Machines.thread(r,"Oracle helper deadlines"));
    private final Set<Closeable> open=ConcurrentHashMap.newKeySet();
    MachineTransport(){timer.setRemoveOnCancelPolicy(true);}
    static void finish(Closeable resource){
        if(resource!=null)try{resource.close();}catch(IOException ignored){}
    }
    private void submit(Runnable action)throws IOException{
        try{workers.execute(action);}catch(RejectedExecutionException e){throw new IOException("No helper slot available.");}
    }

    /** Bind briefly for one local socket pair. Close the listener and verify both
        ends before handing a stream to the router. Nothing can reconnect to it. */
    private static Socket[] pair()throws IOException{
        Socket client=new Socket(Proxy.NO_PROXY),pump=null;
        try(ServerSocket server=new ServerSocket(0,1,LOOPBACK)){
            server.setSoTimeout(1500);
            client.connect(server.getLocalSocketAddress(),1500);
            pump=server.accept();
            if(!client.getLocalSocketAddress().equals(pump.getRemoteSocketAddress()) ||
                    !pump.getLocalSocketAddress().equals(client.getRemoteSocketAddress()))
                throw new IOException("Unexpected loopback peer.");
            client.setTcpNoDelay(true);pump.setTcpNoDelay(true);
            return new Socket[]{client,pump};
        }catch(IOException e){finish(client);finish(pump);throw e;}
    }
    final class Call implements AutoCloseable {
        final Socket client,pump;
        final Peer connected;
        final ScheduledFuture<?> deadline;
        Call(Peer peer,AtomicBoolean cancelled,int timeout)throws IOException{
            if(!peer.hasRouter() || cancelled.get())throw new IOException("Model host unavailable.");
            connected=peer;Socket[] pair=pair();client=pair[0];pump=pair[1];
            open.add(client);open.add(pump);
            long start=System.nanoTime();
            try{
                client.setSoTimeout(timeout);
                deadline=timer.scheduleWithFixedDelay(()->{
                    if(cancelled.get() || TimeUnit.NANOSECONDS.toMillis(System.nanoTime()-start)>timeout){
                        finish(client);finish(pump);
                    }
                },100,100,TimeUnit.MILLISECONDS);
            }catch(IOException | RejectedExecutionException e){drop();throw new IOException("Cannot start model request.");}
            try{
                submit(()->{
                    try{peer.bridge(pump,"router","",false);}catch(IOException ignored){}
                    finally{finish(pump);open.remove(pump);}
                });
            }catch(IOException e){deadline.cancel(false);drop();throw e;}
        }
        private void drop(){finish(client);finish(pump);open.remove(client);open.remove(pump);}
        public void close(){
            deadline.cancel(false);
            finish(client);open.remove(client);
            // Give the authenticated tunnel time to exchange its signed end records.
            if(!pump.isClosed())try{timer.schedule(()->finish(pump),6,TimeUnit.SECONDS);}
            catch(RejectedExecutionException stopped){finish(pump);}
        }
        Engine.LocalResponse send(Peer peer,String path,JsonObject body)throws IOException{
            if(peer!=connected)throw new IOException("Helper changed.");
            boolean get=body==null;
            if(get?!"/models".equals(path):!("/models/load".equals(path)||"/v1/chat/completions".equals(path)))
                throw new IOException("Unsupported helper route.");
            byte[] data=get?null:GSON.toJson(body).getBytes(StandardCharsets.UTF_8);
            OutputStream stream=client.getOutputStream();
            String request=(get?"GET ":"POST ")+path+" HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n";
            if(!get)request+="Content-Type: application/json\r\nContent-Length: "+data.length+"\r\n";
            stream.write(request.getBytes(StandardCharsets.US_ASCII));
            peer.authorize(stream);
            stream.write('\r');stream.write('\n');
            if(!get)stream.write(data);
            stream.flush();
            return new Engine.LocalResponse(client.getInputStream());
        }
    }
    JsonObject models(Peer peer,AtomicBoolean cancelled)throws IOException{
        try(Call c=new Call(peer,cancelled,5000)){
            byte[] data=Request.bytes(c.send(peer,"/models",null),4<<20);
            return parse(new InputStreamReader(new ByteArrayInputStream(data),StandardCharsets.UTF_8));
        }
    }
    void load(Peer peer,String model,AtomicBoolean cancelled)throws IOException{
        try(Call c=new Call(peer,cancelled,12000)){
            Request.bytes(c.send(peer,"/models/load",obj("model",model)),1<<20);
        }
    }

    /** One PC-only listener per lender for the lifetime of its llama.cpp process. */
    final class Relay implements Closeable {
        final ServerSocket server;
        final Set<Socket> clients=ConcurrentHashMap.newKeySet();
        final String name,id;
        Relay(Peer peer,String tag,boolean gpuOnly)throws IOException{
            name=peer.name();id=peer.id();
            server=new ServerSocket(0,8,LOOPBACK);
            open.add(this);
            try{submit(()->accept(peer,tag,gpuOnly));}
            catch(IOException e){close();throw e;}
        }
        private void accept(Peer peer,String tag,boolean gpuOnly){
            try{
                while(!server.isClosed()){
                    Socket socket=server.accept();
                    clients.add(socket);
                    if(server.isClosed() || clients.size()>12){finish(socket);clients.remove(socket);continue;}
                    socket.setTcpNoDelay(true);
                    submit(()->{
                        try{peer.bridge(socket,"rpc",tag,gpuOnly);}
                        catch(IOException ignored){}
                        finally{finish(socket);clients.remove(socket);}
                    });
                }
            }catch(IOException ignored){}finally{close();}
        }
        String endpoint(){return "127.0.0.1:"+server.getLocalPort();}
        public void close(){finish(server);for(Socket s:clients)finish(s);open.remove(this);}
    }
    void disconnect(){for(Closeable c:open)finish(c);}
    public void close(){workers.shutdownNow();timer.shutdownNow();disconnect();}
}
