package oracle;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.Comparator;
import java.util.concurrent.FutureTask;
import java.util.function.BooleanSupplier;
import javax.imageio.ImageIO;
import javax.swing.*;
import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import static oracle.Util.*;
import static oracle.NativeLibrary.Kind.*;

/** Real local endpoints and Swing controls, with disposable documents and no running model. */
public final class NativeLibraryTest {
    private static NativeLibrary shelf;
    private static NativeDesktop desktop;
    private static String sample="<html><b>Text only</b></html>\nA collection of simple field notes.";
    private static void check(boolean ok){if(!ok)throw new AssertionError();}
    private static <T extends JComponent> T find(Container p,Class<T> type,String name){
        for(Component c:p.getComponents()){
            if(type.isInstance(c) && name.equals(c.getAccessibleContext().getAccessibleName()))return type.cast(c);
            if(c instanceof Container){T r=find((Container)c,type,name);if(r!=null)return r;}
        }
        return null;
    }
    private static void until(BooleanSupplier condition)throws Exception{
        long end=System.nanoTime()+12000000000L;
        while(System.nanoTime()<end){
            FutureTask<Boolean> probe=new FutureTask<>(condition::getAsBoolean);
            EventQueue.invokeAndWait(probe);if(probe.get())return;
            Thread.sleep(25);
        }
        throw new AssertionError("Timed out waiting for library");
    }
    private static int results(){return find(shelf,JList.class,"Library results").getModel().getSize();}
    private static String text(){return find(shelf,JTextArea.class,"Library text").getText();}
    private static void layout(Container c){
        c.doLayout();for(Component b:c.getComponents())if(b instanceof Container && b.isVisible())layout((Container)b);
    }
    private static void display(String[] args,String name){
        JPanel root=desktop.root;
        for(int[] size:new int[][]{{790,568},{1274,816},{3440,1400}}){
            root.setSize(size[0],size[1]);layout(root);layout(root);
            check(shelf.getWidth()>=402);
            NativeRain main=findConversation(root);
            check(main.isVisible()==(size[0]>790));
            if(args.length==0)continue;
            BufferedImage screen=new BufferedImage(size[0],size[1],BufferedImage.TYPE_INT_RGB);
            Graphics2D g=screen.createGraphics();root.printAll(g);g.dispose();
            try{ImageIO.write(screen,"png",Paths.get(args[0],name+"-"+size[0]+".png").toFile());}
            catch(Exception e){throw new AssertionError(e);}
        }
    }
    private static NativeRain findConversation(Container p){
        if(p instanceof NativeRain)return (NativeRain)p;
        for(Component c:p.getComponents())if(c instanceof Container){
            NativeRain result=findConversation((Container)c);if(result!=null)return result;
        }
        return null;
    }
    private static void run(Path dir,String[] args)throws Exception{
        String project=id(),file=id(),cid=id();
        Path docs=Files.createDirectories(dir.resolve("library/documents"));
        String first=String.join("",java.util.Collections.nCopies(1000,"A note about tides. "))+"🌊";
        Files.write(docs.resolve(file+".txt"),(first+sample).getBytes(StandardCharsets.UTF_8));
        save(dir.resolve("library/project-"+project+".json"),obj("id",project,"name","Coastal fieldwork","updatedAt",now(),
            "files",new JsonObject[]{obj("id",file,"name","Tide pool notes.txt","addedAt",now())}));
        Artifacts artifacts=new Artifacts(dir);
        JsonObject chat=obj("id",cid,"title","Planning a field trip");
        JsonObject firstReply=obj("id",id(),"role","assistant","content","Artifact: Packing list\n~~~text\nNotebook\n~~~");
        artifacts.record(chat,firstReply);
        artifacts.record(chat,obj("id",id(),"content","Artifact: Packing list\n~~~text\nNotebook\nWater bottle\nA light jacket\n~~~"));
        Library library=new Library(dir,JsonObject::new);
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),8);
        server.createContext("/",exchange->{
            Request r=new Request(exchange);
            try{
                r.validate();
                if(r.path.equals("/api/chats"))r.json(new JsonObject[]{chat,obj("id",id(),"title","Planning another trip"),obj("id",id(),"title","Bouldering")});
                else if(!library.handle(r) && !artifacts.handle(r))throw Library.unknown();
            }catch(Problem p){r.error(p.code,p.getMessage());}
            catch(Exception e){r.error(500,"Local test request failed.");}
            finally{exchange.close();}
        });
        server.start();
        try{
            EventQueue.invokeAndWait(()->{
                desktop=new NativeDesktop("http://127.0.0.1:"+server.getAddress().getPort()+"/");
                desktop.root.getActionMap().get("Your library").actionPerformed(null);
                shelf=find(desktop.root,NativeLibrary.class,"Your library");
                shelf.load(ARTIFACTS);shelf.load(DOCUMENTS);
            });
            until(()->results()==1);
            EventQueue.invokeAndWait(()->{
                JTextField filter=find(shelf,JTextField.class,"Filter library");
                filter.setText("missing");check(results()==0);
                filter.getActionMap().get("Next results page").actionPerformed(null);
                check(find(shelf,JList.class,"Library results").getSelectedIndex()==-1);
                filter.setText("Tíde COASTAL");check(results()==1);
                filter.getActionMap().get("Previous results page").actionPerformed(null);
                check(find(shelf,JList.class,"Library results").getSelectedIndex()==0);
                check(find(shelf,JButton.class,"Add file").getToolTipText().contains("Ctrl+I"));check(results()==1);
                JComboBox order=find(shelf,JComboBox.class,"Sort library");
                order.setSelectedIndex(2);
                display(args,"documents");check(order.getWidth()>95 && filter.getWidth()>95);
                shelf.activate();
            });
            until(()->text().length()==20000);
            EventQueue.invokeAndWait(()->shelf.edge(true));
            until(()->text().equals("🌊"+sample));
            EventQueue.invokeAndWait(()->shelf.edge(false));
            until(()->text().length()==20000);
            EventQueue.invokeAndWait(()->{JTextArea passage=find(shelf,JTextArea.class,"Library text");
                check(!passage.isEditable());passage.select(0,8001);
                passage.getActionMap().get("Ask about").actionPerformed(null);
                check(find(shelf,JLabel.class,"Select up to 8,000 characters.")!=null);
                shelf.load(ARTIFACTS);});
            until(()->results()==1);
            EventQueue.invokeAndWait(shelf::activate);
            until(()->text().contains("Water bottle"));
            EventQueue.invokeAndWait(()->{
                display(args,"artifact");
                check(find(shelf,JButton.class,"Full text").isEnabled());
                JComboBox<?> versions=find(shelf,JComboBox.class,"Artifact version");
                check(versions.getItemCount()==2);
                shelf.historyStep(-1);check(versions.getSelectedIndex()==0);shelf.historyStep(1);
            });
            until(()->text().equals("Notebook"));
            EventQueue.invokeAndWait(()->shelf.historyStep(-1));
            until(()->text().contains("Water bottle"));
            EventQueue.invokeAndWait(()->{
                find(shelf,JComboBox.class,"Artifact version").setSelectedItem("Version 1");
            });
            until(()->text().equals("Notebook"));
            EventQueue.invokeAndWait(()->{
                shelf.close();check(!shelf.isVisible());
                NativeRain conversation=findConversation(desktop.root);
                conversation.home(false);
                NativeTranscript thread=find(conversation,NativeTranscript.class,"Conversation");
                thread.display(obj("id",cid,"messages",new JsonObject[]{firstReply}));
                JButton card=find(thread,JButton.class,"Open Packing list · Version 1");
                check(card!=null);card.doClick(0);
            });
            until(()->{
                JTextArea preview=find(shelf,JTextArea.class,"Library text");
                return preview!=null && preview.getText().equals("Notebook");
            });
            EventQueue.invokeAndWait(()->{
                display(args,"linked");
                check("Version 1".equals(find(shelf,JComboBox.class,"Artifact version").getSelectedItem()));
                shelf.close();
            });
            NativeClient client=desktop.client;
            NativeLibrary.Entry document=NativeLibrary.entries(DOCUMENTS,client.get(DOCUMENTS.path)).get(0);
            NativeLibrary.Entry artifact=NativeLibrary.entries(ARTIFACTS,client.get(ARTIFACTS.path)).get(0);
            check(NativeLibraryExport.collect(client,artifact,1).equals("Notebook"));
            check(NativeLibraryExport.collect(client,artifact,2).contains("light jacket"));
            String all=NativeLibraryExport.collect(client,document,0);
            check(all.equals(first+sample));
            EventQueue.invokeAndWait(()->{
                NativeMessageReader viewer=new NativeMessageReader(all,NativeTheme.serif(18,false),()->{},"Full document");
                viewer.reveal("field notes");
                check(!viewer.next.isEnabled() && viewer.body.getText().contains("field notes"));
                check("Full document".equals(viewer.body.getAccessibleContext().getAccessibleName()));
            });
            Path output=dir.resolve("example.txt");
            NativeLibraryExport.save(output,all);
            try{NativeLibraryExport.save(output,"changed");throw new AssertionError();}
            catch(Problem e){check(e.code==409);}
            check(new String(Files.readAllBytes(output),StandardCharsets.UTF_8).equals(all));
            try{NativeLibraryExport.save(dir.resolve("file.html"),"test");throw new AssertionError();}
            catch(Problem e){check(e.code==400);}
            String versionsPath="api/artifacts/"+artifact.id+"/versions";
            NativeArtifactEditor[] active=new NativeArtifactEditor[1];
            java.util.concurrent.CompletableFuture<JsonObject> commit=new java.util.concurrent.CompletableFuture<>();
            EventQueue.invokeAndWait(()->{
                NativeArtifactEditor form=new NativeArtifactEditor(client,artifact,1,2,"Notebook",commit::complete);
                active[0]=form;form.history(new String[]{"Version 2","Version 1"});
                form.body.append("\nCompass");form.body.getActionMap().get("Undo draft").actionPerformed(null);
                check(form.body.getText().equals("Notebook"));
                form.body.getActionMap().get("Redo draft").actionPerformed(null);
                check(form.body.getText().contains("Compass"));
                form.body.getActionMap().get("Find text").actionPerformed(null);
                form.find.input.setText("PASS");check(form.body.getCaretPosition()==12);
                check(form.find.isVisible() && form.body.getHighlighter().getHighlights().length==1);
                form.setSize(440,340);layout(form);layout(form);check(form.save.getWidth()>100);
                if(args.length>0){
                    BufferedImage screen=new BufferedImage(440,340,BufferedImage.TYPE_INT_RGB);
                    Graphics2D g=screen.createGraphics();form.printAll(g);g.dispose();
                    try{ImageIO.write(screen,"png",Paths.get(args[0],"editor-440.png").toFile());}
                    catch(Exception e){throw new AssertionError(e);}
                }
                form.find.dismiss();
                form.getActionMap().get("Compare draft").actionPerformed(null);
                check(!form.original.isEditable() && form.original.getText().equals("Notebook"));
                check(form.columns.getComponentCount()==2 && form.body.getText().contains("Compass"));
                layout(form);layout(form);
                check(form.columns.getComponent(1).getY()>form.columns.getComponent(0).getY());
                form.versions.setSelectedIndex(0);form.versions.setSelectedIndex(1);check(form.original.getText().equals("Notebook"));
                form.versions.setSelectedIndex(0);
            });
            until(()->active[0].original.getText().contains("Water bottle"));
            EventQueue.invokeAndWait(()->{
                NativeArtifactEditor form=active[0];check(form.body.getText().equals("Notebook\nCompass"));
                form.setSize(780,430);layout(form);layout(form);
                check(form.columns.getComponent(1).getX()>form.columns.getComponent(0).getX());
                check(NativeArtifactEditor.firstChange("a🌿","a🌊")==1);
                check(NativeArtifactEditor.firstChange("a🌊","a🌊b")==3);
                check(NativeArtifactEditor.firstChange("abc","abc")==-1);
                form.first.doClick(0);
                check(form.original.getCaretPosition()==9 && form.body.getCaretPosition()==9);
                check(form.status.getText().contains("line 2"));
                if(args.length>0){
                    BufferedImage screen=new BufferedImage(780,430,BufferedImage.TYPE_INT_RGB);
                    Graphics2D g=screen.createGraphics();form.printAll(g);g.dispose();
                    try{ImageIO.write(screen,"png",Paths.get(args[0],"compare-780.png").toFile());}
                    catch(Exception e){throw new AssertionError(e);}
                }
                form.compare.doClick(0);check(form.columns.getComponentCount()==1);
                form.body.setText(" ");check(!form.save.isEnabled() && !form.find.isVisible());
                form.body.setText("Third version");form.getActionMap().get("Save version").actionPerformed(null);
                check(!form.save.isEnabled() && !form.body.isEditable());
            });
            JsonObject saved=commit.get(10,java.util.concurrent.TimeUnit.SECONDS);
            check(!saved.has("history") && num(saved,"version",0)==3);
            try{client.post(versionsPath,obj("expectedVersion",2,"content","Stale editor"));throw new AssertionError();}
            catch(Problem conflict){check(conflict.code==409);}
            check(NativeLibraryExport.collect(client,artifact,3).equals("Third version"));
            check(NativeLibraryExport.collect(client,artifact,1).equals("Notebook"));
            EventQueue.invokeAndWait(()->shelf.project(project,"Coastal fieldwork"));
            until(()->results()==1);
            EventQueue.invokeAndWait(()->{
                check(find(shelf,JComboBox.class,"Sort library").getSelectedIndex()==2);
                display(args,"project");
                JButton fresh=find(shelf,JButton.class,"New project chat");
                check(fresh.isVisible() && fresh.getWidth()>=70);
                check(find(shelf,JButton.class,"Show all").isVisible());
                check("Browse Chats".equals(shelf.getInputMap(JComponent.WHEN_ANCESTOR_OF_FOCUSED_COMPONENT).get(KeyStroke.getKeyStroke("alt 1"))));
                shelf.getActionMap().get("Browse Chats").actionPerformed(null);
            });
            until(()->find(shelf,JLabel.class,"No chats yet")!=null);
            EventQueue.invokeAndWait(()->{
                check(results()==0);
                find(shelf,JButton.class,"Show all").doClick(0);
                check(!find(shelf,JButton.class,"New project chat").isVisible());
                check(results()==3);
                JTextField query=find(shelf,JTextField.class,"Filter library");
                JList results=find(shelf,JList.class,"Library results");
                query.getActionMap().get("Last result").actionPerformed(null);
                check(results.getSelectedIndex()==2);
                query.getActionMap().get("Previous result").actionPerformed(null);
                check(results.getSelectedIndex()==1);
                query.setText("Planning");check(results.getSelectedIndex()==0 && results()==2);
                query.getActionMap().get("Next result").actionPerformed(null);
                check(results.getSelectedIndex()==1 && query.getAccessibleContext().getAccessibleDescription().contains("2 of 2"));
                query.getActionMap().get("First result").actionPerformed(null);
                check(results.getSelectedIndex()==0);display(args,"library-search");shelf.close();
            });
            EventQueue.invokeAndWait(()->{
                NativeTranscript thread=find(desktop.root,NativeTranscript.class,"Conversation");
                JsonObject answer=obj("id",id(),"role","assistant","content","The source is a project file [1].");
                JsonObject record=obj("id",cid,"projectId",project,"messages",new JsonObject[]{answer});
                thread.display(record);
                JsonArray fileSources=new JsonArray();
                fileSources.add(obj("kind","file","title","Tide pool notes.txt","fileId",file,"n",1,"offset",20000,"length",6));
                fileSources.add(obj("kind","file","title","Ignored","fileId","../bad","n",2));
                record.getAsJsonArray("messages").get(0).getAsJsonObject().add("sources",fileSources);
                thread.display(record);
                check(find(thread,JButton.class,"Open project source 2 · Ignored")==null);
                for(int n=3;n<=5;n++)fileSources.add(obj("kind","file","title","Appendix "+n,"fileId",file,"n",n));
                thread.display(record);
                JButton expanded=find(thread,JButton.class,"Show 4 sources");
                JPanel links=find(thread,JPanel.class,"Reply sources");
                check(expanded!=null && links!=null && !links.isVisible() && links.getComponentCount()==4);
                expanded.doClick(0);check(links.isVisible() && expanded.isSelected());
                expanded.doClick(0);check(!links.isVisible());expanded.doClick(0);
                JButton citation=find(thread,JButton.class,"Open project source 1 · Tide pool notes.txt");
                check(citation!=null);citation.doClick(0);
            });
            until(()->{
                JTextArea body=find(shelf,JTextArea.class,"Library text");
                return body!=null && body.getText().equals("🌊"+sample);
            });
            EventQueue.invokeAndWait(()->{
                javax.swing.text.Highlighter.Highlight[] spans=find(shelf,JTextArea.class,"Library text").getHighlighter().getHighlights();
                check(spans.length==1 && spans[0].getStartOffset()==0 && spans[0].getEndOffset()==7);
                display(args,"citation");
                shelf.getActionMap().get("Filter").actionPerformed(null);
                JTextField term=find(shelf,JTextField.class,"Find on page");
                term.setText("FIELD");
                check(find(shelf,JTextArea.class,"Library text").getHighlighter().getHighlights().length==2);
                display(args,"find");
                shelf.getActionMap().get("Leave library").actionPerformed(null);
                check(find(shelf,JTextArea.class,"Library text").getHighlighter().getHighlights().length==1);
                shelf.close();
            });
            EventQueue.invokeAndWait(()->{
                String[] visited={""};
                JsonObject hit=obj("url","https://example.org/coasts","site","wrong.invalid","title","Life along the shore",
                        "snippet","Watch the tide rise and fall across the rocky shore. Most animals in the pools are adapted to rapid changes.");
                NativeCitation card=new NativeCitation(hit,u->visited[0]=u.toString(),()->visited[0]="closed");
                card.setSize(426,345);layout(card);layout(card);
                check(find(card,JLabel.class,"example.org")!=null && visited[0].isEmpty());
                check(!find(card,JTextArea.class,"Source address").isEditable());
                if(args.length>0){
                    BufferedImage screen=new BufferedImage(426,345,BufferedImage.TYPE_INT_RGB);
                    Graphics2D g=screen.createGraphics();card.printAll(g);g.dispose();
                    try{ImageIO.write(screen,"png",Paths.get(args[0],"source-426.png").toFile());}
                    catch(Exception e){throw new AssertionError(e);}
                }
                find(card,JButton.class,"Open in browser").doClick(0);check(visited[0].equals("https://example.org/coasts"));
                card.getActionMap().get("Close source").actionPerformed(null);check("closed".equals(visited[0]));
                try{new NativeCitation(obj("url","file:///invalid"),u->{},()->{});throw new AssertionError();}
                catch(IllegalArgumentException blocked){}
                NativeLibrary.Rows many=new NativeLibrary.Rows();
                int[] changes=new int[1];
                many.addListDataListener(new javax.swing.event.ListDataListener(){
                    public void intervalAdded(javax.swing.event.ListDataEvent event){changes[0]++;}
                    public void intervalRemoved(javax.swing.event.ListDataEvent event){changes[0]++;}
                    public void contentsChanged(javax.swing.event.ListDataEvent event){changes[0]++;}
                });
                many.replace(java.util.Collections.nCopies(10000,document));
                check(many.size()==10000 && many.getElementAt(9000).toString().contains("Coastal fieldwork"));
                many.replace(java.util.Collections.singletonList(artifact));check(changes[0]==3);
            });
            JsonArray unsafe=new JsonArray();unsafe.add(obj("id","../bad","name","not a route","projectId",project));
            check(NativeLibrary.entries(DOCUMENTS,unsafe).isEmpty());
            JsonArray items=new JsonArray();
            items.add(obj("id",id(),"name","Zebra","projectId",project,"addedAt","2026-01-12"));
            items.add(obj("id",id(),"name","apple","projectId",project,"addedAt","2026-02-01"));
            java.util.List<NativeLibrary.Entry> sorted=NativeLibrary.entries(DOCUMENTS,items);
            check(sorted.get(0).title.equals("apple"));
            NativeLibrary.sort(sorted,1);check(sorted.get(0).title.equals("Zebra"));
            NativeLibrary.sort(sorted,2);check(sorted.get(0).title.equals("apple"));
            NativeLibrary.sort(sorted,3);check(sorted.get(0).title.equals("Zebra"));
        }finally{
            if(desktop!=null)EventQueue.invokeAndWait(desktop::close);
            server.stop(0);
        }
    }
    public static void main(String[] args)throws Exception{
        Path temp=Files.createTempDirectory("library-view-");
        try{run(temp,args);}
        finally{try(java.util.stream.Stream<Path> files=Files.walk(temp)){
            for(Path file:files.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(file);
        }}
        System.out.println("Local document and artifact views, filtering, stale results, inert text, responsive layout and invalid IDs passed.");
    }
}
