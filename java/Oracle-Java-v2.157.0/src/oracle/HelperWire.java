package oracle;

import com.google.gson.JsonObject;
import java.io.*;
import java.net.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.util.*;
import java.util.concurrent.*;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import org.bouncycastle.crypto.digests.SHA256Digest;
import org.bouncycastle.crypto.digests.SHAKEDigest;
import org.bouncycastle.crypto.generators.HKDFBytesGenerator;
import org.bouncycastle.crypto.params.HKDFParameters;
import static oracle.Util.*;

/** Oracle 3.6 cluster.py, protocol 1. Only the user end of an existing pairing. */
final class HelperWire {
    private HelperWire() {}
    private static final int MAX_FRAME=65536, MAX_BODY=262144, CHUNK=262144;
    private static final SecureRandom RANDOM=new SecureRandom();
    private static final ScheduledThreadPoolExecutor WATCH=new ScheduledThreadPoolExecutor(1,r->{
        Thread t=new Thread(r,"Oracle helper deadlines"); t.setDaemon(true); return t;
    });
    static { WATCH.setRemoveOnCancelPolicy(true); }

    static byte[] ascii(String s) { return s.getBytes(StandardCharsets.US_ASCII); }
    private static byte[] utf8(JsonObject o) { return GSON.toJson(o).getBytes(StandardCharsets.UTF_8); }
    static JsonObject parse(byte[] bytes) throws IOException {
        try {
            return Util.parse(new InputStreamReader(new ByteArrayInputStream(bytes), StandardCharsets.UTF_8.newDecoder()));
        } catch (RuntimeException | IOException e) { throw new IOException("Invalid helper data."); }
    }
    private static String hex(byte[] bytes) {
        String table="0123456789abcdef";
        StringBuilder out=new StringBuilder(2*bytes.length);
        for(byte b:bytes) out.append(table.charAt((b&255)>>>4)).append(table.charAt(b&15));
        return out.toString();
    }
    private static String nonce(int n) {
        byte[] bytes=new byte[n]; RANDOM.nextBytes(bytes); return hex(bytes);
    }
    private static byte[] unhex(String value) {
        byte[] bytes=new byte[value.length()/2];
        for(int i=0;i<bytes.length;i++)
            bytes[i]=(byte)((Character.digit(value.charAt(2*i),16)<<4) | Character.digit(value.charAt(2*i+1),16));
        return bytes;
    }
    private static Mac hmac(byte[] key) throws IOException {
        try {
            Mac mac=Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(key,"HmacSHA256"));
            return mac;
        } catch(GeneralSecurityException e) { throw new IOException("Helper authentication unavailable."); }
    }
    private static String digest(byte[] body) throws IOException {
        try { return hex(MessageDigest.getInstance("SHA-256").digest(body)); }
        catch(NoSuchAlgorithmException e) { throw new IOException("Helper authentication unavailable."); }
    }
    static String proof(byte[] secret,String label,String data) throws IOException {
        return hex(hmac(secret).doFinal(ascii(label+"|"+data)));
    }
    private static void check(String expected,String received) throws IOException {
        if(received==null || !received.matches("[0-9a-f]{64}") ||
                !MessageDigest.isEqual(ascii(expected),ascii(received)))
            throw new IOException("The helper did not authenticate its reply.");
    }
    private static byte[] expand(byte[] secret,byte[] salt,byte[] info,int length) {
        HKDFBytesGenerator gen=new HKDFBytesGenerator(new SHA256Digest());
        gen.init(new HKDFParameters(secret,salt,info));
        byte[] bytes=new byte[length]; gen.generateBytes(bytes,0,length); return bytes;
    }
    // Only called on the router section of a fully verified status. Avoid an immutable plaintext String.
    static byte[] routerKey(byte[] secret,JsonObject router) {
        String nonce=str(router,"keyNonce",""), sealed=str(router,"key","");
        if(!nonce.matches("[0-9a-f]{32}") || !sealed.matches("[0-9a-f]{2,512}") || (sealed.length()&1)!=0)
            return null;
        byte[] key=unhex(sealed);
        byte[] pad=expand(secret,unhex(nonce),ascii("oracle router key"),key.length);
        try {
            for(int i=0;i<key.length;i++){
                key[i]^=pad[i];
                if(key[i]<33 || key[i]>126){Arrays.fill(key,(byte)0);return null;}
            }
            return key;
        } finally {Arrays.fill(pad,(byte)0);}
    }

    // Read and write deadlines include slow trickles and stalled writes.
    private static final class Deadline implements AutoCloseable {
        final Thread owner=Thread.currentThread();
        final ScheduledFuture<?> timer;
        volatile long until;
        volatile boolean draining;
        Deadline(Socket remote,Socket local,int seconds) {
            reset(seconds);
            timer=WATCH.scheduleWithFixedDelay(()->{
                if(owner.isInterrupted() || (local!=null && local.isClosed()) || System.nanoTime()-until>=0){
                    closeSocket(remote); closeSocket(local);
                }
            },200,200,TimeUnit.MILLISECONDS);
        }
        void reset(int seconds){ until=System.nanoTime()+TimeUnit.SECONDS.toNanos(seconds); }
        synchronized void progress(){ if(!draining)reset(600); }
        synchronized void drain(){draining=true;reset(6);}
        @Override public void close(){timer.cancel(false);}
    }
    private static void closeSocket(Socket socket){
        if(socket!=null)try{socket.close();}catch(IOException ignored){}
    }

    /** A direct socket avoids redirects, proxy configuration, cookies and automatic retries.
        The original API always signs a fixed-length, uncompressed JSON response. */
    static JsonObject post(InetAddress address,int port,String me,byte[] secret,String path,JsonObject payload,int seconds)
            throws IOException {
        byte[] body=utf8(payload);
        String stamp=String.valueOf(System.currentTimeMillis()/1000), n=nonce(12);
        String signature=proof(secret,"request","POST|"+path+"|"+stamp+"|"+n+"|"+digest(body));
        String host=address.getHostAddress();
        if(host.indexOf(':')>=0)host="["+host+"]";
        String headers="POST "+path+" HTTP/1.1\r\nHost: "+host+":"+port+"\r\nConnection: close\r\n"
                +"Accept-Encoding: identity\r\nContent-Type: application/json\r\nContent-Length: "+body.length
                +"\r\nX-Oracle-Id: "+me+"\r\nX-Oracle-Time: "+stamp+"\r\nX-Oracle-Nonce: "+n
                +"\r\nX-Oracle-Proof: "+signature+"\r\n\r\n";
        try(Socket socket=new Socket(Proxy.NO_PROXY);Deadline deadline=new Deadline(socket,null,seconds)){
            socket.connect(new InetSocketAddress(address,port),seconds*1000);
            socket.setSoTimeout(seconds*1000);
            OutputStream out=socket.getOutputStream();
            out.write(ascii(headers));out.write(body);out.flush();
            DataInputStream in=new DataInputStream(new BufferedInputStream(socket.getInputStream()));
            int[] budget={16384};
            if(!line(in,budget).matches("HTTP/1\\.[01] 200( .*)?"))throw new IOException("Helper request declined.");
            int size=-1;
            String signed=null;
            for(int i=0;;i++){
                String line=line(in,budget);
                if(line.isEmpty())break;
                int colon=line.indexOf(':');
                if(i>=96 || colon<=0 || !line.substring(0,colon).matches("[a-zA-Z0-9_-]+"))throw invalid();
                String name=line.substring(0,colon), value=line.substring(colon+1).trim();
                if(name.equalsIgnoreCase("Content-Length")){
                    if(size!=-1 || !value.matches("[0-9]{1,6}"))throw invalid();
                    size=Integer.parseInt(value);
                }else if(name.equalsIgnoreCase("X-Oracle-Proof")){
                    if(signed!=null)throw invalid();
                    signed=value;
                }else if(name.equalsIgnoreCase("Transfer-Encoding") || name.equalsIgnoreCase("Content-Encoding"))throw invalid();
            }
            if(size<=0 || size>MAX_BODY || signed==null)throw invalid();
            byte[] raw=new byte[size];
            try {
                in.readFully(raw);
                check(proof(secret,"reply",n+"|"+digest(raw)),signed);
                return parse(raw);
            } finally {Arrays.fill(raw,(byte)0);}
        }
    }
    private static IOException invalid(){return new IOException("Incomplete or invalid helper response.");}
    private static String line(InputStream in,int[] budget) throws IOException {
        StringBuilder text=new StringBuilder();
        while(--budget[0]>0){
            int b=in.read();
            if(b=='\r' && --budget[0]>0 && in.read()=='\n')return text.toString();
            if(b<32 || b>126 || text.length()>=4096)throw invalid();
            text.append((char)b);
        }
        throw invalid();
    }
    static void frame(DataOutputStream out,JsonObject obj)throws IOException {
        byte[] data=utf8(obj);
        if(data.length>MAX_FRAME)throw invalid();
        out.writeInt(data.length);out.write(data);out.flush();
    }
    static JsonObject frame(DataInputStream in)throws IOException{
        int length=in.readInt();
        if(length<=0||length>MAX_FRAME)throw invalid();
        byte[] data=new byte[length];in.readFully(data);return parse(data);
    }

    /** The directional records in cluster.py Sealer. A signed empty record ends each direction. */
    static final class Channel {
        private final Mac mac;
        private final byte[] key;
        private final SHAKEDigest shake=new SHAKEDigest(256);
        private final byte[] pad=new byte[CHUNK], nonce=new byte[12];
        private final ByteBuffer header=ByteBuffer.wrap(nonce);
        private long seq;
        private boolean ended;
        private Channel(byte[] keys,int offset)throws IOException {
            key=Arrays.copyOfRange(keys,offset,offset+32);
            byte[] auth=Arrays.copyOfRange(keys,offset+32,offset+64);
            try{mac=hmac(auth);}finally{Arrays.fill(auth,(byte)0);}
        }
        private void begin(int n)throws IOException {
            if(ended || n<0 || n>CHUNK)throw invalid();
            header.putLong(0,seq++).putInt(8,n);
            ended=n==0;
        }
        private void mask(byte[] data,int n){
            if(n==0)return;
            shake.update(key,0,key.length);shake.update(nonce,0,8);
            shake.doFinal(pad,0,n);
            for(int i=0;i<n;i++)data[i]^=pad[i];
        }
        private byte[] tag(byte[] data,int n){
            mac.update(nonce);mac.update(data,0,n);return mac.doFinal();
        }
        // The caller owns the buffer. It is encrypted in place.
        void write(DataOutputStream out,byte[] data,int n)throws IOException {
            begin(n);mask(data,n);
            out.writeInt(n);out.write(tag(data,n));out.write(data,0,n);out.flush();
        }
        int read(DataInputStream in,byte[] data)throws IOException{
            int n=in.readInt();begin(n);
            byte[] signature=new byte[32];in.readFully(signature);in.readFully(data,0,n);
            if(!MessageDigest.isEqual(tag(data,n),signature))throw invalid();
            mask(data,n);return n;
        }
        void clear(){Arrays.fill(key,(byte)0);Arrays.fill(pad,(byte)0);}
    }
    static Channel[] channels(byte[] secret,String transcript)throws IOException {
        byte[] keys=expand(secret,ascii("oracle-tunnel-v1"),ascii(transcript),128);
        try {return new Channel[]{new Channel(keys,0),new Channel(keys,64)};}
        finally {Arrays.fill(keys,(byte)0);}
    }
    static void tunnel(Socket local,InetAddress address,int port,String id,String me,byte[] secret,
                       String service,String tag,boolean gpuOnly) throws IOException {
        try(Socket peer=new Socket(Proxy.NO_PROXY);Deadline deadline=new Deadline(peer,local,8)){
            peer.connect(new InetSocketAddress(address,port+1),8000);
            local.setTcpNoDelay(true);peer.setTcpNoDelay(true);
            DataOutputStream out=new DataOutputStream(new BufferedOutputStream(peer.getOutputStream()));
            DataInputStream in=new DataInputStream(new BufferedInputStream(peer.getInputStream()));
            deadline.reset(10);
            String mine=nonce(16);
            boolean router="router".equals(service);
            JsonObject hello=obj("id",me,"nonce",mine,"tag",tag);
            if(router)hello.addProperty("service","router");
            else if(gpuOnly)hello.addProperty("only","gpu");
            out.write(new byte[]{'A','R','C','T',1});
            frame(out,hello);
            JsonObject challenge=frame(in);
            String theirs=str(challenge,"nonce","");
            if(challenge.has("error") || !id.equals(str(challenge,"id","")) || !theirs.matches("[0-9a-f]{32}"))throw invalid();
            String transcript=mine+"|"+theirs+"|"+id+"|"+me+"|"+(router?"router":tag+(gpuOnly?"|gpu":""));
            frame(out,obj("proof",proof(secret,"tunnel-user",transcript)));
            deadline.reset(router?15:60);
            JsonObject finish=frame(in);
            if(finish.has("error"))throw invalid();
            check(proof(secret,"tunnel-helper",transcript),str(finish,"proof",""));
            Channel[] directions=channels(secret,transcript);
            deadline.progress();
            relay(local,peer,in,out,directions[0],directions[1],deadline);
        }
    }

    // Either side may finish first. Serialize the terminal record with writes to avoid an
    // extra or missing end marker when a Windows socket is blocked in a read.
    private static void end(Channel send,DataOutputStream out,Socket peer)throws IOException{
        synchronized(send){
            if(send.ended)return;
            send.write(out,new byte[0],0);
            peer.shutdownOutput();
        }
    }
    private static void relay(Socket local,Socket peer,DataInputStream in,DataOutputStream out,
                              Channel send,Channel receive,Deadline deadline)throws IOException{
        InputStream source=local.getInputStream();
        OutputStream target=local.getOutputStream();
        Thread upload=new Thread(()->{
            byte[] bytes=new byte[CHUNK];
            try{
                for(int n;(n=source.read(bytes))>=0;){
                    if(n==0)continue;
                    synchronized(send){
                        if(send.ended)return;
                        send.write(out,bytes,n);
                    }
                    deadline.progress();
                }
                // A request may be half-closed. The legacy peer allows five seconds for trailing data.
                deadline.drain();
                end(send,out,peer);
            }catch(IOException e){closeSocket(peer);}
            finally{Arrays.fill(bytes,(byte)0);}
        },"Oracle helper upload");
        upload.setDaemon(true);
        byte[] bytes=new byte[CHUNK];
        upload.start();
        try {
            for(int n;(n=receive.read(in,bytes))!=0;){
                target.write(bytes,0,n);target.flush();deadline.progress();
            }
            deadline.drain();
            end(send,out,peer);
            local.shutdownOutput();
        } catch(IOException cut) {
            // A missing or invalid terminal record must not look like a normal EOF locally.
            try{local.setSoLinger(true,0);}catch(IOException ignored){}
            throw cut;
        } finally {
            closeSocket(peer);closeSocket(local);
            try{ upload.join(1000); }
            catch(InterruptedException e){Thread.currentThread().interrupt();}
            synchronized(send){send.clear();}
            receive.clear();Arrays.fill(bytes,(byte)0);
        }
    }
}
