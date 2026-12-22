package oracle;

import com.google.gson.*;
import java.io.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import static oracle.NativeClient.value;

/** Explicit, text-only export of the current branch. Never dumps serialized chat records. */
final class NativeExport {
    private NativeExport(){}
    private static String safe(String value){
        if(Chats.CREDENTIAL.matcher(value).find())throw new Problem(400,"Remove credentials from the chat before exporting.");
        return value.replace("\r\n","\n").replace('\r','\n')
                .replaceAll("[\\p{Cntrl}&&[^\\n\\t]]","").replace("\n",System.lineSeparator());
    }
    static int write(JsonObject chat,Path path)throws IOException{
        if(Util.bool(chat,"generating",false))throw new Problem(409,"Wait for the reply to finish before saving.");
        String name=path.getFileName().toString();
        if(!name.toLowerCase(java.util.Locale.ROOT).endsWith(".txt") || name.contains(":") ||
                path.toString().startsWith("\\\\") || path.toString().startsWith("//"))
            throw new Problem(400,"Choose a local .txt file.");
        String title=safe(value(chat,"title"));
        JsonArray messages=ChatsHistory.items(chat,"messages");
        for(JsonElement e:messages){
            JsonObject row=e.getAsJsonObject();String role=value(row,"role");
            if("user".equals(role)||"assistant".equals(role))safe(value(row,"content"));
        }
        Path folder=path.toAbsolutePath().getParent();
        if(folder==null || !Files.isDirectory(folder))throw new Problem(400,"Choose an existing folder.");
        Path temp=Files.createTempFile(folder,".oracle-export-",".part");
        int count=0;
        try{
            try(BufferedWriter writer=Files.newBufferedWriter(temp,StandardCharsets.UTF_8)){
                writer.write(title.isEmpty()?"Oracle conversation":title);writer.newLine();
                for(JsonElement e:messages){
                    JsonObject row=e.getAsJsonObject();String role=value(row,"role");
                    if(!"user".equals(role)&&!"assistant".equals(role))continue;
                    writer.newLine();writer.write("user".equals(role)?"You":"Oracle");writer.newLine();
                    writer.write(safe(value(row,"content")));writer.newLine();
                    int images=ChatsHistory.items(row,"images").size();
                    if(images>0){writer.write("[Pictures omitted: "+images+"]");writer.newLine();}
                    count++;
                }
            }
            Files.move(temp,path);
        }catch(FileAlreadyExistsException exists){throw new Problem(409,"That file already exists. Save under a different name.");}
        finally{Files.deleteIfExists(temp);}
        return count;
    }
}
