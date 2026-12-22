package oracle;
import javax.swing.*;
public final class NativeDraftsTest {
    private static void test(){
        JTextArea input=new JTextArea();
        try(NativeDrafts editor=new NativeDrafts(input)){
            input.setText("A");input.append("B");
            input.getActionMap().get("Undo draft").actionPerformed(null);
            if(!"A".equals(input.getText()))throw new AssertionError();
            input.getActionMap().get("Redo draft").actionPerformed(null);
            input.select(0,2);
            editor.switchTo("a","b");input.getActionMap().get("Undo draft").actionPerformed(null);
            if(!input.getText().isEmpty())throw new AssertionError("Undo crossed a chat");
            input.setText("Other");editor.switchTo("b","a");
            if(!"AB".equals(input.getSelectedText()))throw new AssertionError("Lost selection");
            editor.sent("a");input.getActionMap().get("Undo draft").actionPerformed(null);
            if(!input.getText().isEmpty())throw new AssertionError("Send was undone");
            editor.switchTo("a","b");if(!"Other".equals(input.getText()))throw new AssertionError();
            input.setEditable(false);input.setText("Noneditable draft");input.setEditable(true);input.setText("");
            input.getActionMap().get("Undo draft").actionPerformed(null);
            if(!input.getText().isEmpty())throw new AssertionError("Restored a discarded draft");
        }
    }
    public static void main(String[] args)throws Exception{
        SwingUtilities.invokeAndWait(NativeDraftsTest::test);
        System.out.println("Undo, redo, per-chat selection and send boundaries passed.");
    }
}
