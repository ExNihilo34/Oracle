package oracle;
import javax.swing.*;
public final class NativePromptsTest {
    public static void main(String[] args)throws Exception{
        SwingUtilities.invokeAndWait(()->{
            for(String[] option:NativePrompts.starters){
                JTextArea field=new JTextArea("Old text");
                field.selectAll();NativePrompts.insert(field,option[1]);
                if(!field.getText().equals("Old text\n"+option[1])||!field.getSelectedText().matches("\\[[^\\]]+\\]"))throw new AssertionError();
                field.setEditable(false);String original=field.getText();NativePrompts.insert(field,option[1]);
                if(!original.equals(field.getText()))throw new AssertionError();
            }
        });
        System.out.println("Prompt starters preserve existing drafts, select a placeholder and respect posting.");
    }
}
