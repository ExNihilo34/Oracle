package oracle;

import java.awt.*;
import java.nio.file.*;
import java.util.Comparator;
import java.util.concurrent.FutureTask;
import java.util.function.BooleanSupplier;
import javax.swing.*;
import com.google.gson.*;
import static oracle.Util.*;

/** Action-level desktop browsing with disposable local records, including a short first page. */
public final class NativeHistoryTest {
    private static NativeHistory view;
    private static String failure;
    private static void until(BooleanSupplier condition)throws Exception{
        long end=System.nanoTime()+15000000000L;
        while(System.nanoTime()<end){
            FutureTask<Boolean> probe=new FutureTask<>(()->{
                if(failure!=null)throw new AssertionError(failure);
                return condition.getAsBoolean();
            });
            EventQueue.invokeAndWait(probe);if(probe.get())return;
            Thread.sleep(20);
        }
        throw new AssertionError("Waiting for history "+view.range.getText());
    }
    private static void arrange(Container panel){
        panel.doLayout();for(Component child:panel.getComponents())if(child instanceof Container && child.isVisible())arrange((Container)child);
    }
    private static void measure(String[] args){
        for(int width:new int[]{430,742,1740}){
            view.setSize(width,560);for(int i=0;i<4;i++)arrange(view);
            for(JComponent b:new JComponent[]{view.older,view.range,view.newer,view.latest})
                if(b.getWidth()<=0 || !new Rectangle(b.getParent().getSize()).contains(b.getBounds()))
                    throw new AssertionError("Clipped history control at "+width);
            if(view.finder.isVisible()){
                Component strip=view.finder.getComponent(0);
                if(strip.getWidth()>748 || Math.abs(strip.getX()*2+strip.getWidth()-width)>1 ||
                   view.finder.input.getWidth()<128 || view.finder.count.getWidth()<=0)
                    throw new AssertionError("Search field sizing "+width);
            }
            if(args.length==0)continue;
            java.awt.image.BufferedImage image=new java.awt.image.BufferedImage(width,560,java.awt.image.BufferedImage.TYPE_INT_RGB);
            Graphics2D g=image.createGraphics();
            try{g.setColor(NativeTheme.BG);g.fillRect(0,0,width,560);view.printAll(g);
                javax.imageio.ImageIO.write(image,"png",Paths.get(args[0],(view.finder.isVisible()?"chat-find-":"history-")+width+".png").toFile());
            }catch(Exception err){throw new AssertionError(err);}finally{g.dispose();}
        }
    }
    private static JTextPane selected(Container parent){
        for(Component c:parent.getComponents()){
            if(c instanceof JTextPane && ((JTextPane)c).getText().startsWith("Entry "))return (JTextPane)c;
            if(c instanceof Container){JTextPane found=selected((Container)c);if(found!=null)return found;}
        }
        return null;
    }
    private static void shortcut(String stroke){
        Object name=view.getInputMap(JComponent.WHEN_IN_FOCUSED_WINDOW).get(KeyStroke.getKeyStroke(stroke));
        view.getActionMap().get(name).actionPerformed(null);
    }
    public static void main(String[] args)throws Exception{
        Path dir=Files.createTempDirectory("oracle-history-");
        try{
            String chat=id(),updated=now();
            JsonArray entries=new JsonArray();
            for(int i=1;i<=305;i++)entries.add(obj("id",id(),"role",i%2==1?"user":"assistant","content","Entry "+i+"."));
            save(Files.createDirectories(dir.resolve("chats")).resolve(chat+".json"),
                    obj("id",chat,"title","Reading notes","updatedAt",updated,"messages",entries));
            try(Oracle app=new Oracle(dir,0)){
                app.start();
                try(NativeClient client=new NativeClient(app.url())){
                    JsonObject hits=client.post("api/chats/"+chat+"/find",obj("q","EnTrY 3.","expected",updated));
                    if(hits.getAsJsonArray("matches").size()!=1 || !hits.getAsJsonArray("matches").get(0).getAsString()
                            .equals(str(entries.get(2).getAsJsonObject(),"id","")))throw new AssertionError("Literal match");
                    try{
                        client.post("api/chats/"+chat+"/find",obj("q","Entry","expected","outdated"));
                        throw new AssertionError("Stale revision");
                    }catch(Problem expected){if(expected.code!=409)throw expected;}
                    JsonObject first=client.post("api/chats/"+chat+"/watch",obj("recent",true)).getAsJsonObject("record");
                    EventQueue.invokeAndWait(()->{
                        view=new NativeHistory(client,new NativeTranscript(s->{throw new AssertionError();}),err->failure=err);
                        view.shortcuts(view,error->failure=error);view.display(first);
                        if(!view.range.getText().equals("156–305 of 305") || view.newer.isEnabled())throw new AssertionError();
                        view.older.doClick(0);
                    });
                    until(()->view.range.getText().equals("6–155 of 305"));
                    EventQueue.invokeAndWait(()->view.older.doClick(0));
                    until(()->view.range.getText().equals("1–5 of 305") && view.latest.isVisible() && !view.older.isEnabled());
                    EventQueue.invokeAndWait(()->{measure(args);shortcut("alt PAGE_DOWN");});
                    until(()->view.range.getText().equals("6–155 of 305"));
                    EventQueue.invokeAndWait(()->shortcut("alt PAGE_UP"));
                    until(()->view.range.getText().equals("1–5 of 305"));
                    EventQueue.invokeAndWait(()->shortcut("alt END"));
                    until(()->view.range.getText().equals("156–305 of 305"));
                    String early=str(entries.get(0).getAsJsonObject(),"id","");
                    String finalEntry=str(entries.get(304).getAsJsonObject(),"id","");
                    String[] answer={""};
                    EventQueue.invokeAndWait(()->view.locate(early,"ENtry 1.",message->answer[0]=message));
                    until(()->view.range.getText().equals("1–5 of 305") && answer[0].startsWith("Jumped"));
                    EventQueue.invokeAndWait(()->{
                        JTextPane turn=selected(view);
                        if(turn==null || turn.getHighlighter().getHighlights().length!=1)
                            throw new AssertionError("Global highlight across pages");
                        view.locate(early,"1.",message->answer[0]=message);
                        if(turn.getHighlighter().getHighlights()[0].getStartOffset()!=6)throw new AssertionError("Global phrase on this page");
                        view.locate(early,"1 ent",message->answer[0]=message);
                        if(turn.getHighlighter().getHighlights().length!=2)throw new AssertionError("Separate words and partial last term");
                        view.locate(finalEntry,message->answer[0]=message);
                    });
                    until(()->view.range.getText().equals("156–305 of 305") && answer[0].startsWith("Jumped"));
                    boolean[] focused={false};
                    EventQueue.invokeAndWait(()->{
                        view.finder.open(()->focused[0]=true);
                        view.finder.input.setText("Entry 99");view.finder.input.setText("Entry 3.");
                        view.finder.input.postActionEvent();
                    });
                    until(()->view.finder.count.getText().equals("1 / 1") && view.range.getText().equals("1–5 of 305"));
                    EventQueue.invokeAndWait(()->measure(args));
                    EventQueue.invokeAndWait(()->{
                        JTextArea draft=new JTextArea("Private draft");draft.selectAll();
                        view.finder.open(()->focused[0]=true,draft);
                        if(!view.finder.input.getText().equals("Entry 3."))throw new AssertionError("Draft excluded");
                        JTextPane turn=selected(view);
                        if(turn==null)throw new AssertionError("History body missing");
                        turn.select(0,5);
                        view.finder.open(()->focused[0]=true,turn);
                        if(!view.finder.input.getText().equals("Entry"))throw new AssertionError("Selection");
                        view.finder.input.postActionEvent();
                    });
                    until(()->view.finder.count.getText().equals("1 / 305") && view.range.getText().equals("156–305 of 305"));
                    EventQueue.invokeAndWait(()->view.findNext(-1,()->{throw new AssertionError();}));
                    until(()->view.finder.count.getText().equals("305 / 305") && view.range.getText().equals("1–5 of 305"));
                    EventQueue.invokeAndWait(()->view.findNext(1,()->{throw new AssertionError();}));
                    until(()->view.finder.count.getText().equals("1 / 305") && view.range.getText().equals("156–305 of 305"));
                    EventQueue.invokeAndWait(()->{view.finder.input.setText("missing text");view.finder.input.postActionEvent();});
                    until(()->view.finder.count.getText().equals("No matches"));
                    EventQueue.invokeAndWait(()->{
                        view.finder.getActionMap().get("Close chat search").actionPerformed(null);
                        if(!focused[0] || !view.finder.input.getText().isEmpty())throw new AssertionError("Close find");
                        view.latest.doClick(0);
                    });
                    until(()->view.range.getText().equals("156–305 of 305"));
                    EventQueue.invokeAndWait(()->{view.older.doClick(0);view.reset();});
                    EventQueue.invokeAndWait(()->{if(view.older.getParent().isVisible())throw new AssertionError();});
                }
            }
            System.out.println("Long chat history, earlier pages, latest and stale navigation passed.");
        }finally{
            try(java.util.stream.Stream<Path> paths=Files.walk(dir)){
                for(Path p:paths.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(p);
            }
        }
    }
}
