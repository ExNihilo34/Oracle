package oracle;

import com.google.gson.JsonObject;
import java.awt.*;
import java.awt.event.*;
import javax.swing.*;
import javax.swing.event.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;

/** Instructions apply to a single local project. Keep the draft visible on save failure. */
final class NativeInstructions extends JPanel {
    final JTextArea editor=text("Project instructions",2);
    final JButton save=button("Save instructions",true,this::submit);
    final JButton cancel=button("Cancel",false,this::cancel);
    final JLabel status=note(" ");
    private final NativeClient client;
    private final String project,original;
    private final Runnable close;
    private boolean saving;

    static void open(Component owner,NativeClient client,JsonObject project){
        JDialog window=new JDialog(SwingUtilities.getWindowAncestor(owner),"Project instructions",Dialog.ModalityType.APPLICATION_MODAL);
        NativeInstructions body=new NativeInstructions(client,project,window::dispose);
        window.setDefaultCloseOperation(WindowConstants.DO_NOTHING_ON_CLOSE);
        window.addWindowListener(new WindowAdapter(){
            @Override public void windowClosing(WindowEvent event){body.cancel();}
        });
        window.setContentPane(body);window.setSize(558,445);window.setMinimumSize(new Dimension(510,340));
        window.setLocationRelativeTo(owner);
        EventQueue.invokeLater(()->body.editor.requestFocusInWindow());
        window.setVisible(true);
    }
    NativeInstructions(NativeClient client,JsonObject info,Runnable close){
        super(new BorderLayout(0,15));this.client=client;this.close=close;
        project=value(info,"id");original=value(info,"instructions");
        if(!project.matches("[a-f0-9]{8,32}"))throw new Problem(400,"Choose a project.");
        setBackground(BG);setBorder(inset(20,23));
        JLabel heading=label(value(info,"name"),21,FG,true);heading.setFont(display(21,true));
        add(stack(6,heading,note("Applies to future replies in this project. Clear the text to remove it.")),BorderLayout.NORTH);
        editor.setText(original);editor.setCaretPosition(0);editor.setBorder(inset(8,10));
        editor.getDocument().addDocumentListener(new DocumentListener(){
            public void insertUpdate(DocumentEvent e){validateDraft();}
            public void removeUpdate(DocumentEvent e){validateDraft();}
            public void changedUpdate(DocumentEvent e){}
        });
        JPanel area=surface(new BorderLayout(),PANEL,6);area.add(scroll(editor,PANEL));add(area);
        JPanel actions=panel(new FlowLayout(FlowLayout.RIGHT,7,0));actions.add(cancel);actions.add(save);
        add(stack(10,status,actions),BorderLayout.SOUTH);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control S"),"Save project instructions",this::submit);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel editing",this::cancel);
        validateDraft();
    }
    private void validateDraft(){
        int chars=editor.getDocument().getLength();
        boolean invalid=chars>200000;
        String text=invalid?"":editor.getText();
        boolean secret=Chats.CREDENTIAL.matcher(text).find();
        showStatus(invalid?"Use at most 200,000 characters.":secret?"Remove credentials to continue.":
            String.format(java.util.Locale.ROOT,"%,d characters    ·    Ctrl+S to save",chars),invalid || secret);
        save.setEnabled(!saving && !invalid && !secret && !text.equals(original));
    }
    private void showStatus(String note,boolean error){
        status.setText(note);status.setToolTipText(note);status.setForeground(error?WARN:SOFT);
    }
    private void cancel(){
        if(saving)return;
        if(!editor.getText().equals(original) && JOptionPane.showConfirmDialog(this,"Discard changes to the project instructions?",
                "Project instructions",JOptionPane.YES_NO_OPTION,JOptionPane.QUESTION_MESSAGE)!=JOptionPane.YES_OPTION)return;
        close.run();
    }
    private void submit(){
        if(saving || !save.isEnabled())return;
        String next=editor.getText();
        saving=true;save.setEnabled(false);cancel.setEnabled(false);editor.setEditable(false);
        showStatus("Saving…",false);
        client.async(()->client.post("api/projects/"+project+"/instructions",obj("expected",original,"instructions",next)),
            result->close.run(),error->{
                saving=false;editor.setEditable(true);cancel.setEnabled(true);validateDraft();
                showStatus(error,true);editor.requestFocusInWindow();
            });
    }
}
