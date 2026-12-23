package oracle;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import com.google.gson.*;
import static oracle.Util.*;
public final class NativeExportTest {
    public static void main(String[] args)throws Exception{
        Path parent=Files.createTempDirectory("oracle-export"),out=parent.resolve("Chat.txt");
        try{
            JsonObject sample=obj("title","海","systemPrompt","hidden","messages",new Object[]{
                obj("role","system","content","hidden"),obj("role","user","content","海","images",new String[]{"hidden"}),
                obj("role","assistant","reasoning","hidden","content","Hello","alts",new String[]{"hidden"})});
            if(NativeExport.write(sample,out)!=2)throw new AssertionError();
            String text=new String(Files.readAllBytes(out),StandardCharsets.UTF_8);
            if(text.contains("hidden")|| !text.contains("海")|| !text.contains("Hello")|| !text.contains("Pictures omitted"))throw new AssertionError();
            try{NativeExport.write(obj(),out);throw new AssertionError();}catch(Problem expected){}
            if(!text.equals(new String(Files.readAllBytes(out),StandardCharsets.UTF_8)))throw new AssertionError();
            try{NativeExport.write(obj("generating",true),parent.resolve("busy.txt"));throw new AssertionError();}catch(Problem expected){}
        }finally{Files.deleteIfExists(out);Files.deleteIfExists(parent);}
        System.out.println("Text-only chat export, private fields and existing-file protections passed.");
    }
}
