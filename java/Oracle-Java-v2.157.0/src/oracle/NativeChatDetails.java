package oracle;
import com.google.gson.*;
import java.awt.*;
import javax.swing.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;
final class NativeChatDetails extends JPanel {
    final JTextArea title=text("Chat title",2),rules=text("Instructions for future replies",3);
    final JCheckBox star=new JCheckBox("Pin chat"),archive=new JCheckBox("Archive chat");
    final JLabel status=note(" ");
    final JComboBox<String> project=choice("Chat project",new String[]{"Loading projects…"});
    private JsonArray projects;
    void projects(JsonArray available){
        String initial=value(original,"projectId");
        projects=null;
        project.removeAllItems();project.addItem("No project");
        int selected=initial.isEmpty()?0:-1,i=0;
        for(String label:NativeProjects.labels(available)){
            if(initial.equals(value(available.get(i).getAsJsonObject(),"id")))selected=i+1;
            project.addItem(label);i++;
        }
        if(selected<0){project.addItem("Current project unavailable");selected=i+1;}
        project.setSelectedIndex(selected);projects=available;
        project.setEnabled(!saving && (available.size()>0 || !initial.isEmpty()));validateDraft();
    }
    private String destination(){
        int i=project.getSelectedIndex();
        if(projects==null || i<0 || i>projects.size())return value(original,"projectId");
        return i==0?"":value(projects.get(i-1).getAsJsonObject(),"id");
    }
    final JButton save=button("Save changes",true,this::submit),cancel=button("Cancel",false,this::cancel);
    private final NativeClient client;
    private final JsonObject original;
    private final java.util.function.Consumer<JsonObject> close;
    private boolean saving;

    static void edit(Component parent,NativeClient client,JsonObject previous,java.util.function.Consumer<JsonObject> saved){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(parent),"Chat details",Dialog.ModalityType.APPLICATION_MODAL);
        NativeChatDetails form=new NativeChatDetails(client,previous,result->{dialog.dispose();if(result!=null)saved.accept(result);});
        client.async(()->client.get("api/projects").getAsJsonArray(),form::projects,error->{
            form.project.removeAllItems();form.project.addItem("Projects unavailable");form.project.setToolTipText(error);
        });
        dialog.setContentPane(form);dialog.setDefaultCloseOperation(WindowConstants.DO_NOTHING_ON_CLOSE);
        dialog.addWindowListener(new java.awt.event.WindowAdapter(){public void windowClosing(java.awt.event.WindowEvent e){form.cancel();}});
        dialog.setMinimumSize(new Dimension(480,498));dialog.setSize(541,554);dialog.setLocationRelativeTo(parent);
        EventQueue.invokeLater(()->{form.title.requestFocusInWindow();form.title.selectAll();});dialog.setVisible(true);
    }
    NativeChatDetails(NativeClient client,JsonObject previous,java.util.function.Consumer<JsonObject> close){
        super(new BorderLayout(0,10));this.client=client;this.original=previous;this.close=close;
        setBackground(BG);setBorder(inset(18,22));
        JLabel heading=label("Chat details",23,FG,true);heading.setFont(display(23,true));
        title.setText(value(previous,"title"));rules.setText(value(previous,"systemPrompt"));
        star.setSelected(bool(previous,"starred",false));archive.setSelected(bool(previous,"archived",false));
        NativeWorkspace.toggle(star);NativeWorkspace.toggle(archive);
        archive.setToolTipText("Open archived conversations in Your library → Chats.");
        javax.swing.event.DocumentListener changes=new javax.swing.event.DocumentListener(){
            public void insertUpdate(javax.swing.event.DocumentEvent e){validateDraft();}
            public void removeUpdate(javax.swing.event.DocumentEvent e){validateDraft();}
            public void changedUpdate(javax.swing.event.DocumentEvent e){}
        };
        for(JTextArea a:new JTextArea[]{title,rules}){
            a.setBorder(inset(8,10));a.setCaretPosition(0);a.getDocument().addDocumentListener(changes);
        }
        star.addItemListener(e->validateDraft());archive.addItemListener(e->validateDraft());
        JScrollPane top=scroll(title,PANEL);top.setPreferredSize(new Dimension(438,61));
        project.setEnabled(false);project.setPreferredSize(new Dimension(420,35));
        project.setToolTipText("Choose a project for future replies. Changing this keeps web search off.");
        project.addActionListener(e->{if(projects!=null)validateDraft();});
        add(stack(8,heading,note("Title"),top,row(21,star,archive),note("Project"),project,
            note("Instructions for future replies in this chat")),BorderLayout.NORTH);
        add(scroll(rules,PANEL));
        add(stack(9,status,line(panel(new BorderLayout()),row(7,cancel,save),8)),BorderLayout.SOUTH);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control S"),"Save chat",this::submit);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel",this::cancel);
        validateDraft();
    }
    private JsonObject draft(){
        JsonObject delta=obj("expected",value(original,"updatedAt"));
        if(!title.getText().trim().equals(value(original,"title")))delta.addProperty("title",title.getText().trim());
        if(!rules.getText().equals(value(original,"systemPrompt")))delta.addProperty("systemPrompt",rules.getText());
        if(star.isSelected()!=bool(original,"starred",false))delta.addProperty("starred",star.isSelected());
        if(archive.isSelected()!=bool(original,"archived",false))delta.addProperty("archived",archive.isSelected());
        if(!destination().equals(value(original,"projectId"))){
            delta.addProperty("projectId",destination());delta.add("tools",obj("web",false));
        }
        return delta;
    }
    private void validateDraft(){
        boolean longTitle=title.getDocument().getLength()>500;
        int count=rules.getDocument().getLength();
        String problem=longTitle?"Keep the title within 500 characters.":count>200000?"Use up to 200,000 instruction characters.":
            Chats.CREDENTIAL.matcher(title.getText()).find() || Chats.CREDENTIAL.matcher(rules.getText()).find()?
            "Remove credentials before saving.":"";
        if(problem.isEmpty() && !destination().equals(value(original,"projectId")))
            message("Changing project keeps web search off for this chat.",false);
        else message(problem.isEmpty()?String.format(java.util.Locale.ROOT,"%,d instruction characters    ·    Ctrl+S to save",count):problem,!problem.isEmpty());
        save.setEnabled(!saving && problem.isEmpty() && draft().size()>1);
    }
    private void message(String value,boolean error){
        status.setText(value);status.setForeground(error?WARN:SOFT);status.setToolTipText(value);
    }
    private void cancel(){
        if(!saving && (draft().size()==1 || JOptionPane.showConfirmDialog(this,"Discard changes to this chat?","Chat details",
            JOptionPane.YES_NO_OPTION,JOptionPane.QUESTION_MESSAGE)==JOptionPane.YES_OPTION))close.accept(null);
    }
    private void busy(boolean active){
        saving=active;title.setEditable(!active);rules.setEditable(!active);
        project.setEnabled(!active && projects!=null && (!projects.isEmpty() || !value(original,"projectId").isEmpty()));
        star.setEnabled(!active);archive.setEnabled(!active);cancel.setEnabled(!active);save.setEnabled(false);
    }
    private void submit(){
        if(saving || !save.isEnabled())return;
        String id=value(original,"id");JsonObject delta=draft();
        if(!id.matches("[a-f0-9]{8,32}")){message("Reopen the chat to save.",true);return;}
        busy(true);message("Saving…",false);
        client.async(()->client.post("api/chats/"+id+"/details",delta),close,error->{
            busy(false);validateDraft();message(error,true);
        });
    }
}
