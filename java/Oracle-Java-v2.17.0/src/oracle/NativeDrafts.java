package oracle;

import java.util.HashMap;
import java.util.Map;
import javax.swing.*;
import javax.swing.undo.*;
import static oracle.NativeTheme.key;

/** Session drafts never cross chat boundaries, get sent as undo data, or write files. */
final class NativeDrafts implements AutoCloseable {
    private static final class Saved {
        final String text;
        final int dot,mark;
        Saved(JTextArea field){
            text=field.getText();dot=field.getCaret().getDot();mark=field.getCaret().getMark();
        }
    }
    private final JTextArea input;
    private final Map<String,Saved> drafts=new HashMap<>();
    private final UndoManager edits=new UndoManager();
    private boolean discarded;
    NativeDrafts(JTextArea field){
        input=field;
        edits.setLimit(100);
        input.getDocument().addUndoableEditListener(event->{
            boolean skip=!input.isEditable() || input.getDocument().getLength()>200000 ||
                    Chats.CREDENTIAL.matcher(input.getText()).find();
            // A delete event also holds the removed text. Never undo a rejected draft back into view.
            if(skip || discarded)edits.discardAllEdits();else edits.addEdit(event.getEdit());
            discarded=skip;
        });
        key(input,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("control Z"),"Undo draft",()->{
            if(input.isEditable() && edits.canUndo())edits.undo();
        });
        for(String combo:new String[]{"control Y","control shift Z"})
            key(input,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke(combo),"Redo draft",()->{
                if(input.isEditable() && edits.canRedo())edits.redo();
            });
    }
    void switchTo(String current,String next){
        if(current.equals(next))return;
        String text=input.getText();
        if(text.isEmpty() || Chats.CREDENTIAL.matcher(text).find())drafts.remove(current);
        else drafts.put(current,new Saved(input));
        Saved restored=drafts.remove(next);
        input.setText(restored==null?"":restored.text);
        if(restored!=null){input.setCaretPosition(restored.mark);input.moveCaretPosition(restored.dot);}
        edits.discardAllEdits();
    }
    void sent(String id){drafts.remove(id);input.setText("");edits.discardAllEdits();discarded=false;}
    @Override public void close(){drafts.clear();edits.discardAllEdits();}
}
