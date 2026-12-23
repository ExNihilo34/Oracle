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
        NativeTranscript outline=new NativeTranscript(null);
        outline.display(obj("id","test","messages",new JsonObject[]{message(5,"user","# Question"),
            message(6,"assistant","# First **idea**\n> # Quote\n~~~\n# code\n~~~\n## Second")}));
        draw(outline,430,300);
        check(outline.headings().size()==2 && outline.moveSection(-1).contains("Second"),"skip code, user and quote");
        NativeTranscript.Heading old=outline.headings().get(0);
        check(outline.moveSection(1).contains("First idea"),"wrap through headings");
        outline.reset();check(outline.showSection(old).contains("changed") && outline.headings().isEmpty(),"stale outline");
        check(outline.stepQuestion(1).contains("No questions"),"empty conversation");
        outline.display(obj("id","qa","messages",new JsonObject[]{message(1,"user","First"),message(2,"assistant","Answer"),
                message(3,"user","Second"),message(4,"assistant","Another answer")}));
        draw(outline,430,300);
        JsonArray questions=outline.questions();
        check(questions.size()==2 && "Second".equals(str(questions.get(1).getAsJsonObject(),"title","")),"question index");
        check(outline.mark(str(questions.get(1).getAsJsonObject(),"id","")),"jump to second question");
        outline.clearMark();
        check(outline.stepQuestion(-1).contains("Question 2 of 2"),"previous question");
        check(outline.stepQuestion(1).contains("Question 1 of 2"),"question wrap");
        check(outline.stepQuestion(1).contains("Question 2 of 2"),"skip reply");
        outline.reset();
        NativeTranscript narrow=new NativeTranscript(id->{});
        narrow.branches((id,at,count)->{});narrow.steps((id,at,count)->{});
        narrow.quotations(s->{});narrow.ratings((id,value)->{});
        narrow.display(obj("id","test","messages",new JsonObject[]{obj("id","12121212","role","assistant","content","Test","version",2,"versionCount",3)}));
        for(int width:new int[]{310,460,980,3440}){
            draw(narrow,width,370);
            JButton again=button(narrow,"Retry the latest reply");
            check(again!=null && again.getY()+again.getHeight()<=again.getParent().getHeight(),"Retry fully visible at "+width);
            check(width==460 || (again.getY()>0)==(width==310),"tools wrap only when needed at "+width);
        }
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
        check(reply.equals(t.quoteTarget()),"Copy or quote full Markdown");
        text.select(0,5);
        check(text.getSelectedText().equals(t.quoteTarget()),"Prefer a selected passage");
        text.select(0,0);
        if(GraphicsEnvironment.isHeadless())check(!NativeTranscript.clipboard("Sample"),"Unavailable clipboard");
        check(text!=null && !text.isEditable() && !text.getText().contains("**"),"formatted reply");
        check(t.headings().size()==1 && t.headings().get(0).level==2,"heading levels");
        check(t.moveSection(1).contains("A small example") && text.getHighlighter().getHighlights().length==1,"heading jump");
        check(t.mark("m2","DOUBLE") && text.getHighlighter().getHighlights().length==1,"literal phrase highlight");
        check(t.mark("m2","return n") && text.getHighlighter().getHighlights().length==0 &&
                body(t,"return n * 2;").getHighlighter().getHighlights().length==1,"code match and previous removed");
        t.clearMark();
        check(body(t,"return n * 2;").getHighlighter().getHighlights().length==0,"clear match");
        int at = text.getText().indexOf("double");
        check(StyleConstants.isBold(text.getStyledDocument().getCharacterElement(at).getAttributes()),"bold");
        check(body(t,"return n * 2;")!=null && button(t,"Copy code")!=null,"code");
        StyledDocument sourceDoc=body(t,"return n").getStyledDocument();
        check(StyleConstants.isBold(sourceDoc.getCharacterElement(0).getAttributes()),"Java keyword");
        check(sourceDoc.getFont(sourceDoc.getCharacterElement(0).getAttributes()).getFamily()
                .equals(NativeTheme.terminal(15,true).getFamily()),"terminal face on code");
        check(!StyleConstants.getForeground(sourceDoc.getCharacterElement(0).getAttributes())
               .equals(StyleConstants.getForeground(sourceDoc.getCharacterElement(body(t,"return n").getText().indexOf("2;")).getAttributes())),"keyword and number");
        button(t,"Retry the latest reply").doClick(0);
        check(retried.get(0).equals("m2"),"retry keeps the message ID");
        text.select(0,3);
        t.display(chat.deepCopy());
        check(text==body(t,"small example") && text.getSelectionEnd()==3,"preserve selection");
        StyledDocument prose=text.getStyledDocument();AttributeSet attrs=prose.getCharacterElement(at).getAttributes();
        String first=prose.getFont(attrs).getFamily();
        check(prose.getFont(attrs).equals(NativeTheme.matrix(18,true)) && StyleConstants.isBold(attrs),"Matrix by default");
        t.typeface("sans");
        check(!prose.getFont(attrs).getFamily().equals(first) && prose.getFont(attrs).isBold(),"sans with emphasis");
        t.typeface("mono");
        check(text.getSelectionEnd()==3 && prose.getFont(attrs).isBold(),"monospace retains selection");
        t.typeface("serif");draw(t,920,580);
        check(prose.getFont(attrs).getFamily().equals(NativeTheme.serif(18,true).getFamily()),"legacy serif");
        t.typeface("matrix");draw(t,920,580);
        check(prose.getFont(attrs).getFamily().equals(first) && text.getSelectionEnd()==3,"restore Matrix");
        int initialHeight=text.getHeight();
        check(t.zoom(2)==2,"increase");
        draw(t,920,580);
        check(text.getHeight()>initialHeight && text.getSelectionEnd()==3,"larger rendered text keeps selection");
        check(t.zoom(100)==12 && t.zoom(-100)==-4 && t.zoom(0)==0,"clamped reset");
        draw(t,920,580);
        check(text.getHeight()==initialHeight,"reset original metrics");
        draw(t,1900,500);
        check(text.getWidth()==742,"bounded column");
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
        JsonArray examples=new JsonArray();
        String source="~~~java\n"+String.join("\n",java.util.Collections.nCopies(18,"int value = 4;"))+"\n// last line\n~~~\nNext.";
        examples.add(message(201,"assistant",source));
        examples.add(message(202,"assistant","````markdown\n```java\nexample\n```\n````"));
        t.display(obj("id","new","messages",examples));
        draw(t,770,650);
        check(body(t,"last line")==null && body(t,"Next.")!=null,"compact tilde block");
        check(body(t,"```java")!=null && body(t,"```java").getText().replace("\r\n","\n").contains("```java\nexample\n```"),"nested fenced code");
        button(t,"Expand code block").doClick(0);draw(t,770,650);
        check(body(t,"last line")!=null,"expanded source");
        button(t,"Collapse code block").doClick(0);draw(t,770,650);
        check(body(t,"last line")==null,"collapsed source");
        check(t.mark("m201","last line") && body(t,"last line")!=null &&
            body(t,"last line").getHighlighter().getHighlights().length==1,"search folded code");
        t.clearMark();check(body(t,"last line")==null,"restore original fold");
        button(t,"Expand code block").doClick(0);t.mark("m201","last line");t.clearMark();
        check(body(t,"last line")!=null,"retain explicit expansion");
        JsonArray quotation=new JsonArray();
        quotation.add(message(1,"user","> A note with **literal** text\n> Second line\n\nFollow-up"));
        quotation.add(message(2,"assistant","> A note with **emphasis**\n\nMy comment"));
        t.display(obj("id","quotes","messages",quotation));
        draw(t,390,520);
        JTextPane quoted=body(t,"**literal**"),analysis=body(t,"My comment");
        check(quoted!=null && !quoted.getText().startsWith("> ") && analysis!=null,"quoted draft display");
        for(JTextPane part:new JTextPane[]{quoted,analysis}){
            StyledDocument doc=part.getStyledDocument();
            check(Boolean.TRUE.equals(doc.getParagraphElement(0).getAttributes().getAttribute("oracle.quoted")),
                    "quotation marker");
            check(!Boolean.TRUE.equals(doc.getParagraphElement(doc.getLength()-1).getAttributes().getAttribute("oracle.quoted")),
                    "quotation ends before commentary");
        }
        check(!analysis.getText().contains("**"),"quoted assistant formatting");
        JsonArray inline=new JsonArray();
        inline.add(message(1,"assistant","Use *italics*, _another term_ and ~~previous~~. user_id_tag name__id__tag \\*raw\\* and `*code*`"));
        t.display(obj("id","inline","messages",inline));
        JTextPane styled=body(t,"Use italics");
        check(styled!=null && styled.getText().contains("user_id_tag name__id__tag *raw* and *code*"),"literal spans");
        StyledDocument format=styled.getStyledDocument();
        for(String word:new String[]{"italics","another term"}){
            AttributeSet a=format.getCharacterElement(styled.getText().indexOf(word)).getAttributes();
            check(StyleConstants.isItalic(a),"emphasis");t.typeface("sans");
            check(format.getFont(a).isItalic(),"emphasis across fonts");
        }
        check(StyleConstants.isStrikeThrough(format.getCharacterElement(styled.getText().indexOf("previous")).getAttributes()),
            "strikethrough");
        JsonArray lists=new JsonArray();
        lists.add(message(1,"assistant","## Garden\n1. Inspect plants\n  - Water herbs\n    - [x] Mint\n    - [ ] Parsley\n2) Make a note\n2026.12 is a date."));
        t.display(obj("id","lists","messages",lists));draw(t,430,490);
        JTextPane garden=body(t,"Water herbs");
        check(garden!=null && garden.getText().contains("2)  Make a note") && garden.getText().contains("2026.12"),"ordered lists and date");
        StyledDocument doc=garden.getStyledDocument();
        AttributeSet mint=doc.getParagraphElement(garden.getText().indexOf("Mint")).getAttributes();
        AttributeSet leaves=doc.getParagraphElement(garden.getText().indexOf("Parsley")).getAttributes();
        check(Boolean.TRUE.equals(mint.getAttribute("oracle.list.checked")) && Boolean.FALSE.equals(leaves.getAttribute("oracle.list.checked"))
                && StyleConstants.getLeftIndent(mint)>50 && StyleConstants.getFirstLineIndent(mint)<0,"nested task markers and hanging indent");
        String sampleCode="def read(x):\n    return \"# Pass\" # comment";
        JsonArray colors=new JsonArray();colors.add(message(2,"assistant","~~~python\n"+sampleCode+"\n~~~"));
        t.display(obj("id","colors","messages",colors));
        JTextPane python=body(t,"def read");
        check(python.getText().replace("\r\n","\n").equals(sampleCode),"code unchanged");
        StyledDocument colored=python.getStyledDocument();
        Color literal=StyleConstants.getForeground(colored.getCharacterElement(sampleCode.indexOf('#')).getAttributes());
        Color comment=StyleConstants.getForeground(colored.getCharacterElement(sampleCode.lastIndexOf('#')).getAttributes());
        check(!literal.equals(comment),"comments outside string");
        String mixed="Words Ω ☑ 日本語 e\u0301 \ud83c\udf31 tail";
        t.display(obj("id","mixed","messages",new JsonObject[]{message(1,"user",mixed),message(2,"assistant","Read "+mixed+" then `code`")}));
        draw(t,470,540);
        JTextPane multi=body(t,"Read Words");
        check(multi!=null && multi.getText().equals("Read "+mixed+" then code"),"multilingual content retained");
        StyledDocument runs=multi.getStyledDocument();
        for(String key:new String[]{"matrix","sans","mono","serif","matrix"}){
            t.typeface(key);
            check(runs.getFont(runs.getCharacterElement(0).getAttributes()).getFamily().equals(
                    NativeReading.forFace(key,18,false).getFamily()),"surrounding face "+key);
            check(runs.getFont(runs.getCharacterElement(runs.getLength()-1).getAttributes()).getFamily().equals(
                    NativeTheme.terminal(15,false).getFamily()),"inline code stays fixed");
            for(String group:new String[]{"Ω","☑","日本語","e\u0301","\ud83c\udf31"}){
                int from=multi.getText().indexOf(group);
                Element run=runs.getCharacterElement(from);
                check(run.getEndOffset()>=from+group.length(),"whole grapheme");
                Font expected=NativeTheme.forText(NativeReading.forFace(key,18,false),group);
                check(runs.getFont(run.getAttributes()).getFamily().equals(expected.getFamily()),"glyph fallback "+key);
            }
        }
        String letters=String.join("",java.util.Collections.nCopies(7999,"x"));
        String full=letters+"\ud83c\udf31"+String.join("\n",java.util.Collections.nCopies(1000,"This is a deliberately long message used to verify paging."))+"\nfinal phrase";
        JsonArray fullRows=new JsonArray();fullRows.add(message(9,"assistant",full));
        t.display(obj("id","long","messages",fullRows));
        check(button(t,"Read full message")!=null && body(t,"final phrase")==null,"long reply control");
        boolean[] closed={false};
        NativeMessageReader reader=new NativeMessageReader(full,NativeTheme.matrix(20,false),()->closed[0]=true);
        StringBuilder recovered=new StringBuilder();
        while(true){
            String page=reader.body.getText();
            check(!Character.isHighSurrogate(page.charAt(page.length()-1)) && page.length()<=8000,"safe page");
            recovered.append(page);
            if(!reader.next.isEnabled())break;
            reader.next.doClick(0);
        }
        check(recovered.toString().equals(full) && reader.previous.isEnabled(),"all pages");
        reader.getActionMap().get("First page").actionPerformed(null);
        check(!reader.previous.isEnabled() && reader.jump.getText().equals("1"),"reader first page");
        reader.jump.setText("3");reader.jump.postActionEvent();String third=reader.body.getText();
        reader.jump.setText("-10");reader.jump.postActionEvent();
        check(reader.jump.getText().equals("3") && reader.body.getText().equals(third),"reader invalid page");
        draw(reader,420,300);
        check(reader.jump.getWidth()>=30 && reader.next.getWidth()>=50,"compact reader navigation");
        reader.getActionMap().get("Last page").actionPerformed(null);
        check(reader.body.getText().contains("final phrase") && !reader.next.isEnabled(),"reader last page");
        reader.reveal("X\ud83c\udf31T");
        check(reader.body.getText().startsWith("x\ud83c\udf31T") && reader.body.getHighlighter().getHighlights().length==1,"reveal across page break");
        reader.reveal("final phrase");
        check(!reader.next.isEnabled() && reader.find.isVisible(),"jump from chat search to hidden phrase");
        check(reader.body.getHighlighter().getHighlights().length==1,"match in final page");
        NativeMessageReader across=new NativeMessageReader("FIRST "+letters+"more pages "+letters+"first",
            NativeTheme.serif(18,false),()->{});
        across.find.open();across.find.input.setText("first");
        check(!across.previous.isEnabled() && across.next.isEnabled(),"whole message first hit");
        across.getActionMap().get("Next match").actionPerformed(null);
        check(!across.next.isEnabled() && across.previous.isEnabled() &&
            across.body.getHighlighter().getHighlights().length==1,"whole message next page");
        across.getActionMap().get("Previous match").actionPerformed(null);
        check(!across.previous.isEnabled(),"reverse across message pages");
        across.find.dismiss();
        reader.getActionMap().get("Close").actionPerformed(null);
        check(!reader.find.isVisible() && !closed[0],"escape from find");
        reader.getActionMap().get("Close").actionPerformed(null);check(closed[0],"close reader");
        t.reset();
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
            int[] opened={0};
            tile[0].inspector((current,data)->{
                check(data.equals(png),"inspect same image");opened[0]++;
            });
            check(tile[0].isFocusable(),"inspect decoded image");
            tile[0].getActionMap().get("Inspect image").actionPerformed(null);
            check(opened[0]==1,"keyboard image preview");
            BufferedImage sample = draw(t,840,500);
            if (args.length>1) try { ImageIO.write(sample,"png",new File(args[1])); }
            catch (Exception e) { throw new AssertionError(e); }
            JsonObject replacement=chat.deepCopy();
            replacement.getAsJsonArray("messages").get(0).getAsJsonObject().getAsJsonArray("images")
                    .set(0,new JsonPrimitive("data:image/png;base64,AQID"));
            t.display(replacement);
            check(!items(t).contains(tile[0]) && !tile[0].isFocusable(),"changed attachment, same count and message ID");
            t.reset();
            tile[0].getActionMap().get("Inspect image").actionPerformed(null);
            check(!items(t).contains(tile[0]) && !tile[0].isFocusable() && opened[0]==1,"release thumbnails");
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
