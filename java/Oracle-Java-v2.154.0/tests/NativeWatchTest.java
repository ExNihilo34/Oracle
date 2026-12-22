package oracle;
import com.google.gson.*;
import static oracle.Util.*;
public final class NativeWatchTest {
    public static void main(String[] args){
        JsonArray searchable=new JsonArray();
        for(int i=0;i<1020;i++)searchable.add(obj("id","s"+i,"role","user","content","Café (notes).","reasoning","excluded"));
        searchable.add(obj("id","other","role","system","content","excluded"));
        JsonObject fixture=obj("messages",searchable,"systemPrompt","excluded");
        JsonObject found=ChatsHistory.findText(fixture,"CAFÉ (NOTES).");
        if(!bool(found,"more",false) || found.getAsJsonArray("matches").size()!=1000 ||
            !"s1019".equals(found.getAsJsonArray("matches").get(0).getAsString()) ||
            !ChatsHistory.findText(fixture,"excluded").getAsJsonArray("matches").isEmpty() ||
            !ChatsHistory.findText(fixture,".*").getAsJsonArray("matches").isEmpty())
            throw new AssertionError("Bounded literal search");
        NativeWatch state=new NativeWatch();
        if(!bool(state.request(),"recent",false))throw new AssertionError("Bounded request");
        JsonArray rows=new JsonArray();
        for(int i=0;i<170;i++)rows.add(obj("id","m"+i,"content","before"));
        JsonObject source=obj("messages",rows,"updatedAt","now","systemPrompt","private setup");
        rows.get(2).getAsJsonObject().add("alts",new JsonArray());
        JsonObject old=ChatsHistory.window(source,false,obj("anchor","m2"));
        JsonObject newest=ChatsHistory.window(source,false,obj("page",0));
        if(old.getAsJsonArray("messages").size()!=20 || num(old,"page",-1)!=1 || old.has("systemPrompt") ||
                old.getAsJsonArray("messages").get(2).getAsJsonObject().has("alts") ||
                newest.getAsJsonArray("messages").size()!=150 || num(newest,"offset",-1)!=20 ||
                !"m20".equals(str(newest.getAsJsonArray("messages").get(0).getAsJsonObject(),"id","")))
            throw new AssertionError("Bounds or privacy");
        for(JsonObject bad:new JsonObject[]{obj("page",-1),obj("page",Integer.MAX_VALUE),obj("anchor","unknown"),obj("expected","stale")})
            try{ChatsHistory.window(source,false,bad);throw new AssertionError("Invalid request");}catch(Problem expected){}
        JsonObject first=state.accept(obj("record",obj("messages",rows,"generating",true),"view","one"));
        if(first.getAsJsonArray("messages").size()!=151)throw new AssertionError("Long chat bounds");
        JsonObject change=state.accept(obj("tail",obj("id","m169","content","after")));
        if(!change.toString().contains("after"))throw new AssertionError();
        if(state.accept(obj("tail",obj("id","stale","content","wrong")))!=null ||
                !str(state.request(),"view","x").isEmpty())throw new AssertionError("Stale tail");
        state.accept(obj("record",obj("generating",false),"view","idle"));
        if(state.accept(obj("idle",true))!=null || !str(state.request(),"view","").equals("idle"))throw new AssertionError();
        System.out.println("Bounded watch window, tail update, stale frame and idle reuse passed.");
    }
}
