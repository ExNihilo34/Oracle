package oracle;

import java.awt.Font;
import javax.swing.*;
import javax.swing.text.AbstractDocument;
import javax.swing.text.PlainDocument;
import static oracle.NativeTheme.*;

/** Verify the bundled faces and the AWT fallback across actual EventQueue turns. */
public final class NativeFontTest {
    private static JTextArea editor;
    private static void check(boolean ok,String why){if(!ok)throw new AssertionError(why);}
    public static void main(String[] args)throws Exception {
        SwingUtilities.invokeAndWait(()->{
            dialogs();
            check(matrix(14,false).getPSName().equals("ChakraPetch-Regular"),"Regular face");
            check(matrix(14,true).getPSName().equals("ChakraPetch-SemiBold"),"Semibold face");
            check(terminal(14,false).getPSName().equals("ShareTechMono-Regular"),"Terminal face");
            check(UIManager.getFont("MenuItem.font").equals(matrix(14,false)),"Menu font");
            JLabel label=label("Chat",14,FG,false);
            label.setText("Файл");
            check(label.getFont().getFamily().equals(Font.DIALOG),"Non-Latin title");
            label.setText("Files");
            check(label.getFont().equals(matrix(14,false)),"Restored title");
            editor=text("Message",1);
            AbstractDocument doc=(AbstractDocument)editor.getDocument();
            int before=doc.getDocumentListeners().length;
            for(int size=14;size<=18;size++)inputFont(editor,matrix(size,false));
            check(doc.getDocumentListeners().length==before,"No extra listeners on zoom");
            editor.setText("A line of text\nA second line");
            editor.append(" Привет");
        });
        SwingUtilities.invokeAndWait(()->{
            check(editor.getFont().getFamily().equals(Font.DIALOG),"Use a logical font for other scripts");
            check(editor.getFont().getSize()==18,"Keep zoom");
            editor.setText("Back to Latin");
        });
        SwingUtilities.invokeAndWait(()->{
            check(editor.getFont().equals(matrix(18,false)),"Restore regular face on replacement");
            editor.setDocument(new PlainDocument());
            editor.setFont(terminal(16,false));
            editor.setText("one\ntwo\nthree → четыре");
        });
        SwingUtilities.invokeAndWait(()->{
            check(editor.getFont().getFamily().equals(Font.MONOSPACED),"Retain monospace on fallback");
            editor.setText("return 1");
        });
        SwingUtilities.invokeAndWait(()->check(editor.getFont().equals(terminal(16,false)),"Restore code font"));
        System.out.println("Bundled desktop fonts, dynamic labels, zoom and editable text fallback passed.");
    }
}
