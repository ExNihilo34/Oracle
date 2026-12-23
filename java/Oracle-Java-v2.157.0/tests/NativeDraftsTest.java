package oracle;
import javax.swing.*;
public final class NativeDraftsTest {
    private static void test(){
        JTextArea input=new JTextArea();
        try(NativeDrafts editor=new NativeDrafts(input)){
            NativeClient.Picture photo=new NativeClient.Picture("data",null,"test");
            if(editor.switchImage("a","b",photo)!=null || editor.switchImage("b","a",null)!=photo)
                throw new AssertionError("Picture isolation");
            for(int i=0;i<4;i++)editor.switchImage("p"+i,"next",photo);
            if(editor.has("p0") || !editor.has("p3") || editor.switchImage("next","p0",null)!=null || editor.switchImage("next","p3",null)!=photo)
                throw new AssertionError("Bounded recent images");
            editor.sent("p2");
            if(editor.switchImage("next","p2",null)!=null)throw new AssertionError("Sent images released");
            input.setText("A");input.append("B");
            input.getActionMap().get("Undo draft").actionPerformed(null);
            if(!"A".equals(input.getText()))throw new AssertionError();
            input.getActionMap().get("Redo draft").actionPerformed(null);
            input.select(0,2);
            editor.switchTo("a","b");input.getActionMap().get("Undo draft").actionPerformed(null);
            if(!input.getText().isEmpty() || !editor.has("a") || editor.has("b"))throw new AssertionError("Undo crossed a chat");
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
