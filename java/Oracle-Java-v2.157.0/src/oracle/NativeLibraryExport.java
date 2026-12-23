package oracle;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import com.google.gson.JsonObject;
import static oracle.NativeClient.value;
import static oracle.Util.num;

/** Save the specific version the user opened. Never use a display label for a disk path. */
final class NativeLibraryExport {
    private NativeLibraryExport(){}
    static String collect(NativeClient client,NativeLibrary.Entry item,int version)throws IOException{
        StringBuilder content=new StringBuilder();
        int offset=0,total=-1;
        do{
            if(Thread.currentThread().isInterrupted())throw new IOException();
            JsonObject page=client.libraryPage(item.path(version),offset,true);
            int count=num(page,"total",-1);
            String text=value(page,"text");
            int size=text.codePointCount(0,text.length());
            if(count<=0 || count>5000000 || (total!=-1 && total!=count) || num(page,"offset",-1)!=offset ||
                    size<=0 || size>200000 || offset+size>count ||
                    (item.kind==NativeLibrary.Kind.ARTIFACTS && num(page,"version",-1)!=version))
                throw new Problem(409,"The document changed. Open it again before saving.");
            content.append(text);offset+=size;total=count;
        }while(offset<total);
        String body=content.toString();
        Library.checkText(body);
        return body;
    }
    static void save(Path file,String body)throws IOException{
        NativeClient.local(file);
        Path path=file.toAbsolutePath().normalize();
        String name=path.getFileName()==null?"":path.getFileName().toString();
        if(!name.toLowerCase(java.util.Locale.ROOT).endsWith(".txt") || name.contains(":") ||
                name.matches("(?i)^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])[.].*"))
            throw new Problem(400,"Choose a new local .txt file.");
        Library.checkText(body);
        Path part=Files.createTempFile(path.getParent(),".oracle-text-",".part");
        try{
            Files.write(part,body.getBytes(StandardCharsets.UTF_8),StandardOpenOption.TRUNCATE_EXISTING,LinkOption.NOFOLLOW_LINKS);
            Files.move(part,path);
        }catch(FileAlreadyExistsException taken){throw new Problem(409,"That file already exists. Choose a new name.");}
        finally{Files.deleteIfExists(part);}
    }
}
