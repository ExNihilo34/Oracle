package oracle;

import java.awt.*;
import java.io.*;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.Base64;
import javax.swing.*;
import com.google.gson.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;

/** A user-selected file snapshot. No paths, additional files or folder access are sent to the server. */
final class NativeDocument {
    static final int MAX=20<<20;
    final String name;
    private final byte[] data;

    private NativeDocument(String name,byte[] data){this.name=name;this.data=data;}
    static Path dropped(Object value){
        if(!(value instanceof java.util.List<?>) || ((java.util.List<?>)value).size()!=1 ||
              !(((java.util.List<?>)value).get(0) instanceof File))throw new Problem(400,"Drop a single document.");
        Path path=((File)((java.util.List<?>)value).get(0)).toPath();
        if(!path.isAbsolute() || path.getFileName()==null || path.toString().startsWith("\\\\") ||
                path.toString().startsWith("//"))throw new Problem(400,"Choose a local file.");
        return path;
    }
    static NativeDocument read(Path path)throws IOException{
        local(path);
        BasicFileAttributes attr=Files.readAttributes(path,BasicFileAttributes.class,LinkOption.NOFOLLOW_LINKS);
        if(!attr.isRegularFile())throw new Problem(400,"Choose a document on this computer.");
        if(attr.size()==0 || attr.size()>MAX)throw new Problem(413,"Choose a nonempty document up to 20 MiB.");
        String name=path.getFileName().toString();
        Library.checkText(name);
        byte[] data;
        try(InputStream in=Files.newInputStream(path,LinkOption.NOFOLLOW_LINKS)){data=Request.bytes(in,MAX);}
        if(data.length!=attr.size())throw new Problem(409,"The document changed while opening. Select it again.");
        String type=LibraryExtractor.kind(name,data);
        if(type.equals("text") || type.equals("html"))Library.checkText(LibraryExtractor.decode(data));
        return new NativeDocument(name,data);
    }
    JsonObject upload(NativeClient client,String project)throws IOException{
        if(!project.matches("[a-f0-9]{8,32}"))throw new Problem(400,"Choose an existing project.");
        return client.post("api/projects/"+project+"/files",obj("name",name,"data",Base64.getEncoder().encodeToString(data)));
    }
    static Path choose(Component owner){
        FileDialog dialog=new FileDialog((Frame)SwingUtilities.getWindowAncestor(owner),"Choose a document up to 20 MiB",FileDialog.LOAD);
        try{
            dialog.setVisible(true);
            if(dialog.getFile()==null || dialog.getDirectory()==null)return null;
            return Paths.get(dialog.getDirectory(),dialog.getFile());
        }finally{dialog.dispose();}
    }
    static final class Destination extends JPanel {
        final JComboBox<String> list;
        final JButton confirm;
        final JLabel hint=note(" ");
        final JsonArray projects;
        String accepted="";
        Destination(JsonArray projects,String preferred,String file,int bytes,Runnable close){
            super(new BorderLayout(0,17));this.projects=projects;
            setBackground(BG);setBorder(inset(19,22));
            list=choice("Destination project",NativeProjects.labels(projects));
            list.setPreferredSize(new Dimension(460,39));
            list.setSelectedIndex(projects.size()==1 && preferred.isEmpty()?0:-1);
            for(int i=0;i<projects.size();i++)if(!preferred.isEmpty() && preferred.equals(value(projects.get(i).getAsJsonObject(),"id")))
                list.setSelectedIndex(i);
            JLabel title=label(compact(file,55),18,FG,true);title.setIcon(glyph("folder",17,MINT));title.setIconTextGap(9);
            confirm=button("Add file",true,()->{
                String target=target();if(target.isEmpty())return;
                accepted=target;close.run();
            });
            JButton cancel=button("Cancel",false,close);
            list.addActionListener(e->describe());describe();
            add(stack(7,title,note(String.format(java.util.Locale.ROOT,"%,d bytes",bytes)),
                      label("Add to project",14,FG,true),list,hint),BorderLayout.NORTH);
            add(stack(5,note("Oracle saves a copy and extracts text for chats in this project."),
                      note("The original stays in place. Project chats skip public web search.")));
            add(line(panel(new BorderLayout()),row(5,cancel,confirm),6),BorderLayout.SOUTH);
            key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel",close);
        }
        private String target(){
            int i=list.getSelectedIndex();return i<0?"":value(projects.get(i).getAsJsonObject(),"id");
        }
        private void describe(){
            boolean ready=target().matches("[a-f0-9]{8,32}");
            confirm.setEnabled(ready);
            String detail="Choose the project that should receive this file.";
            if(ready){
                JsonObject p=projects.get(list.getSelectedIndex()).getAsJsonObject();
                String description=value(p,"description").trim();
                detail=compact(description.isEmpty()?value(p,"name"):description,72);
            }
            hint.setText(detail);list.getAccessibleContext().setAccessibleDescription(detail);
        }
    }
    String confirm(Component owner,JsonArray projects,String preferred){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(owner),"Add a document",Dialog.ModalityType.APPLICATION_MODAL);
        Destination view=new Destination(projects,preferred,name,data.length,dialog::dispose);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);dialog.setContentPane(view);
        dialog.setMinimumSize(new Dimension(498,344));dialog.setSize(529,363);dialog.setLocationRelativeTo(owner);
        EventQueue.invokeLater(()->view.list.requestFocusInWindow());dialog.setVisible(true);
        return view.accepted;
    }
}
