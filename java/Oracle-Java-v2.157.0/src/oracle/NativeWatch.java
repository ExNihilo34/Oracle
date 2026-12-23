package oracle;
import com.google.gson.*;
import static oracle.Util.*;
import static oracle.NativeClient.value;

/** Receives a complete record on change, then just the in-progress reply. EDT only. */
final class NativeWatch {
    private String view="";
    private JsonObject active;
    void clear(){view="";active=null;}
    JsonObject request(){return obj("view",view,"recent",true);}
    JsonObject accept(JsonObject response){
        if(response.has("record")){
            JsonObject record=response.getAsJsonObject("record");
            view=value(response,"view");
            active=bool(record,"generating",false)?record:null;
            if(active!=null){
                JsonArray messages=active.getAsJsonArray("messages");
                if(messages.size()>151){
                    // One extra item preserves the transcript's earlier-messages notice.
                    JsonArray window=new JsonArray();
                    for(int i=messages.size()-151;i<messages.size();i++)window.add(messages.get(i));
                    active.add("messages",window);
                }
            }
            return record;
        }
        if(response.has("tail") && active!=null){
            JsonArray rows=active.getAsJsonArray("messages");
            JsonObject last=response.getAsJsonObject("tail");
            if(!rows.isEmpty() && value(last,"id").equals(value(rows.get(rows.size()-1).getAsJsonObject(),"id"))){
                rows.set(rows.size()-1,last);return active;
            }
        }
        if(active!=null || !bool(response,"idle",false))clear();
        return null;
    }
}
