package oracle;
import com.google.gson.*;
import static oracle.Util.*;
public final class NativeWatchTest {
    public static void main(String[] args){
        NativeWatch state=new NativeWatch();
        JsonArray rows=new JsonArray();
        for(int i=0;i<170;i++)rows.add(obj("id","m"+i,"content","before"));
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
