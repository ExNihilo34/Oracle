package oracle;

import com.google.gson.*;
import java.awt.*;
import javax.swing.*;
import javax.swing.event.*;
import java.util.function.Consumer;
import static oracle.NativeTheme.*;
import static oracle.Util.*;

/** Local feedback stays on the rated branch. No network requests while editing. */
final class NativeFeedback extends JPanel {
    final JTextArea editor=text("What should Oracle keep or change?",4);
    final JLabel status=note(" ");
    final JButton save;
    private final JsonObject original;
    final java.util.List<JCheckBox> reasons=new java.util.ArrayList<>();
    NativeFeedback(JsonObject reaction,Consumer<JsonObject> submit,Runnable cancel){
        super(new BorderLayout(0,14));
        original=reaction.deepCopy();
        setBorder(inset(18,22));setBackground(BG);
        boolean positive="up".equals(str(original,"value",""));
        JLabel title=label(positive?"What worked well?":"What could be better?",22,FG,true);
        title.setFont(display(22,true));title.setIcon(glyph(positive?"thumbUp":"thumbDown",20,MINT));title.setIconTextGap(12);
        add(stack(8,title,note("Saved with this chat. Oracle may use it in the next reply.")),BorderLayout.NORTH);
        editor.setBorder(inset(7,9));editor.setText(str(original,"note",""));editor.setCaretPosition(0);
        JPanel area=surface(new BorderLayout(),PANEL,6);
        area.add(scroll(editor,PANEL));
        JPanel center=panel(new BorderLayout(0,12));center.add(area);
        if(!positive){
            JPanel choices=panel(new GridLayout(0,2,10,4));
            choices.getAccessibleContext().setAccessibleName("What went wrong");
            JsonArray current=ChatsHistory.items(original,"reasons");
            for(String reason:ChatsHistory.feedbackReasons()){
                JCheckBox reasonBox=new JCheckBox(reason,current.contains(new JsonPrimitive(reason)));
                reasonBox.setFont(font(13,false));reasonBox.setForeground(FG);reasonBox.setOpaque(false);
                reasonBox.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
                reasonBox.setIconTextGap(7);reasonBox.setBorder(inset(3,2));
                reasonBox.setIcon(new Icon(){
                    public int getIconWidth(){return 18;}
                    public int getIconHeight(){return 18;}
                    public void paintIcon(Component c,Graphics g,int x,int y){
                        Graphics2D a=smooth(g);
                        try{
                            boolean on=reasonBox.isSelected();
                            a.setColor(on?ACCENT:PANEL);a.fillRoundRect(x+1,y+1,16,16,7,7);
                            a.setColor(on?ACCENT:SOFT);a.drawRoundRect(x+1,y+1,16,16,7,7);
                            if(on)glyph("check",15,ON_ACCENT).paintIcon(c,a,x+2,y+2);
                        }finally{a.dispose();}
                    }
                });
                reasonBox.addItemListener(event->validateNote());
                reasons.add(reasonBox);choices.add(reasonBox);
            }
            center.add(choices,BorderLayout.NORTH);
        }
        add(center);
        save=button("Save feedback",true,()->{
            JsonObject next=payload();
            if(next!=null)submit.accept(next);
        });
        JPanel actions=panel(new FlowLayout(FlowLayout.RIGHT,6,0));
        actions.add(button("Cancel",false,cancel));actions.add(save);
        add(stack(10,status,actions),BorderLayout.SOUTH);
        editor.getDocument().addDocumentListener(new DocumentListener(){
            public void insertUpdate(DocumentEvent e){validateNote();}
            public void removeUpdate(DocumentEvent e){validateNote();}
            public void changedUpdate(DocumentEvent e){}
        });
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control ENTER"),"Save feedback",()->save.doClick(0));
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel feedback",cancel);
        validateNote();
    }
    private JsonObject payload(){
        if(editor.getDocument().getLength()>500)return null;
        String words=editor.getText().trim();
        if(Chats.CREDENTIAL.matcher(words).find())return null;
        JsonObject result=original.deepCopy();result.remove("at");
        if(words.isEmpty())result.remove("note");else result.addProperty("note",words);
        JsonArray selected=new JsonArray();
        for(JCheckBox box:reasons)if(box.isSelected())selected.add(box.getText());
        if(selected.isEmpty())result.remove("reasons");else result.add("reasons",selected);
        return result;
    }
    private void validateNote(){
        int n=editor.getDocument().getLength();
        JsonObject updated=payload();
        status.setForeground(updated==null?WARN:SOFT);
        status.setText(n>500?"Use at most 500 characters.":updated==null?"Remove credentials before saving.":n+" / 500     ·     Ctrl+Enter to save");
        status.getAccessibleContext().setAccessibleName(status.getText());
        editor.getAccessibleContext().setAccessibleDescription(status.getText());
        save.setEnabled(updated!=null && (!str(updated,"note","").equals(str(original,"note","")) ||
                !ChatsHistory.items(updated,"reasons").equals(ChatsHistory.items(original,"reasons"))));
    }
    static JsonObject open(Component owner,JsonObject reaction){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(owner),"Reply feedback",Dialog.ModalityType.APPLICATION_MODAL);
        JsonObject[] result={null};
        NativeFeedback panel=new NativeFeedback(reaction,answer->{result[0]=answer;dialog.dispose();},dialog::dispose);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);dialog.setContentPane(panel);
        boolean choices=!panel.reasons.isEmpty();
        dialog.setMinimumSize(choices?new Dimension(518,432):new Dimension(446,314));
        dialog.setSize(choices?new Dimension(540,468):new Dimension(500,350));dialog.setLocationRelativeTo(owner);
        SwingUtilities.invokeLater(()->panel.editor.requestFocusInWindow());
        dialog.setVisible(true);return result[0];
    }
}
