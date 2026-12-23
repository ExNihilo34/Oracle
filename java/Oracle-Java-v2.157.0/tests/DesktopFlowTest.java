package oracle;

import com.sun.net.httpserver.HttpServer;
import java.awt.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.Comparator;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.BooleanSupplier;
import javax.swing.*;
import static oracle.Util.*;

/** Drive the native controls against an isolated server. No windows, credentials, downloads or main profile. */
public final class DesktopFlowTest {
    private static final String reply="Blue whale in a sea of stars";
    private static final AtomicInteger requests=new AtomicInteger();
    private static NativeDesktop desktop;
    private static <T extends JComponent> T find(Component component,Class<T> type,String name){
        if(type.isInstance(component)){
            JComponent c=(JComponent)component;
            if(name.equals(c.getAccessibleContext().getAccessibleName()) ||
                    c instanceof JButton && name.equals(((JButton)c).getText()))return type.cast(c);
        }
        if(component instanceof Container)for(Component child:((Container)component).getComponents()){
            T result=find(child,type,name);
            if(result!=null)return result;
        }
        return null;
    }
    private static JButton button(String text){return find(desktop.root,JButton.class,text);}
    private static void until(String step,BooleanSupplier ready)throws Exception{
        long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(30);
        do{
            FutureTask<Boolean> test=new FutureTask<>(() -> ready.getAsBoolean());
            EventQueue.invokeAndWait(test);
            if(test.get())return;
            Thread.sleep(40);
        }while(System.nanoTime()<deadline);
        throw new AssertionError("Timed out waiting for "+step);
    }
    private static void click(String name)throws Exception{
        until(name,() -> button(name)!=null && button(name).isEnabled() && button(name).isVisible());
        EventQueue.invokeAndWait(() -> button(name).doClick(0));
    }
    private static java.awt.datatransfer.Transferable files(java.io.File... files){
        return new java.awt.datatransfer.Transferable(){
            public java.awt.datatransfer.DataFlavor[] getTransferDataFlavors(){return new java.awt.datatransfer.DataFlavor[]{java.awt.datatransfer.DataFlavor.javaFileListFlavor};}
            public boolean isDataFlavorSupported(java.awt.datatransfer.DataFlavor f){return java.awt.datatransfer.DataFlavor.javaFileListFlavor.equals(f);}
            public Object getTransferData(java.awt.datatransfer.DataFlavor f){return java.util.Arrays.asList(files);}
        };
    }
    private static HttpServer engine()throws Exception{
        HttpServer local=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        local.createContext("/v1/models",x -> {
            byte[] data="{\"data\":[{\"id\":\"desktop-test\"}]}".getBytes(StandardCharsets.UTF_8);
            x.sendResponseHeaders(200,data.length);x.getResponseBody().write(data);x.close();
        });
        local.createContext("/v1/chat/completions",x -> {
            try{
                Request.bytes(x.getRequestBody(),1048576);
                requests.incrementAndGet();
                x.getResponseHeaders().set("Content-Type","text/event-stream");
                x.sendResponseHeaders(200,0);
                String line="data: {\"choices\":[{\"delta\":{\"content\":\""+reply+"\"}}]}\n\ndata: [DONE]\n\n";
                x.getResponseBody().write(line.getBytes(StandardCharsets.UTF_8));
            }finally{x.close();}
        });
        local.start();return local;
    }
    @SuppressWarnings({"rawtypes","unchecked"})
    private static void checkRow(JList list){
        Component row=list.getCellRenderer().getListCellRendererComponent(list,list.getModel().getElementAt(0),0,true,false);
        if(!(row instanceof JLabel) || !((JLabel)row).getText().toLowerCase(java.util.Locale.ROOT).contains("whale"))
            throw new AssertionError("Conversation title");
        row.setSize(224,34);
        java.awt.image.BufferedImage image=new java.awt.image.BufferedImage(224,34,java.awt.image.BufferedImage.TYPE_INT_RGB);
        Graphics2D g=image.createGraphics();
        try{row.printAll(g);}finally{g.dispose();}
        int ink=0;
        for(int y=3;y<31;y++)for(int x=14;x<210;x++)if(image.getRGB(x,y)!=image.getRGB(0,0))ink++;
        if(ink<50)throw new AssertionError("Conversation row rendered blank");
        Rectangle cell=new Rectangle(0,34,224,34);
        if(!NativeDesktop.rowAction(cell,new Point(204,46)) || NativeDesktop.rowAction(cell,new Point(90,46)) ||
            NativeDesktop.rowAction(cell,new Point(204,72)))throw new AssertionError("Menu hit area");
        if(!row.getAccessibleContext().getAccessibleDescription().contains("Shift+F10"))throw new AssertionError("Menu shortcut");
    }
    @SuppressWarnings({"rawtypes","unchecked"})
    private static void verifyDraft(JList list){
        Component row=list.getCellRenderer().getListCellRendererComponent(list,list.getModel().getElementAt(0),0,false,false);
        if(!((JLabel)row).getText().startsWith("Draft") || ((JLabel)row).getText().contains("Unsent image question") ||
           !row.getAccessibleContext().getAccessibleName().contains("unsent draft"))
            throw new AssertionError("Unsent draft indicator");
    }
    private static void arrange(Container parent){
        parent.doLayout();
        for(Component c:parent.getComponents())if(c instanceof Container && c.isVisible())arrange((Container)c);
    }
    private static void snapshot(String[] args,JPanel panel,String name,int width,int height){
        panel.setSize(width,height);for(int i=0;i<4;i++)arrange(panel);
        if(args.length==0)return;
        java.awt.image.BufferedImage image=new java.awt.image.BufferedImage(width,height,java.awt.image.BufferedImage.TYPE_INT_RGB);
        Graphics2D g=image.createGraphics();
        try{
            panel.printAll(g);javax.imageio.ImageIO.write(image,"png",Paths.get(args[0],name+"-"+width+".png").toFile());
        }catch(Exception err){throw new AssertionError(err);}finally{g.dispose();}
    }
    public static void main(String[] args)throws Exception{
        Path dir=Files.createTempDirectory("oracle-native-flow-");
        HttpServer backend=engine();
        String original=System.setProperty("oracle.backend","http://127.0.0.1:"+backend.getAddress().getPort());
        try(Oracle app=new Oracle(dir,0)){
            app.start();
            EventQueue.invokeAndWait(() -> {
                NativeTheme.dialogs();
                desktop=new NativeDesktop(app.url());
                desktop.start();
            });
            try{
                until("model list",() -> find(desktop.root,JComboBox.class,"Chat model").getItemCount()>0);
                if(args.length>0)EventQueue.invokeAndWait(()->{
                    snapshot(args,desktop.root,"welcome",1274,816);
                    snapshot(args,desktop.root,"welcome",3440,1440);
                    snapshot(args,desktop.root,"welcome",790,568);
                });
                if(!bool(desktop.client.get("api/settings").getAsJsonObject(),"digitalRain",false))
                    throw new AssertionError("New Matrix profiles start with quiet rain");
                if(!"matrix".equals(str(desktop.client.get("api/reading").getAsJsonObject(),"face","")))
                    throw new AssertionError("Matrix is the default reading face");
                EventQueue.invokeAndWait(()->{
                    desktop.root.getActionMap().get("Larger text").actionPerformed(null);
                    desktop.root.getActionMap().get("Reply font").actionPerformed(null);
                    desktop.root.getActionMap().get("Remember text size").actionPerformed(null);
                });
                long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(12);
                while(num(desktop.client.get("api/reading").getAsJsonObject(),"size",0)!=20){
                    if(System.nanoTime()>deadline)throw new AssertionError("Remember size");
                    Thread.sleep(30);
                }
                if(!"serif".equals(str(desktop.client.get("api/reading").getAsJsonObject(),"face","")))
                    throw new AssertionError("Reply face");
                EventQueue.invokeAndWait(()->desktop.root.getActionMap().get("Reset text").actionPerformed(null));
                java.io.File png=dir.resolve("sample.png").toFile();
                javax.imageio.ImageIO.write(new java.awt.image.BufferedImage(34,22,java.awt.image.BufferedImage.TYPE_INT_RGB),"png",png);
                EventQueue.invokeAndWait(()->{
                    JTextArea draft=find(desktop.root,JTextArea.class,"Message Oracle");TransferHandler handler=draft.getTransferHandler();
                    if(!handler.importData(draft,new java.awt.datatransfer.StringSelection("Unsent note")) ||
                            handler.importData(draft,files(png,png)) || handler.importData(draft,files(dir.resolve("bad.txt").toFile())) ||
                            !handler.importData(new TransferHandler.TransferSupport(draft,files(png))))throw new AssertionError("File transfer");
                });
                until("preview dropped attachment",()->find(desktop.root,JButton.class,"Attached picture")!=null);
                if(requests.get()!=0)throw new AssertionError("File transfer must not send");
                click("Remove picture");
                EventQueue.invokeAndWait(()->{
                    JTextArea draft=find(desktop.root,JTextArea.class,"Message Oracle");
                    java.awt.datatransfer.Transferable fake=new java.awt.datatransfer.Transferable(){
                        public java.awt.datatransfer.DataFlavor[] getTransferDataFlavors(){return new java.awt.datatransfer.DataFlavor[]{java.awt.datatransfer.DataFlavor.imageFlavor};}
                        public boolean isDataFlavorSupported(java.awt.datatransfer.DataFlavor f){return java.awt.datatransfer.DataFlavor.imageFlavor.equals(f);}
                        public Object getTransferData(java.awt.datatransfer.DataFlavor f){return new java.awt.image.BufferedImage(55,25,java.awt.image.BufferedImage.TYPE_INT_ARGB);}
                    };
                    if(!draft.getTransferHandler().importData(draft,fake))throw new AssertionError("Paste");
                });
                until("pasted image preview",()->find(desktop.root,JButton.class,"Attached picture").getIcon()!=null);
                if(requests.get()!=0)throw new AssertionError("No automatic image send");
                EventQueue.invokeAndWait(()->{
                    JCheckBox search=find(desktop.root,JCheckBox.class,"Web search");
                    if(search.isEnabled() || search.isSelected())throw new AssertionError("Image search disabled and off");
                });
                until("original dimensions",()->find(desktop.root,JButton.class,"Attached picture").getToolTipText().contains("55 \u00d7 25 px"));
                java.awt.image.BufferedImage banner=new java.awt.image.BufferedImage(100,20,1);
                for(int x=0;x<100;x++)for(int y=0;y<20;y++)banner.setRGB(x,y,x<20?0xff0000:x>80?0x0000ff:0x00ff00);
                java.awt.image.BufferedImage shown=(java.awt.image.BufferedImage)NativeChatPhoto.thumbnail(banner).getImage();
                if(shown.getRGB(4,21)!=0xffff0000||shown.getRGB(38,21)!=0xff0000ff)throw new AssertionError("Banner edges cropped");
                if(args.length>0)EventQueue.invokeAndWait(()->snapshot(args,desktop.root,"attached",790,568));
                click("Remove picture");
                EventQueue.invokeAndWait(()->{
                    if(!find(desktop.root,JTextArea.class,"Message Oracle").getText().equals("Unsent note"))
                        throw new AssertionError("Preserve text");
                    if(find(desktop.root,JCheckBox.class,"Web search").isSelected())throw new AssertionError("Removing an image cannot restore public queries silently");
                });
                click("Turn digital rain on or off");
                long end=System.nanoTime()+TimeUnit.SECONDS.toNanos(12);
                while(bool(desktop.client.get("api/settings").getAsJsonObject(),"digitalRain",true)){
                    if(System.nanoTime()>end)throw new AssertionError("Rain preference");
                    Thread.sleep(50);
                }
                EventQueue.invokeAndWait(() -> find(desktop.root,JTextArea.class,"Message Oracle").setText("Describe a whale."));
                EventQueue.invokeAndWait(()->desktop.root.getActionMap().get("Send key").actionPerformed(null));
                until("multiline mode",()->"Send  (Ctrl+Enter)".equals(button("Send").getToolTipText()));
                if(bool(desktop.client.get("api/settings").getAsJsonObject(),"sendWithEnter",true))
                    throw new AssertionError("Send key not saved");
                EventQueue.invokeAndWait(()->{
                    JTextArea draft=find(desktop.root,JTextArea.class,"Message Oracle");
                    draft.setCaretPosition(draft.getDocument().getLength());
                    draft.getActionMap().get("Send").actionPerformed(null);
                    if(!draft.getText().equals("Describe a whale.\n") || requests.get()!=0)
                        throw new AssertionError("Enter must insert a line break");
                    draft.getActionMap().get("Send now").actionPerformed(null);
                });
                click("Retry the latest reply");
                until("second reply",() -> requests.get()==2 && button("Retry the latest reply")!=null && button("Send").isVisible());
                until("chat list",() -> find(desktop.root,JList.class,"Saved chats").getModel().getSize()==1);
                EventQueue.invokeAndWait(() -> {
                    JTextField search=find(desktop.root,JTextField.class,"Search chat titles and previews");
                    JList list=find(desktop.root,JList.class,"Saved chats");
                    button("Pinned").doClick(0);
                    if(list.getModel().getSize()!=0)throw new AssertionError("Pinned filter");
                    button("Pinned").doClick(0);
                    if(list.getModel().getSize()!=1)throw new AssertionError("Restore recents");
                    desktop.root.getActionMap().get("Search messages").actionPerformed(null);
                    search.setText("No results here");
                    if(!search.getAccessibleContext().getAccessibleDescription().contains("all saved messages") ||
                            search.getActionMap().get("Search saved messages")==null)throw new AssertionError("All messages mode");
                    search.getActionMap().get("Clear").actionPerformed(null);
                    if(!search.getText().isEmpty() || search.getAccessibleContext().getAccessibleDescription().contains("all saved messages"))
                        throw new AssertionError("Exit all messages mode");
                    search.setText("missing");
                    if(list.getModel().getSize()!=0)throw new AssertionError("Empty search");
                    search.setText("whale");
                    if(list.getModel().getSize()!=1)throw new AssertionError("Matching search");
                });
                EventQueue.invokeAndWait(()->{
                    JTextArea draft=find(desktop.root,JTextArea.class,"Message Oracle");
                    draft.setText("Explain.");
                    JTextPane answer=find(desktop.root,JTextPane.class,"Oracle reply");
                    answer.select(0,10);
                    desktop.root.getActionMap().get("Quote reply").actionPerformed(null);
                    if(!draft.getText().equals("> Blue whale\n\nExplain.") ||
                            find(desktop.root,JCheckBox.class,"Web search").isSelected())
                        throw new AssertionError("Quote selection, preserve draft and disable web");
                    answer.select(0,0);draft.setText("");
                    button("Quote selection or reply").doClick(0);
                    if(!draft.getText().equals("> "+reply+"\n\n"))throw new AssertionError("Quote full reply");
                    draft.setText("");desktop.root.getActionMap().get("Quote reply").actionPerformed(null);
                    if(!draft.getText().equals("> "+reply+"\n\n"))throw new AssertionError("Keyboard quote");
                    draft.setText("");
                });
                click("Previous version");
                until("first saved reply",()->button("Previous version")!=null && !button("Previous version").isEnabled()
                        && "1/2".equals(button("Choose another saved version").getText()));
                click("Next version");
                until("second saved reply",()->button("Next version")!=null && !button("Next version").isEnabled()
                        && "2/2".equals(button("Choose another saved version").getText()));
                if(requests.get()!=2)throw new AssertionError("Switching versions must not ask the model");
                click("Helpful");until("optional note",()->button("Explain your rating")!=null);
                EventQueue.invokeAndWait(()->{
                    com.google.gson.JsonObject prior=obj("value","up","note","Short answer");
                    com.google.gson.JsonObject[] saved={null};
                    NativeFeedback feedback=new NativeFeedback(prior,result->saved[0]=result,()->{});
                    if(feedback.save.isEnabled())throw new AssertionError("unchanged note");
                    feedback.editor.setText(String.format("%0510d",2));
                    if(feedback.save.isEnabled())throw new AssertionError("long note");
                    feedback.editor.setText("Clear and direct");
                    snapshot(args,feedback,"feedback",460,326);
                    if(feedback.status.getHeight()<14 || !feedback.status.getText().contains("16 / 500") ||
                            !feedback.status.getText().equals(feedback.editor.getAccessibleContext().getAccessibleDescription()))
                        throw new AssertionError("Visible and spoken note length");
                    feedback.getActionMap().get("Save feedback").actionPerformed(null);
                    if(saved[0]==null || !"Clear and direct".equals(str(saved[0],"note","")) || !"Short answer".equals(str(prior,"note","")))
                        throw new AssertionError("independent feedback edit");
                    NativeFeedback review=new NativeFeedback(obj("value","down","reasons",new String[]{"Too long"}),result->saved[0]=result,()->{});
                    if(review.save.isEnabled() || !feedback.reasons.isEmpty())throw new AssertionError("preserve prior reasons");
                    review.reasons.get(0).doClick(0);
                    snapshot(args,review,"reasons",518,432);
                    for(JCheckBox item:review.reasons)if(item.getPreferredSize().width>item.getWidth() || item.getHeight()<16)
                        throw new AssertionError("Feedback reason does not fit");
                    review.save.doClick(0);
                    if(ChatsHistory.items(saved[0],"reasons").size()!=2 || saved[0].has("note"))throw new AssertionError("optional feedback reasons");
                });
                click("Remove helpful rating");
                until("rating cleared",()->button("Helpful")!=null && button("Not helpful")!=null);
                if(requests.get()!=2)throw new AssertionError("Feedback must not submit a message");
                EventQueue.invokeAndWait(()->{
                    for(int[] size:new int[][]{{790,568},{1274,816},{3440,1440}}){
                        snapshot(args,desktop.root,"conversation",size[0],size[1]);
                        checkRow(find(desktop.root,JList.class,"Saved chats"));
                        for(String name:new String[]{"Edit message","Next version","Previous version","Pin chat","Chat actions"}){
                            JButton action=button(name);
                            if(!new Rectangle(action.getParent().getSize()).contains(action.getBounds()) || action.getWidth()<1)
                                throw new AssertionError("Clipped action "+name+" at "+size[0]);
                        }
                    }
                });
                EventQueue.invokeAndWait(()->{
                    JTextArea input=find(desktop.root,JTextArea.class,"Message Oracle");
                    JPopupMenu menu=NativeThinking.menu("auto",desktop::chooseEffort);
                    ((JMenuItem)menu.getComponent(5)).doClick(0);
                    if(button("Thinking effort · High")==null)throw new AssertionError("Effort selection");
                    input.setText("Unsent image question");input.getTransferHandler().importData(input,files(png));
                });
                until("attach in chat",()->button("Attached picture").getIcon()!=null);
                click("New chat");
                EventQueue.invokeAndWait(()->{
                    if(button("Thinking effort · Auto")==null)throw new AssertionError("Effort crossed chats");
                    if(button("Attached picture").getIcon()!=null)throw new AssertionError("Photo in wrong chat");
                    desktop.root.getActionMap().get("Chat drafts").actionPerformed(null);
                    if(!button("Filter unsent drafts").isSelected() || find(desktop.root,JList.class,"Saved chats").getModel().getSize()!=1)
                        throw new AssertionError("Show unsent draft");
                    verifyDraft(find(desktop.root,JList.class,"Saved chats"));
                    button("Filter unsent drafts").doClick(0);
                    if(args.length>0)snapshot(args,desktop.root,"draft",790,568);
                    desktop.root.getActionMap().get("Previous chat").actionPerformed(null);
                    if(button("Attached picture").getIcon()==null)throw new AssertionError("Back to picture");
                    if(button("Thinking effort · High")==null)throw new AssertionError("Draft effort not restored");
                    desktop.root.getActionMap().get("Forward chat").actionPerformed(null);
                    if(button("Attached picture").getIcon()!=null)throw new AssertionError("Forward to previous draft");
                    find(desktop.root,JList.class,"Saved chats").setSelectedIndex(0);
                });
                until("restore image",()->button("Attached picture").getIcon()!=null &&
                    find(desktop.root,JTextArea.class,"Message Oracle").getText().equals("Unsent image question"));
                if(requests.get()!=2)throw new AssertionError("Restoring a photo cannot send");
                EventQueue.invokeAndWait(()->{
                    if(button("Thinking effort · High")==null)throw new AssertionError("Lost effort on reopen");
                    desktop.chooseEffort("auto");
                });
                click("Remove picture");
                EventQueue.invokeAndWait(()->find(desktop.root,JTextArea.class,"Message Oracle").setText(""));
                until("pin action",()->button("Pin chat")!=null && button("Pin chat").isEnabled());
                EventQueue.invokeAndWait(()->{
                    JPopupMenu menu=desktop.chatMenu();
                    JMenuItem pin=(JMenuItem)menu.getComponent(2);
                    if(!pin.getText().equals("Pin chat") || menu.getComponentCount()!=6)throw new AssertionError("Chat actions");
                    pin.doClick(0);
                });
                until("pinned",()->button("Unpin chat")!=null && button("Unpin chat").isEnabled());
                if(!bool(desktop.client.get("api/chats").getAsJsonArray().get(0).getAsJsonObject(),"starred",false))
                    throw new AssertionError("Pin not saved");
                EventQueue.invokeAndWait(()->{
                    if(!((JMenuItem)desktop.chatMenu().getComponent(2)).getText().equals("Unpin chat"))
                        throw new AssertionError("Pin reflected in menu");
                });
                EventQueue.invokeAndWait(()->{
                    JPopupMenu popup=desktop.recentMenu(0);
                    JMenuItem rowPin=(JMenuItem)popup.getComponent(2);
                    if(!rowPin.getText().equals("Unpin chat") || popup.getComponentCount()!=5 ||
                        desktop.recentMenu(-1).getComponentCount()!=0)throw new AssertionError("Sidebar menu");
                    rowPin.doClick(0);
                });
                until("unpinned",()->button("Pin chat")!=null && button("Pin chat").isEnabled());
                if(bool(desktop.client.get("api/chats").getAsJsonArray().get(0).getAsJsonObject(),"starred",true))
                    throw new AssertionError("Unpin not saved");
                EventQueue.invokeAndWait(()->desktop.root.getActionMap().get("Archive chat").actionPerformed(null));
                until("archive from sidebar",()->find(desktop.root,JList.class,"Saved chats").getModel().getSize()==0);
                click("Your library");click("Chats");click("Archived");
                until("archived in library",()->find(desktop.root,JList.class,"Library results").getModel().getSize()==1);
                click("Open");
                EventQueue.invokeAndWait(()->desktop.root.getActionMap().get("Archive chat").actionPerformed(null));
                until("restore to sidebar",()->find(desktop.root,JList.class,"Saved chats").getModel().getSize()==1);
                String project=NativeClient.chatId(desktop.client.post("api/projects",obj("name","Field research")));
                Path notes=dir.resolve("Birds.txt");
                Files.write(notes,"The tern rests on a rocky ledge.".getBytes(StandardCharsets.UTF_8));
                NativeDocument.read(notes).upload(desktop.client,project);
                EventQueue.invokeAndWait(()->{
                    JTextArea area=find(desktop.root,JTextArea.class,"Message Oracle");area.setText("");
                    area.getActionMap().get("Type slash").actionPerformed(null);
                    area.replaceSelection("files");
                    area.getActionMap().get("Tools ENTER").actionPerformed(null);
                    if(!area.getText().isEmpty())throw new AssertionError("Files command left text");
                });
                until("document list",()->find(desktop.root,JList.class,"Library results").getModel().getSize()==1);
                EventQueue.invokeAndWait(()->{
                    JList area=find(desktop.root,JList.class,"Library results");
                    TransferHandler drop=area.getTransferHandler();
                    if(!drop.canImport(new TransferHandler.TransferSupport(area,files(notes.toFile()))) ||
                       drop.importData(new TransferHandler.TransferSupport(area,files(notes.toFile(),notes.toFile()))))
                        throw new AssertionError("Project document drop");
                });
                click("Open");
                until("document content",()->find(desktop.root,JTextArea.class,"Library text").getText().startsWith("The tern"));
                EventQueue.invokeAndWait(()->find(desktop.root,JTextArea.class,"Library text").select(4,14));
                click("Ask about");
                until("unsent document starter",()->find(desktop.root,JTextArea.class,"Message Oracle").getText().contains("Birds.txt")
                        && !find(desktop.root,JCheckBox.class,"Web search").isEnabled());
                EventQueue.invokeAndWait(()->{
                    String starter=find(desktop.root,JTextArea.class,"Message Oracle").getText();
                    if(!starter.endsWith("> tern rests\n\n") || starter.contains("rocky"))throw new AssertionError("Project quotation");
                });
                boolean projectFound=false;
                for(com.google.gson.JsonElement row:desktop.client.get("api/chats").getAsJsonArray())
                    if(project.equals(str(row.getAsJsonObject(),"projectId","")))projectFound=true;
                if(!projectFound || requests.get()!=2)throw new AssertionError("Ask about must create a private unsent project draft");
                until("project shortcut",()->desktop.chatMenu().getComponentCount()==7);
                EventQueue.invokeAndWait(()->((JMenuItem)desktop.chatMenu().getComponent(4)).doClick(0));
                until("project documents",()->button("Instructions")!=null && button("Instructions").getParent().getParent().isVisible()
                        && find(desktop.root,JList.class,"Library results").getModel().getSize()==1);
                click("Close library");
                if(requests.get()!=2)throw new AssertionError("Browsing a project sent a message");
                EventQueue.invokeAndWait(()->find(desktop.root,JTextField.class,"Search chat titles and previews").setText(""));
                until("both chats",()->find(desktop.root,JList.class,"Saved chats").getModel().getSize()==2);
                EventQueue.invokeAndWait(()->{
                    JPopupMenu menu=desktop.recentMenu(0);
                    if(menu.getComponentCount()!=6)menu=desktop.recentMenu(1);
                    JMenuItem filter=(JMenuItem)menu.getComponent(3);
                    button("Filter unsent drafts").doClick(0);
                    if(find(desktop.root,JList.class,"Saved chats").getModel().getSize()!=1)throw new AssertionError("Draft count");
                    button("Filter unsent drafts").doClick(0);
                    if(!filter.getText().equals("Only this project"))throw new AssertionError("Project filter missing");
                    filter.doClick(0);
                    if(find(desktop.root,JList.class,"Saved chats").getModel().getSize()!=1)throw new AssertionError("Wrong project count");
                    if(find(desktop.root,JLabel.class,"Project filter · Field research")==null)throw new AssertionError("Named project");
                    if(args.length>0)snapshot(args,desktop.root,"sidebar-project",790,568);
                    button("Clear project filter").doClick(0);
                    if(find(desktop.root,JList.class,"Saved chats").getModel().getSize()!=2)throw new AssertionError("Reset project");
                    JTextField search=find(desktop.root,JTextField.class,"Search chat titles and previews");
                    search.setText("Research  FIÉLD");
                    if(find(desktop.root,JList.class,"Saved chats").getModel().getSize()!=1)throw new AssertionError("Search by project");
                    search.setText("");
                });
                EventQueue.invokeAndWait(()->{
                    JTextField box=find(desktop.root,JTextField.class,"Search chat titles and previews");
                    for(String movement:new String[]{"DOWN","DOWN","UP","DOWN"})
                        box.getActionMap().get(box.getInputMap().get(KeyStroke.getKeyStroke(movement))).actionPerformed(null);
                    if(!box.getAccessibleContext().getAccessibleDescription().endsWith("2 of 2") ||
                            !find(desktop.root,JTextArea.class,"Message Oracle").getText().contains("Birds.txt"))
                        throw new AssertionError("Arrow keys must not open a chat");
                    Object action=box.getInputMap().get(KeyStroke.getKeyStroke("shift F10"));
                    if(!"Search result actions".equals(action))throw new AssertionError("Keyboard menu");
                    box.getActionMap().get(action).actionPerformed(null);
                    if(!find(desktop.root,JTextArea.class,"Message Oracle").getText().contains("Birds.txt"))
                        throw new AssertionError("Search actions must not discard a draft");
                    box.setText("does not match anything");box.getActionMap().get("Clear").actionPerformed(null);
                    if(!box.getText().isEmpty())throw new AssertionError("Clear filter");
                    box.setText("whale");
                    if(find(desktop.root,JList.class,"Saved chats").getModel().getSize()!=1)throw new AssertionError("Filtered list");
                    ((JMenuItem)desktop.recentMenu(0).getComponent(0)).doClick(0);
                    if(!box.getText().isEmpty())throw new AssertionError("Open from search resets filter");
                });
                until("selected chat",()->find(desktop.root,JTextArea.class,"Message Oracle").getText().isEmpty());
                if(requests.get()!=2)throw new AssertionError("Search must not submit");
                until("edit action",()->button("Edit message")!=null);
                String chat="";
                for(com.google.gson.JsonElement row:desktop.client.get("api/chats").getAsJsonArray())
                    if(str(row.getAsJsonObject(),"projectId","").isEmpty())chat=str(row.getAsJsonObject(),"id","");
                String base="api/chats/"+chat;
                com.google.gson.JsonObject before=desktop.client.get(base).getAsJsonObject();
                String path=base+"/messages/"+str(before.getAsJsonArray("messages").get(0).getAsJsonObject(),"id","")+"/edit";
                NativeEdit[] form=new NativeEdit[2];boolean[] saved={false};
                for(int i=0;i<2;i++){
                    final int index=i;
                    EventQueue.invokeAndWait(()->{
                        NativeEdit edit=form[index]=new NativeEdit(desktop.client,path,index==0?"old":str(before,"updatedAt",""),
                                "Describe a whale.","auto",()->saved[0]=true,()->{});
                        if(edit.send.isEnabled())throw new AssertionError("Unchanged edit");
                        edit.editor.setText("Describe a whale in the Arctic.");
                        if(index==0)snapshot(args,edit,"edit",584,430);
                        edit.editor.getActionMap().get("Send edit").actionPerformed(null);
                        edit.send.doClick(0);
                    });
                    if(i==0)until("stale edit retained",()->form[0].editor.isEditable() && form[0].status.getText().contains("chat changed"));
                }
                until("edited",()->saved[0] && requests.get()==3);
                // Receiving the request on the fixture precedes persisting the completed reply.
                long finished=System.nanoTime()+TimeUnit.SECONDS.toNanos(15);
                while(bool(desktop.client.get(base).getAsJsonObject(),"generating",false)){
                    if(System.nanoTime()>finished)throw new AssertionError("Edit reply did not finish");
                    Thread.sleep(40);
                }
                until("edit controls idle",()->button("Pin chat")!=null && button("Pin chat").isEnabled() && button("Send").isVisible());
                com.google.gson.JsonObject after=desktop.client.get(base).getAsJsonObject();
                if(num(after.getAsJsonArray("messages").get(0).getAsJsonObject(),"versionCount",0)!=2 ||
                        bool(after.getAsJsonObject("tools"),"web",true))throw new AssertionError("Edit branch");
                NativeLibrary library=find(desktop.root,NativeLibrary.class,"Your library");
                EventQueue.invokeAndWait(()->library.project(project,"Field research"));
                until("new project chat button",()->button("New project chat")!=null && button("New project chat").isVisible());
                click("New project chat");
                until("new empty project draft",()->desktop.chatMenu().getComponentCount()==7 &&
                        find(desktop.root,JTextArea.class,"Message Oracle").getText().isEmpty() &&
                        !find(desktop.root,JCheckBox.class,"Web search").isEnabled());
                if(requests.get()!=3)throw new AssertionError("Blank chat must stay unsent");
                EventQueue.invokeAndWait(()->{
                    NativeTranscript replyView=find(desktop.root,NativeTranscript.class,"Conversation");
                    replyView.display(obj("id","test","messages",new com.google.gson.JsonObject[]{
                        obj("role","assistant","content","# A heading\nA reply with a short section.")}));
                    JMenuItem item=(JMenuItem)desktop.chatMenu().getComponent(4);
                    if(!item.getText().equals("Reply outline") || !item.getAccelerator().equals(KeyStroke.getKeyStroke("control shift H")))
                        throw new AssertionError("Conditional reply outline");
                });
                System.out.println("Native chat, pin, retry, keyboard search, unsent project drafts and revision-safe edit passed.");
            }finally{EventQueue.invokeAndWait(desktop::close);}
        }finally{
            backend.stop(0);
            if(original==null)System.clearProperty("oracle.backend");else System.setProperty("oracle.backend",original);
            try(java.util.stream.Stream<Path> files=Files.walk(dir)){
                for(Path p:files.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(p);
            }
        }
    }
}
