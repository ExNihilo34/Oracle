package oracle;

import com.google.gson.*;
import java.io.IOException;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.*;
import static oracle.Util.*;

/** One in-memory Council at a time, using the same serialized local Engine as chat. */
final class Council implements AutoCloseable {
    @FunctionalInterface interface Generation {
        void generate(JsonObject body, Consumer<JsonObject> stream, AtomicBoolean cancelled) throws Exception;
    }
    private final Supplier<JsonObject> catalog;
    private final Generation generation;
    private final ExecutorService worker=Executors.newSingleThreadExecutor(task -> {
        Thread t=new Thread(task,"Oracle Council");t.setDaemon(true);return t;
    });
    private CouncilRun current;
    private boolean closed;

    Council(Engine engine){this(engine::models,engine::generate);}
    Council(Supplier<JsonObject> catalog,Generation generation){
        this.catalog=catalog;this.generation=generation;
    }
    boolean handle(Request request)throws IOException{
        String root="/api/council";
        if(!request.path.equals(root) && !request.path.startsWith(root+"/"))return false;
        String suffix=request.path.substring(root.length());
        if(suffix.isEmpty()){
            if("GET".equals(request.method))request.json(snapshot(""));
            else if("POST".equals(request.method))request.json(202,start(request.body()));
            else throw new Problem(405,"Use GET or POST for Council.");
        }else{
            if(!suffix.matches("/[a-f0-9]{16}(/(cancel|clear))?"))throw missing();
            String run=suffix.substring(1,17);
            if(suffix.length()==17 && "GET".equals(request.method))request.json(snapshot(run));
            else if(suffix.length()>17 && "POST".equals(request.method)){
                request.body();
                request.json(suffix.endsWith("/clear")?clear(run):cancel(run));
            }else throw new Problem(405,"Use GET for progress or POST to cancel or clear.");
        }
        return true;
    }
    private static Problem missing(){return new Problem(404,"That Council session is no longer available.");}
    private CouncilRun session(String id){
        if(current==null || !current.id.equals(id))throw missing();
        return current;
    }
    synchronized JsonObject start(JsonObject input){
        if(closed)throw new Problem(503,"Oracle is closing.");
        if(current!=null && current.active())throw new Problem(409,"A Council is already running. Wait for it or stop it first.");
        CouncilPlan plan=new CouncilPlan(input,catalog.get());
        current=new CouncilRun(plan,catalog,generation);
        JsonObject accepted=current.snapshot();
        worker.execute(current);
        return accepted;
    }
    synchronized JsonObject snapshot(String id){
        if(!id.isEmpty())return session(id).snapshot();
        return current==null?obj("status","idle","turns",new JsonArray()):current.snapshot();
    }
    synchronized JsonObject cancel(String id){
        CouncilRun run=session(id);run.cancel();return run.snapshot();
    }
    synchronized JsonObject clear(String id){
        if(session(id).active())throw new Problem(409,"Stop the Council before clearing it.");
        current=null;return snapshot("");
    }
    @Override public synchronized void close(){
        closed=true;
        if(current!=null)current.cancel();
        current=null;
        worker.shutdownNow();
    }
}
