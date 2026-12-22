package oracle;
import com.google.gson.*;
import java.nio.file.*;
import java.util.*;
import static oracle.Util.*;

/** Optional real inference with an isolated profile and a neutral example. */
public final class CouncilLiveCheck {
    public static void main(String[] args)throws Exception{
        Path data=Files.createTempDirectory("oracle-java-council-check-");
        try{
        if(args.length==1 && "--cpu".equals(args[0])){
            String selected;
            try(Engine engine=new Engine(data)){
                selected=str(engine.models(),"current","");
                if(selected.isEmpty())throw new AssertionError("No local model found");
            }
            save(data.resolve("models.json"),obj("current",selected,selected,obj("contextSize",4096,"gpuLayers","0","vision",false)));
        }
        try(Oracle app=new Oracle(data,0);NativeClient client=new NativeClient(app.url())){
            app.start();
            long deadline=System.nanoTime()+java.util.concurrent.TimeUnit.MINUTES.toNanos(6);
            Thread.sleep(2200);
            JsonObject row=client.post("api/council",obj("question","Suggest one short title for a painting of a blue whale among stars. Use one sentence.",
                "style","review","length","short"));
            String id=str(row,"id","");
            if(id.isEmpty())throw new AssertionError("Council did not start");
            int count=0;
            while(System.nanoTime()<deadline){
                Thread.sleep(600);
                row=client.get("api/council/"+id).getAsJsonObject();
                int n=row.getAsJsonArray("turns").size();
                if(n!=count){count=n;System.out.println("Council turns started: "+n);}
                if("completed".equals(str(row,"status",""))){
                    if(count<3||str(row,"answer","").isEmpty())throw new AssertionError("No synthesis");
                    System.out.println("Live review completed with "+count+" turns. Final answer length "+str(row,"answer","").length()+".");
                    client.post("api/council/"+id+"/clear",obj());
                    return;
                }
                if("failed".equals(str(row,"status","")))throw new AssertionError(str(row,"message","Model failed"));
            }
            throw new AssertionError("Timed out waiting for the model");
        }
        }finally{
            try(java.util.stream.Stream<Path> all=Files.walk(data)){
                for(Path f:all.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(f);
            }
        }
    }
}
