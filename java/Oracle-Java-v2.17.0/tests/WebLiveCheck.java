package oracle;
import com.google.gson.JsonArray;
import java.util.concurrent.atomic.AtomicBoolean;
/** Run explicitly to make one real search for a public subject. */
public final class WebLiveCheck {
    public static void main(String[] args) {
        JsonArray rows=WebSearch.lookup("blue whale marine mammal",0,new AtomicBoolean());
        if(rows.size()==0 || !rows.toString().toLowerCase(java.util.Locale.ROOT).contains("whale"))
            throw new AssertionError("No relevant sources returned");
        System.out.println("Search returned "+rows.size()+" references via "+rows.get(0).getAsJsonObject().get("provider").getAsString()+".");
    }
}
