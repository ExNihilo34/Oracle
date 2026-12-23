package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.atomic.*;
import java.util.function.BooleanSupplier;
import javax.imageio.ImageIO;
import javax.swing.*;
import static oracle.Util.*;

/** Loopback-only fixture. No pairing, profiles, model access or remote machines. */
public final class NativeMachinesTest {
    private static final String FIRST="0123456789abcdef0123456789abcdef",SECOND="0123456789abcdef0123456789abcdee";
    private static void check(boolean ok,String label){if(!ok)throw new AssertionError(label);}
    private static JsonObject sample(boolean empty,boolean rpc){
        JsonArray helpers=new JsonArray();
        if(!empty){
            helpers.add(obj("id",FIRST,"name","Studio Mac","enabled",true,"online",true,"ready",true,
                    "memoryBytes",64L<<30,"models",3,"router",true));
            helpers.add(obj("id",SECOND,"name","Workshop PC","enabled",false,"online",true,"busy",true,
                    "memoryBytes",32L<<30,"models",1,"message","Answering another request"));
            helpers.add(obj("id","third","name","Travel laptop","enabled",true,"online",false,
                    "models",0,"message","Waiting for lending"));
            helpers.add(obj("id","fourth","name","A very long computer name that does not fit narrow windows",
                    "enabled",true,"online",true,"ready",true,"models",2));
        }
        return obj("version",4,"enabled",false,"mode","same","pool","auto","tag","b123","rpcSupported",rpc,
                "message","Machine settings are local to this PC.","helpers",helpers,"active",new JsonArray());
    }
    private static void arrange(Container parent){
        parent.doLayout();
        for(Component c:parent.getComponents())if(c instanceof Container && c.isVisible())arrange((Container)c);
    }
    private static void preview(String[] args,NativeMachines view,String name,int w,int h){
        view.setSize(w,h);for(int i=0;i<3;i++)arrange(view);
        for(Component item:new Component[]{view.enabled,view.refresh,view.mode,view.pool,view.apply}){
            Rectangle box=SwingUtilities.convertRectangle(item.getParent(),item.getBounds(),view);
            check(box.width>60 && box.height>15 && new Rectangle(w,h).contains(box),"Control "+box);
        }
        if(!view.choices.isEmpty())check(view.choices.get(FIRST).getWidth()>160,"Helper name space");
        BufferedImage canvas=new BufferedImage(w,h,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=canvas.createGraphics();
        try{
            view.printAll(g);
            if(args.length>0)ImageIO.write(canvas,"png",new File(args[0],"machines-"+name+".png"));
        }catch(IOException e){throw new AssertionError(e);}finally{g.dispose();}
    }
    private static void until(BooleanSupplier predicate)throws Exception{
        long deadline=System.nanoTime()+8000000000L;
        AtomicBoolean done=new AtomicBoolean();
        while(!done.get()){
            EventQueue.invokeAndWait(()->done.set(predicate.getAsBoolean()));
            if(System.nanoTime()>deadline)throw new AssertionError("Timed out");
            Thread.sleep(15);
        }
    }
    public static void main(String[] args)throws Exception{
        JsonObject duplicate=sample(false,true);
        duplicate.getAsJsonArray("helpers").get(1).getAsJsonObject().addProperty("id",FIRST);
        try{NativeMachines.checked(duplicate);throw new AssertionError("duplicate helper");}catch(Problem expected){}
        AtomicInteger refreshes=new AtomicInteger(),updates=new AtomicInteger(),confirmed=new AtomicInteger();
        AtomicBoolean reject=new AtomicBoolean(true),allow=new AtomicBoolean();
        AtomicReference<JsonObject> sent=new AtomicReference<>();
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        server.createContext("/api/machines",exchange->{
            int code=200;
            JsonObject response=sample(true,false);
            if("POST".equals(exchange.getRequestMethod()) && "/api/machines/refresh".equals(exchange.getRequestURI().getPath())){
                check(parse(new InputStreamReader(exchange.getRequestBody(),StandardCharsets.UTF_8)).size()==0,"Refresh payload");
                refreshes.incrementAndGet();response=sample(false,true);
            }else if("PUT".equals(exchange.getRequestMethod())){
                JsonObject request=parse(new InputStreamReader(exchange.getRequestBody(),StandardCharsets.UTF_8));
                sent.set(request);
                if(reject.get()){response=obj("error","Refresh before saving.");code=409;}
                else {
                    response=sample(false,true);
                    response.addProperty("version",5);response.addProperty("enabled",true);
                    response.addProperty("pool","all");response.addProperty("mode","any");
                    response.add("active",GSON.toJsonTree(new String[]{"Workshop PC"}));
                    response.getAsJsonArray("helpers").get(0).getAsJsonObject().addProperty("enabled",false);
                    response.getAsJsonArray("helpers").get(1).getAsJsonObject().addProperty("enabled",true);
                }
            }
            byte[] bytes=GSON.toJson(response).getBytes(StandardCharsets.UTF_8);
            exchange.sendResponseHeaders(code,bytes.length);exchange.getResponseBody().write(bytes);exchange.close();
        });
        server.start();
        try(NativeClient client=new NativeClient("http://127.0.0.1:"+server.getAddress().getPort()+"/")){
            NativeMachines[] view=new NativeMachines[1];
            EventQueue.invokeAndWait(()->{
                NativeTheme.dialogs();
                NativeMachines v=view[0]=new NativeMachines(client,updates::incrementAndGet);
                v.confirm=(question,action)->{
                    check(question.contains("conversation") && question.contains("images") && question.contains("layers") &&
                            question.contains("matching engine"),"Disclosure");
                    confirmed.incrementAndGet();return allow.get();
                };
                Dimension d=v.getPreferredSize();check(d.width<800 && d.height<700,"Initial dialog dimensions "+d);
                v.load(false);
                check(!v.apply.isEnabled() && !v.refresh.isEnabled(),"Loading");
            });
            NativeMachines v=view[0];
            until(()->v.enabled.isEnabled());
            EventQueue.invokeAndWait(()->{
                check(v.choices.isEmpty() && refreshes.get()==0 && !v.pool.isEnabled(),"No automatic probe");
                preview(args,v,"empty",625,569);
                v.getActionMap().get("Refresh").actionPerformed(null);
            });
            until(()->v.enabled.isEnabled() && updates.get()==1);
            EventQueue.invokeAndWait(()->{
                check(v.choices.size()==4 && refreshes.get()==1 && !v.apply.isEnabled(),"Refresh");
                v.enabled.doClick(0);
                v.mode.setSelectedIndex(2);v.pool.setSelectedIndex(2);
                v.choices.get(FIRST).doClick(0);v.choices.get(SECOND).doClick(0);
                preview(args,v,"compact",504,478);
                preview(args,v,"wide",960,742);
                v.apply.doClick(0);check(confirmed.get()==1 && sent.get()==null && v.apply.isEnabled(),"Declined");
                allow.set(true);v.getActionMap().get("Apply").actionPerformed(null);
            });
            until(()->v.apply.isEnabled() && sent.get()!=null);
            check(sent.get().equals(obj("version",4,"enabled",true,"mode","any","pool","all","disabled",new String[]{FIRST})),
                    "Minimal PUT and exact full helper IDs");
            EventQueue.invokeAndWait(()->{
                check(!v.choices.get(FIRST).isSelected() && updates.get()==1,"Conflict preserves draft");
                reject.set(false);v.apply.doClick(0);
            });
            until(()->updates.get()==2);
            EventQueue.invokeAndWait(()->{
                check(!v.apply.isEnabled() && v.enabled.isSelected() && v.refresh.isEnabled(),"Applied");
                preview(args,v,"saved",640,595);
                v.mode.setSelectedIndex(0);v.pool.setSelectedIndex(0);
                check(v.apply.isEnabled() && v.enabled.isSelected(),"Manual selection still available");
            });
        }finally{server.stop(0);}
        System.out.println("Machines controls, privacy confirmation, loopback requests, refresh and compact layouts passed.");
    }
}
