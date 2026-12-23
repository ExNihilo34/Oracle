package oracle;
import javax.swing.*;
import javax.swing.text.Highlighter;
public final class NativePageFindTest {
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    public static void main(String[] args)throws Exception{
        SwingUtilities.invokeAndWait(()->{
            JTextArea area=new JTextArea("A.a then A.A and 🌊");
            NativePageFind finder=new NativePageFind(area);
            area.select(0,3);finder.open();
            Highlighter highlighter=area.getHighlighter();
            check(finder.input.getText().equals("A.a"));
            check(highlighter.getHighlights().length==1 && highlighter.getHighlights()[0].getStartOffset()==0);
            finder.input.postActionEvent();check(highlighter.getHighlights()[0].getStartOffset()==9);
            finder.input.postActionEvent();check(highlighter.getHighlights()[0].getStartOffset()==0);
            finder.input.getActionMap().get("Previous match").actionPerformed(null);
            check(highlighter.getHighlights()[0].getStartOffset()==9);
            finder.input.setText(".*");check(highlighter.getHighlights().length==0);
            finder.input.setText("🌊");
            check(highlighter.getHighlights()[0].getEndOffset()==area.getText().length());
            finder.dismiss();check(!finder.isVisible() && highlighter.getHighlights().length==0);
        });
        final NativeMessageReader[] reader=new NativeMessageReader[1];
        String longText=String.join("",java.util.Collections.nCopies(128,"abcdefghijklmnopqrstuvwxyz"+
            String.join("",java.util.Collections.nCopies(1024,"x"))))+"shoreline";
        SwingUtilities.invokeAndWait(()->{
            reader[0]=new NativeMessageReader(longText,NativeTheme.serif(18,false),()->{});
            NativePageFind field=reader[0].find;field.open();field.input.setText("abc");field.input.setText("SHORELINE");
            check(field.input.getAccessibleContext().getAccessibleDescription().contains("Searching"));
        });
        long deadline=System.nanoTime()+java.util.concurrent.TimeUnit.SECONDS.toNanos(10);
        while(true){
            java.util.concurrent.FutureTask<Boolean> done=new java.util.concurrent.FutureTask<>(()->{
                return reader[0].body.getText().contains("shoreline") &&
                    reader[0].body.getHighlighter().getHighlights().length==1;
            });
            SwingUtilities.invokeAndWait(done);if(done.get())break;
            check(System.nanoTime()<deadline);Thread.sleep(20);
        }
        SwingUtilities.invokeAndWait(()->{
            reader[0].find.input.setText("x");reader[0].find.dismiss();
            check(!reader[0].find.isVisible() && reader[0].body.getHighlighter().getHighlights().length==0);
        });
        System.out.println("Page search, exact punctuation, keyboard wrap, Unicode, and cleanup passed.");
    }
}
