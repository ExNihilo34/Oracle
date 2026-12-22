package oracle;

import com.google.gson.*;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.imageio.ImageIO;
import javax.swing.*;
import javax.swing.text.*;
import static oracle.Util.*;

/** Synthetic conversation only. Headless, no clipboard, model or external services. */
public final class NativeTranscriptTest {
    static void check(boolean good,String label) { if (!good) throw new AssertionError(label); }
    static void layout(Container c) {
        c.doLayout();
        for (Component child:c.getComponents()) if (child instanceof Container) layout((Container)child);
    }
    static void collect(Container c,List<Component> items) {
        for (Component child:c.getComponents()) {
            items.add(child);
            if (child instanceof Container) collect((Container)child,items);
        }
    }
    static BufferedImage draw(JPanel transcript,int width,int height) {
        transcript.setSize(width,height);
        layout(transcript); layout(transcript);
        BufferedImage buffer = new BufferedImage(width,height,BufferedImage.TYPE_INT_RGB);
        Graphics2D g = buffer.createGraphics();
        try { transcript.printAll(g); } finally { g.dispose(); }
        return buffer;
    }
    static List<Component> items(Container c) {
        List<Component> result = new ArrayList<>(); collect(c,result); return result;
    }
    static JButton button(Container c,String name) {
        for (Component child:items(c)) if (child instanceof JButton &&
                name.equals(((JButton)child).getAccessibleContext().getAccessibleName())) return (JButton)child;
        return null;
    }
    static JTextPane body(Container c,String part) {
        for (Component child:items(c)) if (child instanceof JTextPane &&
                ((JTextPane)child).getText().contains(part)) return (JTextPane)child;
        return null;
    }
    static JsonObject message(int id,String role,String text) {
        return obj("id","m"+id,"role",role,"content",text);
    }
    static void run(String[] args) {
        List<String> retried = new ArrayList<>();
        NativeTranscript t = new NativeTranscript(retried::add);
        JsonArray msgs = new JsonArray();
        JsonObject chat = obj("id","sample","messages",msgs);
        String reply = "## A small example\nUse **double** to get twice the original value.\n\n"
                + "- Start with a number called `n`.\n- Multiply it by two.\n\n"
                + "```java\nint twice(int n) {\n    return n * 2;\n}\n```\n\nCalling `twice(6)` returns **12**.";
        msgs.add(message(1,"user","Can you show me how to double a number in Java?"));
        JsonObject answer = message(2,"assistant",reply);
        answer.addProperty("modelName","Local model");
        answer.add("stats",obj("thinkingMs",4080));
        msgs.add(answer);
        t.display(chat);
        BufferedImage sample = draw(t,920,580);
        if (args.length>0) try { ImageIO.write(sample,"png",new File(args[0])); }
        catch (Exception e) { throw new AssertionError(e); }
        JTextPane text = body(t,"small example");
        check(text!=null && !text.isEditable() && !text.getText().contains("**"),"formatted reply");
        int at = text.getText().indexOf("double");
        check(StyleConstants.isBold(text.getStyledDocument().getCharacterElement(at).getAttributes()),"bold");
        check(body(t,"return n * 2;")!=null && button(t,"Copy code")!=null,"code");
        button(t,"Retry the latest reply").doClick(0);
        check(retried.get(0).equals("m2"),"retry keeps the message ID");
        text.select(0,3);
        t.display(chat.deepCopy());
        check(text==body(t,"small example") && text.getSelectionEnd()==3,"preserve selection");
        draw(t,1900,500);
        check(text.getWidth()==800,"bounded column");
        draw(t,340,500);
        check(text.getWidth()<=320,"compact layout");
        String raw = "<html><b>plain</b></html>";
        msgs.add(message(3,"user",raw));
        JsonObject pending = message(4,"assistant","");
        pending.addProperty("pending",true);
        pending.addProperty("reasoning","invisible");
        msgs.add(pending);
        t.display(chat);
        check(body(t,raw)!=null && body(t,"invisible")==null,"inert content and private state");
        check(button(t,"Retry the latest reply")==null,"pending");
        text=body(t,"small example");
        pending.addProperty("content","Partial answer");
        t.display(chat);
        check(body(t,"Partial answer")!=null && text==body(t,"small example"),"streaming");
        String longLine = new String(new char[250]).replace('\0','x');
        msgs.add(message(5,"user",longLine));
        t.display(chat);
        draw(t,390,460);
        check(body(t,longLine).getHeight()>50,"wrap long strings");
        for(int i=6;i<160;i++) msgs.add(message(i,i%2==1?"user":"assistant","Message number "+i));
        t.display(chat);
        draw(t,880,450);
        check(body(t,raw)==null && body(t,"Message number 159")!=null,"bounded history");
        JScrollPane pane = null;
        for(Component child : items(t)) if(child instanceof JScrollPane) pane=(JScrollPane)child;
        JScrollBar bar = pane.getVerticalScrollBar();
        bar.setValue(212);
        msgs.add(message(160,"assistant","Another message"));
        t.display(chat);
        draw(t,880,450);
        check(bar.getValue()==212 && button(t,"Jump to the latest message").isVisible(),"scroll position");
        t.reset();
        check(body(t,"Message")==null,"reset");
    }
    private static String photo(String format) throws Exception {
        BufferedImage image = new BufferedImage(960,540,BufferedImage.TYPE_INT_RGB);
        Graphics2D g = image.createGraphics();
        g.setPaint(new GradientPaint(0,0,new Color(0x609bcf),320,540,new Color(0x142d64)));
        g.fillRect(0,0,960,540);
        g.setColor(new Color(0xf9c878)); g.fillOval(620,80,175,175);
        g.setColor(new Color(0x132247));
        g.fillPolygon(new int[]{0,280,540,770,960,960,0},new int[]{410,140,362,229,412,540,540},7);
        g.dispose();
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        check(ImageIO.write(image,format,out),"fixture "+format);
        return "data:image/"+format+";base64,"+Base64.getEncoder().encodeToString(out.toByteArray());
    }

    private static void pictures(String[] args) throws Exception {
        String png = photo("png");
        for (String url : new String[]{png,photo("jpeg"),photo("gif")}) {
            BufferedImage small = NativeChatPhoto.decode(url,224,154);
            check(small!=null && small.getWidth()==224 && small.getHeight()==126,"bounded aspect ratio");
        }
        for (String invalid : new String[]{"https://example.invalid/image.png","file:///some/file",
                "data:image/png;base64,**","data:image/png;base64,AQID",png.replace("png","jpeg")})
            check(NativeChatPhoto.decode(invalid,224,154)==null,"reject unsupported or corrupt image");
        // A 1-bit, over-wide image is small on disk, but its dimensions still exceed the cap.
        ByteArrayOutputStream wide = new ByteArrayOutputStream();
        ImageIO.write(new BufferedImage(16001,1,BufferedImage.TYPE_BYTE_BINARY),"png",wide);
        String oversized = "data:image/png;base64,"+Base64.getEncoder().encodeToString(wide.toByteArray());
        check(NativeChatPhoto.decode(oversized,224,154)==null,"dimension limit");
        JsonObject user = message(1,"user","What colors are in this landscape?");
        JsonArray photos = new JsonArray(); photos.add(png); user.add("images",photos);
        JsonArray msgs = new JsonArray(); msgs.add(user);
        JsonObject assistant = message(2,"assistant","A golden sun above deep blue mountains.");
        msgs.add(assistant);
        JsonObject chat = obj("id","photos","messages",msgs);
        NativeTranscript[] transcript = new NativeTranscript[1];
        NativeChatPhoto[] tile = new NativeChatPhoto[1];
        EventQueue.invokeAndWait(() -> {
            NativeTranscript t = transcript[0] = new NativeTranscript(null);
            t.display(chat);
            draw(t,840,500);
            for (Component c : items(t)) if(c instanceof NativeChatPhoto) tile[0]=(NativeChatPhoto)c;
            check(tile[0] != null,"attachment tile");
            assistant.addProperty("content","A golden sun above deep blue mountains at dusk.");
            t.display(chat.deepCopy());
            check(items(t).contains(tile[0]),"streaming reuses attachment");
            check(button(t,"Copy reply")!=null,"copy available");
        });
        AtomicBoolean painted = new AtomicBoolean();
        long deadline = System.nanoTime()+5000000000L;
        while (!painted.get() && System.nanoTime()<deadline) {
            EventQueue.invokeAndWait(() -> {
                BufferedImage image = draw(tile[0],224,154);
                painted.set((image.getRGB(165,52) & 0xffffff)==0xf9c878);
            });
            if (!painted.get()) Thread.sleep(20);
        }
        check(painted.get(),"async thumbnail rendered");
        EventQueue.invokeAndWait(() -> {
            NativeTranscript t = transcript[0];
            BufferedImage sample = draw(t,840,500);
            if (args.length>1) try { ImageIO.write(sample,"png",new File(args[1])); }
            catch (Exception e) { throw new AssertionError(e); }
            t.reset();
            check(!items(t).contains(tile[0]),"release thumbnails");
            photos.add("data:image/unknown;base64,aaaa");
            t.display(chat);
            draw(t,340,420);
            int count = 0, unavailable = 0;
            for (Component item : items(t)) if (item instanceof NativeChatPhoto) {
                count++;
                if (item.getAccessibleContext().getAccessibleName().contains("unavailable")) unavailable++;
            }
            check(count==2 && unavailable==1,"compact gallery with unsupported image");
            t.reset();
        });
    }

    public static void main(String[] args) throws Exception {
        EventQueue.invokeAndWait(() -> run(args));
        pictures(args);
        System.out.println("Native transcript tests passed.");
    }
}
