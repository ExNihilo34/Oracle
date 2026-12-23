package oracle;

import java.awt.*;
import java.awt.image.BufferedImage;
import java.util.ArrayList;
import javax.swing.*;

/** No engine is started. Test only in-memory text handling and a synthetic Swing panel. */
public final class VoiceTest {
    private static void check(boolean yes,String name) {if(!yes)throw new AssertionError(name);}
    private static void layout(Container pane) {
        pane.doLayout();
        for(Component c:pane.getComponents()) if(c instanceof Container) layout((Container)c);
    }
    private static Component find(Container c,String name) {
        for(Component child:c.getComponents()) {
            if(child instanceof JButton && name.equals(((JButton)child).getText())) return child;
            if(child instanceof JTextArea && name.equals(child.getAccessibleContext().getAccessibleName())) return child;
            if(child instanceof Container) {
                Component found=find((Container)child,name);
                if(found!=null)return found;
            }
        }
        return null;
    }
    private static void views() {
        ArrayList<String> inserted=new ArrayList<>();
        VoiceWindow tool=new VoiceWindow("**Hello**, local world.",inserted::add);
        tool.root.setSize(700,585);
        layout(tool.root);
        BufferedImage image=new BufferedImage(700,585,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=image.createGraphics();
        try {tool.root.printAll(g);} finally {g.dispose();}
        check(!find(tool.root,"Stop").isEnabled(),"idle on open");
        check(find(tool.root,"Read aloud")!=null && find(tool.root,"Start dictation")!=null,"manual controls");
        JTextArea field=(JTextArea)find(tool.root,"Your words will appear here for review");
        field.setText("Review the plan.");
        check(inserted.isEmpty(),"review before passing to draft");
        ((JButton)find(tool.root,"Add to draft")).doClick(0);
        check(inserted.size()==1 && inserted.get(0).equals("Review the plan."),"explicit insertion");
    }
    public static void main(String[] args) throws Exception {
        String words="Café in Reykjavík · 東京. Look at the blue lake.";
        check(VoiceSession.decode(VoiceSession.encode(words)).equals(words),"UTF-8 speech transport");
        check(VoiceSession.decode("!invalid!").isEmpty(),"invalid response");
        check(VoiceSession.speakable("# Heading\n- Read **this** [page](https://example.invalid)\n"+
                "```java\nvoid internal() {}\n```\nSkip `code` here.").equals("Heading Read this page Skip here."),"clean speech");
        check(VoiceSession.speakable(new String(new char[33000])).isEmpty(),"text cap");
        check(!VoiceSession.safe("The passcode is"),"sensitive text marker");
        check(!VoiceSession.SAY.contains(words) && !VoiceSession.LISTEN.contains(words),"fixed scripts");
        EventQueue.invokeAndWait(VoiceTest::views);
        System.out.println("Voice text, local bridge protocol and review panel passed. No microphone or audio devices used.");
    }
}
