package oracle;
import java.awt.*;
import java.util.function.Consumer;
import javax.swing.*;
import com.google.gson.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;

final class NativeProjects {
    private NativeProjects(){}
    static JsonArray conversations(JsonArray rows,String id){
        JsonArray result=new JsonArray();
        for(JsonElement item:rows){
            JsonObject row=item.getAsJsonObject();
            if(!id.isEmpty() && id.equals(value(row,"projectId")))result.add(obj("chatId",value(row,"id"),
                    "title",str(row,"title","New chat"),"snippet",value(row,"preview")));
        }
        return result;
    }
    static String[] labels(JsonArray projects){
        String[] names=new String[projects.size()];
        for(int i=0;i<names.length;i++){
            JsonObject p=projects.get(i).getAsJsonObject();
            names[i]=compact(value(p,"name"),40)+"    ·    "+num(p,"chats",0)+" chats    ·    "+num(p,"files",0)+" files";
        }
        return names;
    }
    static void open(Component parent,NativeClient client,Consumer<String> select,Consumer<String> error){
        client.async(()->client.get("api/projects").getAsJsonArray(),projects->{
            JComboBox<String> box=choice("Project",labels(projects));box.setPreferredSize(new Dimension(480,38));
            boolean empty=projects.isEmpty();
            JPanel body=stack(10,label("Projects",18,FG,true),
                    empty?note("Create your first project to group conversations."):box,
                    note("Project chats use project context and skip public web searches."),
                    note("Open Browser to add files or change project instructions."));
            Object[] actions=empty?new Object[]{"Create project","Cancel"}:new Object[]{"New chat","Browse chats","Create project","Cancel"};
            int option=JOptionPane.showOptionDialog(parent,body,"Projects",JOptionPane.DEFAULT_OPTION,
                    JOptionPane.PLAIN_MESSAGE,null,actions,actions[0]);
            if(option<0 || option==actions.length-1)return;
            if(empty || option==2){
                String name=JOptionPane.showInputDialog(parent,"Give the project a name","Create project",JOptionPane.PLAIN_MESSAGE);
                if(name==null)return;
                if(name.trim().isEmpty() || name.length()>200 || Chats.CREDENTIAL.matcher(name).find()){
                    error.accept("Use a name with 1 to 200 characters and no credentials.");return;
                }
                client.async(()->client.post("api/projects",obj("name",name.trim())),created->open(parent,client,select,error),error);
                return;
            }
            String project=value(projects.get(box.getSelectedIndex()).getAsJsonObject(),"id");
            if(option==0){
                client.async(()->chatId(client.post("api/chats",obj("projectId",project))),select,error);return;
            }
            client.async(()->conversations(client.get("api/chats").getAsJsonArray(),project),chats->{
                if(chats.isEmpty()){JOptionPane.showMessageDialog(parent,"There are no chats in this project yet.");return;}
                JsonObject selected=NativeFind.pick(parent,chats,"Project chats","Select a saved conversation from this project.");
                if(selected!=null)select.accept(value(selected,"chatId"));
            },error);
        },error);
    }
}
