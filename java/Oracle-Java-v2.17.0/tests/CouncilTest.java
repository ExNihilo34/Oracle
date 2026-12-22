package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.*;
import java.net.InetSocketAddress;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Consumer;
import static oracle.Util.*;

/** No model installation, user data, external services or visible window required. */
public final class CouncilTest {
    private static void check(boolean ok,String reason){if(!ok)throw new AssertionError(reason);}
    private static JsonObject catalog(){
        JsonArray list=new JsonArray();
        list.add(obj("id","local-a","name","First local model","contextSize",4096));
        list.add(obj("id","local-b","name","Second local model","contextSetting",2048));
        return obj("models",list,"current","local-a");
    }
    private static JsonObject delta(String body){
        JsonArray choices=new JsonArray();
        choices.add(obj("delta",obj("content",body,"reasoning_content","HIDDEN INTERNAL DATA")));
        return obj("choices",choices);
    }
    private static String message(JsonObject body,int index){
        return str(body.getAsJsonArray("messages").get(index).getAsJsonObject(),"content","");
    }
    private static final class Fake implements Council.Generation{
        final List<JsonObject> calls=new ArrayList<>();
        String vote="APPROVE ROUTINE",review="PASS",route="2";
        public void generate(JsonObject body,Consumer<JsonObject> stream,AtomicBoolean stop){
            calls.add(body);
            String system=message(body,0);
            String text="Contribution "+calls.size();
            if(system.contains("best perspective"))text=route+"\nA practical fit";
            if(system.contains("APPROVE or DENY"))text=vote+"\nReason for vote.";
            if(system.contains("Start with PASS"))text=review+"\nReason for verdict.";
            stream.accept(delta("<think>PRIVATE</think>"));
            stream.accept(delta(text));
        }
    }
    private static JsonObject finish(Council council)throws Exception{
        for(int i=0;i<200;i++){
            JsonObject state=council.snapshot("");
            if(!str(state,"status","").matches("running|cancelling"))return state;
            Thread.sleep(10);
        }
        throw new AssertionError("Council did not finish");
    }
    private static JsonObject exercise(Fake fake,String style,int calls,Object... options)throws Exception{
        try(Council service=new Council(CouncilTest::catalog,fake)){
            JsonObject args=obj(options);args.addProperty("style",style);args.addProperty("question","How do I compare my choices?");
            service.start(args);
            JsonObject state=finish(service);
            check("completed".equals(str(state,"status","")),style+" did not finish");
            check(!str(state,"answer","").isEmpty(),style+" has no answer");
            check(fake.calls.size()==calls,style+" unexpected call count "+fake.calls.size());
            check(state.getAsJsonArray("turns").size()==calls,"Missing contributions");
            check(!state.toString().contains("PRIVATE") && !state.toString().contains("HIDDEN"),"Private reasoning exposed");
            for(JsonObject request:fake.calls){
                check(!request.has("tools")&&request.getAsJsonArray("messages").size()==2,"Unexpected model inputs");
                check(message(request,1).contains("How do I compare"),"Dropped question");
                check(num(request,"max_tokens",0)>0,"Missing generation limit");
            }
            return state;
        }
    }
    private static void styles()throws Exception{
        Fake merge=new Fake();
        exercise(merge,"merge",4);
        check(!message(merge.calls.get(1),1).contains("Contribution"),"Merge was not independent");
        check(message(merge.calls.get(3),1).contains("Contribution 3"),"Chair did not see all drafts");
        Fake review=new Fake();
        exercise(review,"review",3);
        check(message(review.calls.get(1),1).contains("Contribution 1"),"Critic missed draft");
        check(message(review.calls.get(2),1).contains("Contribution 2"),"Writer missed critique");
        Fake debate=new Fake();exercise(debate,"debate",10,"rounds",2);
        check(message(debate.calls.get(4),1).contains("Contribution 3")&&!message(debate.calls.get(4),1).contains("Contribution 4"),
                "Debate round was not isolated");
        JsonArray seats=new JsonArray();
        seats.add(obj("model","local-a","role","creative"));seats.add(obj("model","local-b","role","expert"));
        Fake route=new Fake();exercise(route,"route",2,"seats",seats);
        check(str(route.calls.get(1),"model","").equals("local-b"),"Routed to wrong local model");
        Fake fallback=new Fake();fallback.route="99";
        check(str(exercise(fallback,"route",2),"notice","").contains("first seat"),"Invalid routing hid fallback");
        exercise(new Fake(),"triumvirate",6);
        Fake rejected=new Fake();rejected.review="REVISE";
        check(str(exercise(rejected,"triumvirate",6),"notice","").contains("skipped"),"Unapproved optimization");
        exercise(new Fake(),"magi",5);
        Fake deny=new Fake();deny.vote="DENY CRITICAL";
        check(str(exercise(deny,"magi",8),"answer","").contains("did not approve"),"Failed vote ignored");
        Fake unclear=new Fake();unclear.vote="Maybe";
        check(str(exercise(unclear,"magi",4,"amend",false),"notice","").contains("unclear"),"Malformed vote approved");
    }
    private static void invalid(Council service,int code,Object... pairs){
        try{service.start(obj(pairs));throw new AssertionError("Invalid Council request accepted");}
        catch(Problem p){check(p.code==code,"Wrong error "+p.code);}
    }
    private static void bounds()throws Exception{
        try(Council service=new Council(CouncilTest::catalog,new Fake())){
            invalid(service,400,"question","");
            invalid(service,400,"question","Test","style","nonexistent");
            invalid(service,400,"question","Test","rounds",10);
            invalid(service,400,"question","Test","seats",new JsonArray());
            invalid(service,404,"question","Test","chair","missing-model");
            invalid(service,400,"question","Test","url","unused");
            invalid(service,400,"question","Test","amend","no");
            invalid(service,400,"question",new String(new char[12000]).replace('\0','x'));
            check("idle".equals(str(service.snapshot(""),"status","")),"Invalid requests changed state");
        }
        String text="First "+new String(new char[10000]).replace('\0','x')+" last";
        String part=CouncilRun.excerpt(text,100);
        check(part.startsWith("First")&&part.endsWith("last")&&LibraryFiles.estimate(part)<=100,"Improper context clipping");
        try(Council service=new Council(CouncilTest::catalog,(body,stream,stop)->{})){
            service.start(obj("question","Test"));
            check("failed".equals(str(finish(service),"status","")),"Empty answer reported as success");
        }
    }
    private static void server()throws Exception{
        CountDownLatch started=new CountDownLatch(1);
        HttpServer http=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
        try(Council service=new Council(CouncilTest::catalog,(body,stream,stop)->{
            stream.accept(delta("Partial draft"));started.countDown();
            long end=System.nanoTime()+TimeUnit.SECONDS.toNanos(6);
            while(!stop.get() && System.nanoTime()<end)Thread.sleep(10);
        }); NativeClient client=new NativeClient("http://127.0.0.1:"+http.getAddress().getPort()+"/")){
            http.createContext("/api/council",x->{
                Request r=new Request(x);
                try{r.validate();check(service.handle(r),"Unrouted request");}
                catch(Problem p){r.error(p.code,p.getMessage());}
                finally{x.close();}
            });
            http.start();
            JsonObject first=client.post("api/council",obj("question","Test"));
            check(started.await(3,TimeUnit.SECONDS),"No progress");
            String path="api/council/"+str(first,"id","");
            check(client.get(path).toString().contains("Partial draft"),"No live update");
            invalid(service,409,"question","Second");
            client.post(path+"/cancel",obj());
            JsonObject stopped=finish(service);
            check(str(stopped,"status","").equals("cancelled")&&str(stopped,"answer","").isEmpty(),"Cancellation failed");
            check(stopped.getAsJsonArray("turns").size()==1,"Later turns ran after cancellation");
            client.post(path+"/clear",obj());
            check(!client.get("api/council").getAsJsonObject().has("question"),"Clear retained question");
        }finally{http.stop(0);}
    }
    private static void layout(Container p){p.doLayout();for(Component c:p.getComponents())if(c instanceof Container)layout((Container)c);}
    private static void desktop(){
        try(CouncilWindow view=new CouncilWindow("http://127.0.0.1:12345/")){
            view.load(catalog(),obj("status","idle"));
            check(view.settings().getAsJsonArray("seats").size()==3,"Desktop seats missing");
            for(int width:new int[]{880,1180}){
                view.root.setSize(width,690);layout(view.root);layout(view.root);
                BufferedImage image=new BufferedImage(width,690,BufferedImage.TYPE_INT_RGB);
                Graphics2D g=image.createGraphics();
                try{view.root.printAll(g);}finally{g.dispose();}
            }
        }
    }
    public static void main(String[] args)throws Exception{
        styles();bounds();server();EventQueue.invokeAndWait(CouncilTest::desktop);
        System.out.println("Council tests passed");
    }
}
