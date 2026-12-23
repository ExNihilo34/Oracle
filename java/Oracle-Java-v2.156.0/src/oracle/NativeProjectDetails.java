package oracle;

import java.awt.*;
import java.awt.event.*;
import java.util.function.Consumer;
import javax.swing.*;
import javax.swing.event.*;
import com.google.gson.JsonObject;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;

/** Create or edit local project metadata without replacing instructions or files. */
final class NativeProjectDetails extends JPanel {
    final JTextField name=new JTextField();
    final JTextArea description=text("What are you working on?",2);
    final JCheckBox pin=new JCheckBox("Pin this project");
    final JLabel status=note(" ");
    final JButton save,back=button("Cancel",false,this::cancel);
    private final NativeClient client;
    private final JsonObject before;
    private final Consumer<String> done;
    private boolean busy;

    static String open(Component owner,NativeClient client,JsonObject initial){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(owner),"Project details",Dialog.ModalityType.APPLICATION_MODAL);
        String[] saved={""};
        NativeProjectDetails panel=new NativeProjectDetails(client,initial,id->{saved[0]=id;dialog.dispose();});
        if(owner instanceof NativeLibrary && value(initial,"id").isEmpty())
            dialog.setTitle("Create your first project to add a document");
        dialog.setContentPane(panel);dialog.setDefaultCloseOperation(WindowConstants.DO_NOTHING_ON_CLOSE);
        dialog.addWindowListener(new WindowAdapter(){public void windowClosing(WindowEvent e){panel.cancel();}});
        dialog.setMinimumSize(new Dimension(470,405));dialog.setSize(546,473);dialog.setLocationRelativeTo(owner);
        EventQueue.invokeLater(()->panel.name.requestFocusInWindow());dialog.setVisible(true);
        return saved[0];
    }
    NativeProjectDetails(NativeClient client,JsonObject initial,Consumer<String> done){
        super(new BorderLayout(0,9));this.client=client;this.done=done;before=initial;
        boolean create=value(initial,"id").isEmpty();
        setBackground(BG);setBorder(inset(20,23));
        JLabel title=label(create?"Create a project":"Edit project",23,FG,true);title.setFont(display(23,true));
        name.setText(value(initial,"name"));name.setCaretPosition(0);name.setBackground(PANEL);name.setForeground(FG);
        name.setBorder(inset(8,10));name.setCaretColor(MINT);inputFont(name,font(16,false));
        name.getAccessibleContext().setAccessibleName("Project name");
        description.setText(value(initial,"description"));description.setCaretPosition(0);description.setBorder(inset(8,10));
        pin.setOpaque(false);pin.setForeground(FG);pin.setFont(font(14,false));pin.setSelected(bool(initial,"starred",false));
        save=button(create?"Create project":"Save changes",true,this::submit);
        add(stack(9,title,note("Name"),name,note("Description   ·   Optional")),BorderLayout.NORTH);
        add(scroll(description,PANEL));
        add(stack(8,pin,status,line(panel(new BorderLayout()),row(7,back,save),5)),BorderLayout.SOUTH);
        DocumentListener edits=new DocumentListener(){
            public void insertUpdate(DocumentEvent e){validateFields();}
            public void removeUpdate(DocumentEvent e){validateFields();}
            public void changedUpdate(DocumentEvent e){}
        };
        name.getDocument().addDocumentListener(edits);description.getDocument().addDocumentListener(edits);
        pin.addItemListener(e->validateFields());
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control S"),"Save project",this::submit);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel",this::cancel);
        validateFields();
    }
    private boolean changed(){
        return !name.getText().trim().equals(value(before,"name")) || !description.getText().equals(value(before,"description"))
            || pin.isSelected()!=bool(before,"starred",false);
    }
    private void validateFields(){
        int size=description.getDocument().getLength();
        String error=name.getDocument().getLength()>200?"Use a name up to 200 characters.":
            size>2000?"Use a description up to 2,000 characters.":
            Chats.CREDENTIAL.matcher(name.getText()).find() || Chats.CREDENTIAL.matcher(description.getText()).find()?
            "Remove credentials to continue.":"";
        status.setText(error.isEmpty()?size+" / 2,000 characters    ·    Ctrl+S to save":error);
        status.setForeground(error.isEmpty()?SOFT:WARN);
        status.setToolTipText(status.getText());
        save.setEnabled(!busy && error.isEmpty() && !name.getText().trim().isEmpty() && changed());
    }
    private void cancel(){
        if(!busy && (!changed() || JOptionPane.showConfirmDialog(this,"Discard your changes?","Project details",
            JOptionPane.YES_NO_OPTION)==JOptionPane.YES_OPTION))done.accept("");
    }
    private void submit(){
        if(busy || !save.isEnabled())return;
        String id=value(before,"id");
        JsonObject payload=obj("name",name.getText().trim(),"description",description.getText(),"starred",pin.isSelected());
        if(!id.isEmpty())for(String field:new String[]{"name","description","starred"})payload.add("expected_"+field,before.get(field));
        busy=true;save.setEnabled(false);back.setEnabled(false);name.setEditable(false);description.setEditable(false);pin.setEnabled(false);
        status.setText("Saving…");
        client.async(()->chatId(client.post(id.isEmpty()?"api/projects":"api/projects/"+id+"/details",payload)),done,error->{
            busy=false;back.setEnabled(true);name.setEditable(true);description.setEditable(true);pin.setEnabled(true);validateFields();
            status.setText(error);status.setForeground(WARN);status.setToolTipText(error);
        });
    }
}
