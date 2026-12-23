package oracle;

import com.google.gson.*;
import java.io.IOException;
import java.nio.file.Path;
import java.util.*;
import java.util.function.Supplier;
import static oracle.Util.*;

final class Preferences implements Supplier<JsonObject> {
    private final Path file;
    private volatile JsonObject current;
    private static final String PERSONALITY =
        "You are Oracle, a private assistant running on {name}'s computer. Be warm, direct and honest. "
        + "Give the answer first and explain unfamiliar terms in plain language. Say what you are unsure about. "
        + "Respect personal information. Do not claim to have used tools or taken actions without a real result. "
        + "Ask before changing files, sending information or making decisions that belong to the user.";
    private static final Set<String> SWITCHES = new HashSet<>(Arrays.asList("personalityOn","digitalRain",
        "openChatOnStartup","sendWithEnter","memory","autoLoadLastModel","tellTime","reminders","webSearch","webSearchDefault"));

    Preferences(Path data) throws IOException {
        file = data.resolve("settings.json");
        JsonObject defaults = obj("userName","","personality","","personalityDefault",PERSONALITY,
            "personalityOn",true,"openChatOnStartup",true,"openAs","browser","startAtLogin",false,
            "autoLoadLastModel",false,"modelFolders",new JsonArray(),"idleUnloadMinutes",0,
            "remoteMode","off","digitalRain",true,"rainStrength","quiet","sendWithEnter",true,
            "memory",true,"memoryAuto",false,"selfImprove","ask","tellTime",true,"chatSearch",false,
            "reminders",true,"artifacts",true,"voice",false,"talk",false,"council",false,
            "liveInfo",false,"webSearch",true,"webSearchDefault",true,"codeRun",false,
            "screenControl",false,"appUpdates","off","checkUpdates",false,"engineAutoUpdate",false,
            "settingsVersion",0);
        JsonObject saved = read(file, obj());
        // Both were hardcoded false in releases before web search existed.
        saved.remove("webSearch");saved.remove("webSearchDefault");
        JsonObject search=read(data.resolve("search-preference-v1.2.json"),obj());
        for(String key:new String[]{"webSearch","webSearchDefault"})if(search.has(key))saved.addProperty(key,bool(search,key,true));
        current = validate(defaults, saved);
        current.addProperty("settingsVersion",num(saved,"settingsVersion",0));
    }

    public JsonObject get() { return current.deepCopy(); }

    private static JsonObject validate(JsonObject base, JsonObject patch) {
        JsonObject next = base.deepCopy();
        for (Map.Entry<String, JsonElement> entry : patch.entrySet()) {
            String k = entry.getKey();
            JsonElement v = entry.getValue();
            if (v.equals(base.get(k)) || "settingsVersion".equals(k)) continue;
            if (SWITCHES.contains(k)) {
                if (!v.isJsonPrimitive() || !v.getAsJsonPrimitive().isBoolean()) throw invalid();
            } else if ("idleUnloadMinutes".equals(k)) {
                int n = num(patch,k,-1);
                if (n < 0 || n > 10080) throw invalid();
            } else if ("modelFolders".equals(k)) {
                if (!v.isJsonArray() || v.getAsJsonArray().size() > 50) throw invalid();
                for (JsonElement p : v.getAsJsonArray()) {
                    if (!p.isJsonPrimitive() || !p.getAsJsonPrimitive().isString() || p.getAsString().length()>4096)
                        throw invalid();
                    Library.checkText(p.getAsString());
                }
            } else if ("userName".equals(k) || "personality".equals(k)) {
                String text = str(patch,k,null);
                if (text == null || text.length() > ("userName".equals(k) ? 40 : 12000)) throw invalid();
                Library.checkText(text);
                v = new JsonPrimitive(text.trim());
            } else if ("rainStrength".equals(k)) {
                if (!Arrays.asList("quiet","full").contains(str(patch,k,""))) throw invalid();
            } else if ("selfImprove".equals(k)) {
                if (!Arrays.asList("off","ask","auto").contains(str(patch,k,""))) throw invalid();
            } else {
                throw new Problem(400,"This setting is unavailable in Oracle Java.");
            }
            next.add(k,v.deepCopy());
        }
        return next;
    }

    // Earlier Java releases reject unknown preferences in settings.json.
    private Path readingFile(){return file.resolveSibling("desktop-reading-v1.json");}
    private static int readingSize(JsonObject data){
        if(!data.has("size") || !data.get("size").isJsonPrimitive() || !data.getAsJsonPrimitive("size").isNumber())
            throw invalid();
        try{
            int n=data.get("size").getAsBigDecimal().intValueExact();
            if(n<14 || n>30 || n%2!=0)throw invalid();
            return n;
        }catch(ArithmeticException | NumberFormatException e){throw invalid();}
    }
    private static String face(JsonObject data){
        if(!data.has("face"))return "matrix";
        String name=str(data,"face","");
        if(!"matrix".equals(name) && !"serif".equals(name) && !"sans".equals(name) && !"mono".equals(name))throw invalid();
        return name;
    }
    synchronized JsonObject reading() throws IOException{
        JsonObject saved=read(readingFile(),obj("size",18));
        String name=face(saved);
        if("sans".equals(name) && bool(saved,"matrix",false))name="matrix";
        return obj("size",readingSize(saved),"face",name,"version",num(saved,"version",0));
    }
    synchronized JsonObject saveReading(JsonObject in) throws IOException{
        JsonObject current=reading();
        int version=num(current,"version",0);
        if(num(in,"version",-1)!=version)throw new Problem(409,"Reading preferences changed. Reopen the controls.");
        if(in.size()!=(in.has("face")?3:2))throw invalid();
        JsonObject next=obj("size",readingSize(in),"face",face(in.has("face")?in:current),"version",version+1);
        // Older desktops validate the three legacy names and ignore additional fields.
        // Their next explicit save naturally drops the marker and restores their choice.
        JsonObject stored=next.deepCopy();
        if("matrix".equals(face(next))){
            stored.addProperty("face","sans");
            stored.addProperty("matrix",true);
        }
        save(readingFile(),stored);return next;
    }
    private static Problem invalid() { return new Problem(400,"Check the value in Settings and try again."); }

    synchronized JsonObject update(JsonObject patch,Engine engine) throws IOException {
        int version = num(current,"settingsVersion",0);
        if (patch.has("settingsVersion") && num(patch,"settingsVersion",-1) != version)
            throw new Problem(409,"Settings changed in another window. Try again.");
        JsonObject next = validate(current,patch);
        next.addProperty("settingsVersion",version+1);
        engine.configure(next);
        try {
            // Keep the common profile readable by pre-search Java versions.
            JsonObject common=next.deepCopy();
            common.addProperty("webSearch",false);common.addProperty("webSearchDefault",false);
            save(file,common);
            if(patch.has("webSearch")||patch.has("webSearchDefault"))
                save(file.resolveSibling("search-preference-v1.2.json"),obj("webSearch",bool(next,"webSearch",true),
                        "webSearchDefault",bool(next,"webSearchDefault",true)));
        }
        catch (IOException e) { engine.configure(current); throw e; }
        current = next;
        return get();
    }
}
