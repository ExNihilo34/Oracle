package oracle;
import com.google.gson.*;
import static oracle.Util.*;
public final class NativeProjectsTest {
    private static void layout(java.awt.Container component){
        component.doLayout();
        for(java.awt.Component child:component.getComponents())if(child instanceof java.awt.Container)layout((java.awt.Container)child);
    }
    private static void snapshot(String[] args,javax.swing.JPanel panel,String name,int width,int height){
        panel.setSize(width,height);layout(panel);layout(panel);
        if(args.length==0)return;
        java.awt.image.BufferedImage shot=new java.awt.image.BufferedImage(width,height,1);
        java.awt.Graphics2D g=shot.createGraphics();panel.printAll(g);g.dispose();
        try{javax.imageio.ImageIO.write(shot,"png",new java.io.File(args[0],name+"-"+width+".png"));}
        catch(Exception e){throw new AssertionError(e);}
    }
    public static void main(String[] args){
        JsonArray rows=new JsonArray();rows.add(obj("id","c1","projectId","p1","title","First","preview","note"));
        rows.add(obj("id","c2","projectId","p2","title","Other"));rows.add(obj("id","c3","title","Unassigned"));
        JsonArray hits=NativeProjects.conversations(rows,"p1");
        if(hits.size()!=1 || !"c1".equals(str(hits.get(0).getAsJsonObject(),"chatId","")))throw new AssertionError();
        if(!NativeProjects.conversations(rows,"").isEmpty())throw new AssertionError();
        JsonArray projects=new JsonArray();projects.add(obj("id","abcdef1234","name","Coastal survey","chats",2,"files",3,"starred",true,"description","Mapping the northern shoreline"));

        if(!NativeProjects.labels(projects)[0].contains("2 chats"))throw new AssertionError();
        projects.add(obj("name","Field notes","chats",0,"files",1));
        try{javax.swing.SwingUtilities.invokeAndWait(()->{
            JsonArray similar=new JsonArray();
            similar.add(obj("id","123456789","name","Field notes","description","South coast"));
            similar.add(obj("id","987654321","name","Field notes","description","North coast"));
            NativeDocument.Destination choice=new NativeDocument.Destination(similar,"","Tides.txt",250,()->{});
            if(choice.confirm.isEnabled())throw new AssertionError("Unscoped confirmation must require a project");
            choice.list.setSelectedIndex(1);
            if(!choice.hint.getText().equals("North coast"))throw new AssertionError("Ambiguous names");
            snapshot(args,choice,"destination",504,320);choice.confirm.doClick(0);
            if(!choice.accepted.equals("987654321"))throw new AssertionError("Wrong project");
            NativeDocument.Destination scoped=new NativeDocument.Destination(similar,"123456789","Tides.txt",250,()->{});
            if(scoped.list.getSelectedIndex()!=0 || !scoped.accepted.isEmpty())throw new AssertionError("Review before saving");
            NativeProjects.Picker view=new NativeProjects.Picker(projects,()->{});
            if(!view.chats.isEnabled())throw new AssertionError("First project");
            snapshot(args,view,"projects",510,354);snapshot(args,view,"projects",598,466);
            NativeProjectDetails details=new NativeProjectDetails(null,projects.get(0).getAsJsonObject(),id->{});
            snapshot(args,details,"details",465,368);
            if(details.status.getHeight()<14)throw new AssertionError("Project validation must be visible");
            view.pinned.doClick(0);
            if(view.list.getModel().getSize()!=1 || view.list.getSelectedValue()!=projects.get(0))throw new AssertionError("Pinned");
            view.filter.setText("field");
            if(view.edit.isEnabled())throw new AssertionError("Pinned and filter");
            view.pinned.doClick(0);
            if(!view.edit.isEnabled() || view.list.getSelectedValue()!=projects.get(1))throw new AssertionError("Return to matches");
            if(details.description.getHeight()<34)throw new AssertionError("Description");
            view.filter.setText("shoreLINE   surVéy");
            if(view.list.getModel().getSize()!=1 || view.list.getSelectedValue()!=projects.get(0))throw new AssertionError("Description filter");
            view.filter.setText("FIELD");
            if(view.chats.isEnabled() || view.list.getSelectedValue()!=projects.get(1))throw new AssertionError("Filter");
            view.filter.setText("missing");view.filter.postActionEvent();
            view.getActionMap().get("Edit project").actionPerformed(null);
            if(view.edit.isEnabled() || view.start.isEnabled() || view.library.isEnabled() || view.result!=-1)throw new AssertionError("Empty");
            view.filter.setText("");view.filter.getActionMap().get("DOWN").actionPerformed(null);
            view.getActionMap().get("Edit project").actionPerformed(null);
            if(view.result!=4)throw new AssertionError("Edit shortcut");
            view.getActionMap().get("New chat").actionPerformed(null);
            if(view.result!=0)throw new AssertionError("Chat shortcut");
            view.filter.postActionEvent();
            if(view.result!=2 || view.list.getSelectedValue()!=projects.get(1))throw new AssertionError("Open library");
        });}catch(Exception error){throw new AssertionError(error);}
        System.out.println("Native project counts and conversation isolation passed.");
    }
}
