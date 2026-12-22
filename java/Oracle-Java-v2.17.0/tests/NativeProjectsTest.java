package oracle;
import com.google.gson.*;
import static oracle.Util.*;
public final class NativeProjectsTest {
    public static void main(String[] args){
        JsonArray rows=new JsonArray();rows.add(obj("id","c1","projectId","p1","title","First","preview","note"));
        rows.add(obj("id","c2","projectId","p2","title","Other"));rows.add(obj("id","c3","title","Unassigned"));
        JsonArray hits=NativeProjects.conversations(rows,"p1");
        if(hits.size()!=1 || !"c1".equals(str(hits.get(0).getAsJsonObject(),"chatId","")))throw new AssertionError();
        if(!NativeProjects.conversations(rows,"").isEmpty())throw new AssertionError();
        JsonArray projects=new JsonArray();projects.add(obj("name","One","chats",2,"files",3));
        if(!NativeProjects.labels(projects)[0].contains("2 chats"))throw new AssertionError();
        System.out.println("Native project counts and conversation isolation passed.");
    }
}
