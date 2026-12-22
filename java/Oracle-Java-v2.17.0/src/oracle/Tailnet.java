package oracle;

import com.google.gson.stream.JsonReader;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.concurrent.*;

/** Read-only Tailscale queries. Identity comes from the daemon, never from request headers. */
final class Tailnet implements RemoteAccess.Directory {
    private static final Path CLI=Paths.get("C:\\Program Files\\Tailscale\\tailscale.exe");
    private static final ScheduledExecutorService TIMER=Executors.newSingleThreadScheduledExecutor(r->{
        Thread t=new Thread(r,"Device lookup timeout");t.setDaemon(true);return t;
    });
    private interface Read<T>{T read(InputStream stream)throws IOException;}
    private static <T>T query(Read<T> reader,String... args)throws IOException{
        if(!Files.isRegularFile(CLI,LinkOption.NOFOLLOW_LINKS))throw new IOException("Tailscale is unavailable.");
        String[] command=new String[args.length+1];command[0]=CLI.toString();
        System.arraycopy(args,0,command,1,args.length);
        Process p=new ProcessBuilder(command).redirectError(new File("NUL")).start();
        ScheduledFuture<?> guard=TIMER.schedule(()->p.destroyForcibly(),5,TimeUnit.SECONDS);
        try(InputStream in=p.getInputStream()){
            p.getOutputStream().close();
            T value=reader.read(in);
            if(!p.waitFor(1,TimeUnit.SECONDS) || p.exitValue()!=0)throw new IOException("Tailscale is not connected.");
            return value;
        }catch(InterruptedException e){Thread.currentThread().interrupt();throw new IOException("Lookup cancelled.");}
        finally{guard.cancel(false);if(p.isAlive())p.destroyForcibly();}
    }
    static boolean valid(String ip){
        if(ip==null || !ip.matches("100\\.[0-9]{2,3}\\.[0-9]{1,3}\\.[0-9]{1,3}"))return false;
        String[] parts=ip.split("\\.");
        for(String part:parts)if(!Integer.toString(Integer.parseInt(part)).equals(part)||Integer.parseInt(part)>255)return false;
        int n=Integer.parseInt(parts[1]);return n>=64 && n<=127;
    }
    public InetAddress local()throws IOException{
        String ip=query(in->new String(Request.bytes(in,128),StandardCharsets.US_ASCII).trim(),"ip","-4");
        if(!valid(ip))throw new IOException("Tailscale needs a connected IPv4 address.");
        InetAddress address=InetAddress.getByName(ip);
        NetworkInterface adapter=NetworkInterface.getByInetAddress(address);
        if(adapter==null || !adapter.isUp() || adapter.isLoopback() || !adapter.getDisplayName().toLowerCase(java.util.Locale.ROOT).contains("tailscale"))
            throw new IOException("Check the Tailscale network adapter.");
        return address;
    }
    public RemoteAccess.Identity identify(InetAddress address)throws IOException{
        String ip=address.getHostAddress();
        if(!valid(ip))throw new IOException("Expected a Tailscale device.");
        return query(in->parse(in,ip),"whois","--json",ip);
    }
    static RemoteAccess.Identity parse(InputStream in,String ip)throws IOException{
        JsonReader r=new JsonReader(new InputStreamReader(in,StandardCharsets.UTF_8));
        boolean matches=false;
        String id="",name="";
        r.beginObject();
        while(r.hasNext()){
            if(!"Node".equals(r.nextName())){r.skipValue();continue;}
            r.beginObject();
            while(r.hasNext()){
                switch(r.nextName()){
                    case "StableID": id=r.nextString();break;
                    case "Addresses":
                        r.beginArray();while(r.hasNext())if((ip+"/32").equals(r.nextString()))matches=true;r.endArray();break;
                    case "Hostinfo":
                        r.beginObject();while(r.hasNext()){
                            if("Hostname".equalsIgnoreCase(r.nextName()))name=r.nextString();else r.skipValue();
                        }r.endObject();break;
                    default:r.skipValue();
                }
            }
            r.endObject();
        }
        r.endObject();
        if(!matches||!id.matches("[a-zA-Z0-9_-]{1,96}")||!valid(ip))throw new IOException("Device not verified.");
        name=name.replaceAll("[^\\p{L}\\p{N}_. -]","").trim();
        return new RemoteAccess.Identity(id,ip,name.isEmpty()?"Device":name.substring(0,Math.min(48,name.length())));
    }
}
