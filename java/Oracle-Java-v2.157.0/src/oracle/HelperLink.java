package oracle;

import com.google.gson.*;
import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.*;
import static oracle.Util.*;

/**
 * Read-only client for an existing, enabled Oracle 3.6 machine pairing.
 * This class never discovers hosts, pairs, lends this machine or opens a listening socket.
 * Only the ID and display name are serializable. The caller supplies the original path on demand.
 */
final class HelperLink {
    final String id,name;
    private final transient String me;
    private final transient InetAddress address;
    private final transient int port;
    private final transient byte[] secret;
    private transient volatile byte[] router;
    private final transient Object pollLock=new Object();

    private HelperLink(String id,String name,String me,InetAddress address,int port,byte[] secret){
        this.id=id;this.name=name;this.me=me;this.address=address;this.port=port;this.secret=secret;
    }

    static List<HelperLink> read(Path machinesFile) throws IOException {
        byte[] raw=null;
        try{
            BasicFileAttributes attr=Files.readAttributes(machinesFile,BasicFileAttributes.class,LinkOption.NOFOLLOW_LINKS);
            if(!attr.isRegularFile() || attr.size()<=0 || attr.size()>1048576)throw new IOException();
            raw=new byte[(int)attr.size()];
            try(DataInputStream input=new DataInputStream(Files.newInputStream(machinesFile,LinkOption.NOFOLLOW_LINKS))){
                input.readFully(raw);
                if(input.read()!=-1)throw new IOException();
            }
            return paired(HelperWire.parse(raw));
        }catch(NoSuchFileException absent){return Collections.emptyList();}
        catch(IOException | RuntimeException e){throw new IOException("Could not read the existing machine pairings.");}
        finally{if(raw!=null)Arrays.fill(raw,(byte)0);}
    }
    static List<HelperLink> paired(JsonObject root)throws IOException {
        String user=str(root,"id","");
        if(!user.matches("[0-9a-f]{32}") || num(root,"version",1)!=1)
            throw new IOException("Unsupported machine pairings.");
        List<HelperLink> list=new ArrayList<>();
        for(Map.Entry<String,JsonElement> item:section(root,"helpers").entrySet()){
            String id=item.getKey();
            if(!id.matches("[0-9a-f]{32}") || user.equals(id) || !item.getValue().isJsonObject())continue;
            JsonObject h=item.getValue().getAsJsonObject();
            if(h.has("enabled") && !bool(h,"enabled",false))continue;
            int port=h.has("port")?num(h,"port",-1):8486;
            if(port<1 || port>=65535)continue;
            InetAddress address=localAddress(str(h,"address",""));
            if(address==null)continue;
            String encoded=str(h,"secret","");
            if(!encoded.matches("[A-Za-z0-9+/]{43}="))continue;
            byte[] secret=Base64.getDecoder().decode(encoded);
            if(secret.length!=32)continue;
            String name=display(str(h,"name",""),60);
            list.add(new HelperLink(id,name.isEmpty()?"Machine":name,user,address,port,secret));
        }
        return Collections.unmodifiableList(list);
    }
    /** Numeric literals only. In particular, never use DNS or follow a peer-advertised address. */
    static InetAddress localAddress(String text) {
        if(text.length()>45)return null;
        try{
            if(text.indexOf(':')>=0 && text.matches("[0-9a-fA-F:]+")){
                InetAddress a=InetAddress.getByName(text);
                byte[] bytes=a.getAddress();
                return bytes.length==16 && (a.isLoopbackAddress() || (bytes[0]&0xfe)==0xfc)?a:null;
            }
            String[] parts=text.split("\\.",-1);
            if(parts.length!=4)return null;
            byte[] bytes=new byte[4];
            for(int i=0;i<4;i++){
                if(!parts[i].matches("0|[1-9][0-9]{0,2}"))return null;
                int octet=Integer.parseInt(parts[i]);
                if(octet>255)return null;
                bytes[i]=(byte)octet;
            }
            InetAddress a=InetAddress.getByAddress(bytes);
            return a.isLoopbackAddress() || a.isSiteLocalAddress() ||
                    (bytes[0]==100 && (bytes[1]&0xc0)==64) ? a:null;
        }catch(UnknownHostException invalid){return null;}
    }

    static String display(String s,int max){
        String clean=s.replaceAll("[\\p{Cc}\\p{Cf}\\p{Z}<>]+"," ").trim();
        if(clean.codePointCount(0,clean.length())>max)return clean.substring(0,clean.offsetByCodePoints(0,max));
        return clean;
    }
    private static JsonObject section(JsonObject o,String name){
        JsonElement field=o.get(name);
        return field!=null && field.isJsonObject()?field.getAsJsonObject():new JsonObject();
    }
    private static JsonArray array(JsonObject o,String name){
        JsonElement field=o.get(name);
        return field!=null && field.isJsonArray()?field.getAsJsonArray():new JsonArray();
    }
    private static String checked(JsonObject o,String name,String re) {
        String s=str(o,name,"");return s.matches(re)?s:"";
    }
    private static void copyNumbers(JsonObject dest,JsonObject src,String... names){
        for(String k:names){
            JsonElement value=src.get(k);
            if(value==null || !value.isJsonPrimitive() || !value.getAsJsonPrimitive().isNumber())continue;
            double d=value.getAsDouble();
            if(!Double.isFinite(d) || d<0 || d>Long.MAX_VALUE)continue;
            if("percent".equals(k) || "progress".equals(k) || "at".equals(k)){
                if(d<=100 || "at".equals(k))dest.addProperty(k,d);
            }else if(d==Math.rint(d))dest.addProperty(k,(long)d);
        }
    }
    private static String tag(String tag) throws IOException {
        if(tag==null || tag.isEmpty())return "";
        if(!tag.matches("b[0-9]{1,7}"))throw new IOException("Invalid llama.cpp build.");
        return tag;
    }

    JsonObject status(String build) throws IOException {
        String requested=tag(build);
        synchronized(pollLock){
            try{
                // No name change and no request to set up a device for this helper's chats.
                JsonObject reply=HelperWire.post(address,port,me,secret,"/cluster/status",
                        obj("tag",requested,"chats",false),4);
                if(!id.equals(str(reply,"id","")))throw new IOException();
                JsonObject m=section(reply,"memory"), e=section(reply,"engine"), r=section(reply,"router");
                JsonObject memory=obj("kind",checked(m,"kind","apple|cpu|gpu|gpu\\+ram"),
                        "label",display(str(m,"label",""),120),"gpuOnly",bool(m,"gpuOnly",false),
                        "ramFirst",bool(m,"ramFirst",false));
                copyNumbers(memory,m,"bytes","ramBytes","gpuBytes","lentRamBytes");
                JsonObject engine=obj("tag",checked(e,"tag","b[0-9]{1,7}"),
                        "readyTag",checked(e,"readyTag","b[0-9]{1,7}"),
                        "backend",checked(e,"backend","[a-zA-Z0-9._ -]{1,40}"),
                        "problem",str(e,"problem","").isEmpty()?"":"The helper could not prepare this build.",
                        "installing",null);
                JsonObject inst=section(e,"installing");
                String installing=checked(inst,"tag","b[0-9]{1,7}");
                if(!installing.isEmpty()){
                    JsonObject progress=obj("tag",installing);
                    copyNumbers(progress,inst,"progress");
                    engine.add("installing",progress);
                }
                boolean lend=bool(reply,"lend",false);
                boolean busy=bool(reply,"busy",false)||!section(reply,"busy").entrySet().isEmpty();
                boolean running=lend && bool(r,"running",false);
                setRouter(running?HelperWire.routerKey(secret,r):null);
                return obj("id",id,"name",name,"os",checked(reply,"os","windows|macos|linux"),
                        "version",checked(reply,"version","[0-9a-zA-Z.\\-]{1,30}"),"lend",lend,
                        "busy",busy,"memory",memory,"engine",engine,"router",obj("running",running));
            }catch(IOException | RuntimeException e){
                setRouter(null);
                throw new IOException("Could not verify this helper. Check its pairing, connection and clock.");
            }
        }
    }

    JsonObject live() throws IOException {
        try{
            JsonObject snap=HelperWire.post(address,port,me,secret,"/cluster/live",obj(),3);
            JsonObject cpu=obj(),ram=obj();
            JsonArray gpus=new JsonArray(),loaded=new JsonArray();
            JsonObject view=obj("cpu",cpu,"ram",ram,"gpus",gpus,"loaded",loaded);
            copyNumbers(view,snap,"at");
            copyNumbers(cpu,section(snap,"cpu"),"percent","threads");
            copyNumbers(ram,section(snap,"ram"),"totalBytes","usedBytes");
            for(JsonElement item:array(snap,"gpus")){
                if(!item.isJsonObject()||gpus.size()>=32)continue;
                JsonObject g=item.getAsJsonObject();
                JsonObject clean=obj("name",display(str(g,"name",""),120),"shared",bool(g,"shared",false),
                        "vendor",checked(g,"vendor","[a-zA-Z0-9_-]{1,20}"));
                copyNumbers(clean,g,"percent","totalBytes","usedBytes");
                gpus.add(clean);
            }
            // As in app.py _work_machines, don't count the helper's own externally routed requests.
            JsonObject models=section(snap,"models");
            int others=Math.max(0,num(models,"forOthers",0)), own=0;
            for(JsonElement item:array(models,"replies"))
                if(item.isJsonObject() && str(item.getAsJsonObject(),"machine","").isEmpty())own++;
            for(JsonElement item:array(models,"loaded")){
                if(!item.isJsonObject() || loaded.size()>=256)continue;
                JsonObject model=item.getAsJsonObject();
                String id=str(model,"id","");
                if("loaded".equals(str(model,"state","")) && !id.isEmpty() && id.length()<=200 &&
                        id.equals(display(id,200)) && !id.contains("\\") && !id.startsWith("/") && !id.matches("^[a-zA-Z]:.*"))
                    loaded.add(id);
            }
            int pending=(int)Math.min(Integer.MAX_VALUE,(long)own+others);
            view.addProperty("forOthers",others);view.addProperty("ownReplies",own);
            view.addProperty("inFlight",pending);
            view.addProperty("busy",models.entrySet().isEmpty() || pending>0);
            return view;
        }catch(IOException | RuntimeException e){throw new IOException("Helper readings unavailable.");}
    }

    private synchronized void setRouter(byte[] next){
        byte[] old=router;
        router=next;
        if(old!=null)Arrays.fill(old,(byte)0);
    }
    boolean hasRouter(){return router!=null;}
    synchronized void writeRouterAuthorization(OutputStream out) throws IOException {
        if(router==null)throw new IOException("Refresh this helper before using its models.");
        out.write(HelperWire.ascii("Authorization: Bearer "));
        out.write(router);
        out.write('\r');out.write('\n');
    }

    /** Takes ownership of a connected loopback endpoint. No remote host is supplied by the caller. */
    void bridge(Socket local,String service,String build,boolean gpuOnly) throws IOException {
        try(Socket owned=local){
            if(local==null || !local.isConnected() || local.isClosed() ||
                    !local.getInetAddress().isLoopbackAddress() || !local.getLocalAddress().isLoopbackAddress())
                throw new IOException("A local connection is required.");
            String tag=tag(build);
            if("router".equals(service)){
                if(gpuOnly || !hasRouter())throw new IOException("No verified router is available.");
            }else if(!"rpc".equals(service) || tag.isEmpty())throw new IOException("Unsupported helper service.");
            HelperWire.tunnel(local,address,port,id,me,secret,service,tag,gpuOnly);
        }catch(IOException | RuntimeException e){
            throw new IOException("The authenticated helper connection could not be completed.");
        }
    }
}
