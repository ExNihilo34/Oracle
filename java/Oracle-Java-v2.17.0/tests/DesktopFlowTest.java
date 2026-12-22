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
    public static void main(String[] args)throws Exception{
        Path dir=Files.createTempDirectory("oracle-native-flow-");
        HttpServer backend=engine();
        String original=System.setProperty("oracle.backend","http://127.0.0.1:"+backend.getAddress().getPort());
        try(Oracle app=new Oracle(dir,0)){
            app.start();
            EventQueue.invokeAndWait(() -> {
                desktop=new NativeDesktop(app.url());
                desktop.start();
            });
            try{
                until("model list",() -> find(desktop.root,JComboBox.class,"Chat model").getItemCount()>0);
                click("Turn digital rain on or off");
                long end=System.nanoTime()+TimeUnit.SECONDS.toNanos(12);
                while(bool(desktop.client.get("api/settings").getAsJsonObject(),"digitalRain",true)){
                    if(System.nanoTime()>end)throw new AssertionError("Rain preference");
                    Thread.sleep(50);
                }
                EventQueue.invokeAndWait(() -> find(desktop.root,JTextArea.class,"Message Oracle").setText("Describe a whale."));
                click("Send");click("Retry the latest reply");
                until("second reply",() -> requests.get()==2 && button("Retry the latest reply")!=null && button("Send").isVisible());
                until("chat list",() -> find(desktop.root,JList.class,"Saved chats").getModel().getSize()==1);
                EventQueue.invokeAndWait(() -> {
                    JTextField search=find(desktop.root,JTextField.class,"Search chat titles and previews");
                    JList list=find(desktop.root,JList.class,"Saved chats");
                    search.setText("missing");
                    if(list.getModel().getSize()!=0)throw new AssertionError("Empty search");
                    search.setText("whale");
                    if(list.getModel().getSize()!=1)throw new AssertionError("Matching search");
                });
                System.out.println("Native rain preference, chat, retry and search passed.");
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
