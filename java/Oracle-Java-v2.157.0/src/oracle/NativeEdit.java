package oracle;

import java.awt.*;
import java.awt.event.*;
import javax.swing.*;
import javax.swing.event.*;
import static oracle.NativeTheme.*;
import static oracle.Util.*;

/** Explicit local-only edit. Keep the unsent composer independent and let the server retain the original branch. */
final class NativeEdit extends JPanel {
    final JTextArea editor=text("Edited message",4);
    final JButton send=button("Send edit",true,this::submit);
    final JButton cancel=button("Cancel",false,this::cancel);
    final JLabel status=note(" ");
    private final NativeClient client;
    private final String path,revision,original,effort;
    private final Runnable done,close;
    private boolean posting;

    static void open(Component owner,NativeClient client,String path,String revision,String original,String effort,Runnable done){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(owner),"Edit message",Dialog.ModalityType.APPLICATION_MODAL);
        NativeEdit panel=new NativeEdit(client,path,revision,original,effort,done,dialog::dispose);
        dialog.setDefaultCloseOperation(WindowConstants.DO_NOTHING_ON_CLOSE);
        dialog.addWindowListener(new WindowAdapter(){
            @Override public void windowClosing(WindowEvent event){panel.cancel();}
        });
        dialog.setContentPane(panel);dialog.setSize(584,430);dialog.setMinimumSize(new Dimension(530,320));
        dialog.setLocationRelativeTo(owner);
        EventQueue.invokeLater(()->panel.editor.requestFocusInWindow());
        dialog.setVisible(true);
    }
    NativeEdit(NativeClient client,String path,String revision,String original,String effort,Runnable done,Runnable close){
        super(new BorderLayout(0,14));this.client=client;this.path=path;this.revision=revision;this.original=original;
        this.effort=effort;this.done=done;this.close=close;
        if(!path.matches("api/chats/[a-f0-9]{8,32}/messages/[a-f0-9]{8,32}/edit") || revision.isEmpty())
            throw new Problem(400,"Open this chat again to edit.");
        setBackground(BG);setBorder(inset(20,23));
        JLabel heading=label("Edit message",22,FG,true);heading.setFont(display(22,true));
        add(stack(5,heading,note("Sending starts a new version. The original conversation stays available."),
                note("Original pictures stay attached. Web search will be off for this chat.")),BorderLayout.NORTH);
        editor.setText(original);editor.setCaretPosition(0);editor.setBorder(inset(8,10));
        editor.getDocument().addDocumentListener(new DocumentListener(){
            public void insertUpdate(DocumentEvent e){validateDraft();}
            public void removeUpdate(DocumentEvent e){validateDraft();}
            public void changedUpdate(DocumentEvent e){}
        });
        JPanel area=surface(new BorderLayout(),PANEL,6);area.add(scroll(editor,PANEL));add(area);
        JPanel actions=panel(new FlowLayout(FlowLayout.RIGHT,7,0));actions.add(cancel);actions.add(send);
        add(stack(10,status,actions),BorderLayout.SOUTH);
        key(editor,WHEN_FOCUSED,KeyStroke.getKeyStroke("control ENTER"),"Send edit",this::submit);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel editing",this::cancel);
        validateDraft();
    }
    private void validateDraft(){
        boolean large=editor.getDocument().getLength()>2000000;
        String text=large?"":editor.getText();
        boolean sensitive=Chats.CREDENTIAL.matcher(text).find();
        showStatus(large?"Use at most 2,000,000 characters.":sensitive?"Remove credentials before sending.":
            "Ctrl+Enter to send    ·    Esc to cancel",large||sensitive);
        send.setEnabled(!posting && !large && !sensitive && !text.trim().isEmpty() && !text.equals(original));
    }
    private void showStatus(String note,boolean error){
        status.setText(note);status.setToolTipText(note);status.setForeground(error?WARN:SOFT);
    }
    private void cancel(){
        if(posting)return;
        if(!editor.getText().equals(original) && JOptionPane.showConfirmDialog(this,"Discard your edit?",
                "Edit message",JOptionPane.YES_NO_OPTION,JOptionPane.QUESTION_MESSAGE)!=JOptionPane.YES_OPTION)return;
        close.run();
    }
    private void submit(){
        if(posting || !send.isEnabled())return;
        String next=editor.getText();
        posting=true;send.setEnabled(false);cancel.setEnabled(false);editor.setEditable(false);
        showStatus("Sending a new version…",false);
        client.async(()->client.post(path,obj("expected",revision,"content",next,"searchWeb",false,"effort",effort)),
            result->{close.run();done.run();},error->{
                posting=false;editor.setEditable(true);cancel.setEnabled(true);validateDraft();
                showStatus(error,true);editor.requestFocusInWindow();
            });
    }
}
