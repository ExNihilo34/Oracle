package oracle;
import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.net.*;
import java.io.*;
import java.nio.file.*;
import java.util.Comparator;
import static java.nio.charset.StandardCharsets.UTF_8;
import static oracle.Util.*;

public final class NativeDocumentTest {
    private static void check(boolean ok){if(!ok)throw new AssertionError();}
    private static void reject(Path file,int code)throws Exception{
        try{NativeDocument.read(file);throw new AssertionError();}
        catch(Problem p){check(p.code==code);}
    }
    private static void run(Path dir)throws Exception{
        Library library=new Library(dir,JsonObject::new);
        HttpServer server=HttpServer.create(new InetSocketAddress("127.0.0.1",0),4);
        server.createContext("/",exchange->{
            Request r=new Request(exchange);
            try{r.validate();if(!library.handle(r))throw Library.unknown();}
            catch(Problem p){r.error(p.code,p.getMessage());}
            catch(Exception e){r.error(500,"Import test failed.");}
            finally{exchange.close();}
        });
        server.start();
        try(NativeClient client=new NativeClient("http://127.0.0.1:"+server.getAddress().getPort()+"/")){
            String first=NativeClient.chatId(client.post("api/projects",obj("name","North")));
            String second=NativeClient.chatId(client.post("api/projects",obj("name","South")));
            Path source=dir.resolve("Field notes.txt");
            Files.write(source,"Local tide observations 🌊".getBytes(UTF_8));
            check(NativeDocument.dropped(java.util.Collections.singletonList(source.toFile())).equals(source));
            for(Object invalid:new Object[]{source.toFile(),java.util.Arrays.asList(source.toFile(),source.toFile()),
                    java.util.Collections.singletonList(new File("relative.txt")),java.util.Collections.singletonList("file")})
                try{NativeDocument.dropped(invalid);throw new AssertionError();}catch(Problem p){check(p.code==400);}
            NativeDocument document=NativeDocument.read(source);
            Files.write(source,"Replaced after preview".getBytes(UTF_8));
            check(client.get("api/projects/files").getAsJsonArray().size()==0);
            try{document.upload(client,"../invalid");throw new AssertionError();}
            catch(Problem p){check(p.code==400);}
            String file=NativeClient.chatId(document.upload(client,second));
            JsonArray records=client.get("api/projects/files").getAsJsonArray();
            check(records.size()==1);
            JsonObject row=records.get(0).getAsJsonObject();
            check(NativeClient.value(row,"name").equals("Field notes.txt"));
            check(NativeClient.value(row,"projectId").equals(second));
            check(!row.has("data") && !row.has("text"));
            check(client.get("api/projects/"+first).getAsJsonObject().getAsJsonArray("files").isEmpty());
            check(NativeClient.value(client.get("api/projects/"+second+"/files/"+file+"/text").getAsJsonObject(),"text").equals("Local tide observations 🌊"));
            check(new String(Files.readAllBytes(source),UTF_8).equals("Replaced after preview"));
            String body=String.join("",java.util.Collections.nCopies(1200,"🌊"))+"lighthouse";
            Path root=Files.createDirectories(dir.resolve("passages"));
            LibraryFiles files=new LibraryFiles(root);
            String key=id();
            Files.write(root.resolve("documents").resolve(key+".txt"),body.getBytes(UTF_8));
            JsonObject item=obj("id",key,"status","ready","name","report.txt","tokens",3000);
            JsonArray sources=new JsonArray();
            files.passages(obj("files",new JsonObject[]{item}),LibraryFiles.terms("lighthouse"),1024,sources);
            JsonObject selected=sources.get(0).getAsJsonObject();
            check(num(selected,"offset",-1)==1200 && num(selected,"length",-1)==10);
            reject(dir,400);Files.write(source,new byte[0]);reject(source,413);
            Files.write(source,new byte[]{0,1});reject(source,400);
            try(RandomAccessFile bytes=new RandomAccessFile(source.toFile(),"rw")){bytes.setLength(NativeDocument.MAX+1);}
            reject(source,413);
        }finally{server.stop(0);}
    }
    public static void main(String[] args)throws Exception{
        Path dir=Files.createTempDirectory("native-import-");
        try{run(dir);}
        finally{try(java.util.stream.Stream<Path> files=Files.walk(dir)){
            for(Path path:files.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(path);
        }}
        System.out.println("Native upload snapshot, project isolation, local extraction, file checks and original preservation passed.");
    }
}
