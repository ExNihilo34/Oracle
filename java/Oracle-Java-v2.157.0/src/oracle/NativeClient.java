package oracle;

import com.google.gson.*;
import java.awt.Desktop;
import java.awt.EventQueue;
import java.awt.image.BufferedImage;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Consumer;
import javax.imageio.ImageIO;
import javax.imageio.ImageReader;
import javax.imageio.stream.MemoryCacheImageInputStream;

import static oracle.Util.*;

/** The native window communicates exclusively with its own loopback gateway. */
final class NativeClient implements AutoCloseable {
    private final String base;
    private final ExecutorService pool = Executors.newFixedThreadPool(4, task -> {
        Thread thread = new Thread(task, "Oracle desktop request");
        thread.setDaemon(true);
        return thread;
    });

    NativeClient(String base) {
        if (!base.matches("http://127\\.0\\.0\\.1:[1-9][0-9]{0,4}/") || URI.create(base).getPort()>65535)
            throw new IllegalArgumentException("Use Oracle's local server address.");
        this.base = base;
    }
    static String value(JsonObject record, String field) { return str(record, field, ""); }
    static String compact(String text, int max) {
        String one = text.substring(0, Math.min(text.length(), max + 30)).replaceAll("\\s+", " ").trim();
        return one.length() <= max ? one : ChatsHistory.clip(one, max-1) + "…";
    }
    static String chatId(JsonObject record) throws IOException {
        String id = value(record, "id");
        if (!id.matches("[a-f0-9]{8,32}")) throw new IOException();
        return id;
    }
    <T> void async(Callable<T> task, Consumer<T> success, Consumer<String> failure) {
        if (pool.isShutdown()) return;
        pool.execute(() -> {
            try {
                final T result = task.call();
                EventQueue.invokeLater(() -> { if (!pool.isShutdown()) success.accept(result); });
            } catch (Exception error) {
                String message;
                if (error instanceof Problem) message = error.getMessage();
                else if (error instanceof SocketTimeoutException) message = "Oracle took too long to respond. Refresh before trying again.";
                else if (error instanceof FileSystemException) message = "Check the file, available space and folder permissions.";
                else message = "Oracle could not complete that action. Check the local server and try again.";
                EventQueue.invokeLater(() -> { if (!pool.isShutdown()) failure.accept(message); });
            }
        });
    }

    void browser(Consumer<String> failure) {
        async(() -> {
            Desktop.getDesktop().browse(URI.create(base));
            return true;
        }, ignored -> {}, ignored -> failure.accept("Open " + base + " in your browser."));
    }

    private HttpURLConnection connect(String path) throws IOException {return connect(path,-1,false);}
    JsonObject libraryPage(String path,int offset)throws IOException{return libraryPage(path,offset,false);}
    JsonObject libraryPage(String path,int offset,boolean bulk)throws IOException{
        if(offset<0 || offset>5000000 || !path.matches("api/(?:projects/[a-f0-9]{8,32}/files/[a-f0-9]{8,32}/text|artifacts/[a-f0-9]{8,32}/text/[1-9][0-9]{0,8})"))
            throw new IOException("Invalid library page.");
        HttpURLConnection c=connect(path,offset,bulk);
        try{return json(c).getAsJsonObject();}
        finally{c.disconnect();}
    }
    private HttpURLConnection connect(String path,int offset,boolean bulk) throws IOException {
        if (!"api/chats?projects=1".equals(path) && (!path.matches("api/[A-Za-z0-9_/-]+") || path.contains("//"))) throw new IOException();
        HttpURLConnection c = (HttpURLConnection) new URL(base + path+(offset<0?"":"?offset="+offset+(bulk?"&limit=200000":""))).openConnection(Proxy.NO_PROXY);
        c.setConnectTimeout(3000);
        c.setReadTimeout(20000);
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        return c;
    }
    private static InputStream response(HttpURLConnection c) throws IOException {
        int status = c.getResponseCode();
        if (status / 100 == 2) return c.getInputStream();
        String reason = "";
        try (InputStream in = c.getErrorStream()) {
            if (in != null) {
                byte[] data = Request.bytes(in, 65536);
                reason = value(parse(new StringReader(new String(data, StandardCharsets.UTF_8))), "error");
            }
        } catch (IOException | RuntimeException ignored) { }
        if (reason.isEmpty() || Chats.CREDENTIAL.matcher(reason).find())
            reason = "The local server could not process this request (HTTP " + status + ").";
        throw new Problem(status, compact(reason, 300));
    }
    private static JsonElement json(HttpURLConnection c) throws IOException {
        try (InputStream in = response(c);
             InputStreamReader reader = new InputStreamReader(in, StandardCharsets.UTF_8)) {
            return JsonParser.parseReader(reader);
        }
    }
    JsonElement get(String path) throws IOException {
        HttpURLConnection c = connect(path);
        try { return json(c); }
        finally { c.disconnect(); }
    }
    JsonObject post(String path, JsonObject data) throws IOException {
        return send("POST",path,data);
    }
    JsonObject put(String path, JsonObject data) throws IOException {
        return send("PUT",path,data);
    }
    private JsonObject send(String method,String path,JsonObject data) throws IOException {
        byte[] bytes = GSON.toJson(data).getBytes(StandardCharsets.UTF_8);
        HttpURLConnection c = connect(path);
        try {
            if("POST".equals(method) && path.matches("api/projects/[a-f0-9]{8,32}/files"))c.setReadTimeout(150000);
            c.setRequestMethod(method);
            c.setRequestProperty("Content-Type","application/json");
            c.setFixedLengthStreamingMode(bytes.length);
            c.setDoOutput(true);
            try (OutputStream out = c.getOutputStream()) { out.write(bytes); }
            return json(c).getAsJsonObject();
        } finally { c.disconnect(); }
    }
    static String fileType(Path file) {
        String name = file.getFileName().toString().toLowerCase(Locale.ROOT);
        if (name.endsWith(".png")) return "image/png";
        if (name.endsWith(".jpg") || name.endsWith(".jpeg")) return "image/jpeg";
        throw new Problem(400, "Choose a local PNG or JPEG image.");
    }
    static void local(Path path) {
        String full = path.toAbsolutePath().normalize().toString();
        if (full.startsWith("\\\\") || full.startsWith("//") || Files.isSymbolicLink(path))
            throw new Problem(400, "Choose a file on this computer.");
    }
    /** A snapshot of the chosen file. A later edit on disk cannot change what gets sent. */
    static final class Picture {
        final String data;
        final BufferedImage preview;
        final String description;
        Picture(String data,BufferedImage preview,String about){this.description=about;this.data=data;this.preview=preview;}
    }
    static Picture picture(Path file) throws IOException {
        local(file);
        String type=fileType(file);
        int limit=5<<20;
        if(!Files.isRegularFile(file,LinkOption.NOFOLLOW_LINKS) || Files.size(file)>limit)
            throw new Problem(413,"Choose a PNG or JPEG up to 5 MB.");
        byte[] bytes;
        try(InputStream in=Files.newInputStream(file,LinkOption.NOFOLLOW_LINKS)){bytes=Request.bytes(in,limit);}
        return picture(bytes,type);
    }
    static Picture pasted(BufferedImage image)throws IOException{
        int w=image.getWidth(),h=image.getHeight();
        if(w<1 || h<1 || w>16000 || h>16000 || (long)w*h>25000000)
            throw new Problem(413,"Choose a picture up to 25 megapixels.");
        final int limit=5<<20;
        ByteArrayOutputStream data=new ByteArrayOutputStream();
        // Encode in memory only. Bound the encoded bytes before creating a data URL.
        OutputStream bounded=new OutputStream(){
            @Override public void write(int b)throws IOException{
                if(data.size()>=limit)throw new IOException();data.write(b);
            }
            @Override public void write(byte[] b,int start,int len)throws IOException{
                if(len>limit-data.size())throw new IOException();data.write(b,start,len);
            }
        };
        javax.imageio.ImageWriter writer=ImageIO.getImageWritersByFormatName("png").next();
        try(javax.imageio.stream.MemoryCacheImageOutputStream out=new javax.imageio.stream.MemoryCacheImageOutputStream(bounded)){
            writer.setOutput(out);writer.write(image);
        }catch(IOException error){throw new Problem(413,"Paste a PNG under 5 MB or attach a smaller file.");}
        finally{writer.dispose();}
        return picture(data.toByteArray(),"image/png");
    }
    private static Picture picture(byte[] bytes,String type)throws IOException{
        try(MemoryCacheImageInputStream in=new MemoryCacheImageInputStream(new ByteArrayInputStream(bytes))){
            Iterator<ImageReader> readers=ImageIO.getImageReaders(in);
            if(!readers.hasNext())throw new Problem(415,"Choose a valid JPEG or PNG.");
            ImageReader reader=readers.next();
            try {
                if(!type.equalsIgnoreCase("image/"+reader.getFormatName()))
                    throw new Problem(415,"The picture type does not match the filename.");
                reader.setInput(in,true,true);
                int w=reader.getWidth(0),h=reader.getHeight(0);
                if(w<1 || h<1 || w>16000 || h>16000 || (long)w*h>25000000)
                    throw new Problem(413,"Choose a picture up to 25 megapixels.");
                javax.imageio.ImageReadParam p=reader.getDefaultReadParam();
                int step=Math.max(1,Math.max(w,h)/150);p.setSourceSubsampling(step,step,0,0);
                return new Picture("data:"+type+";base64,"+Base64.getEncoder().encodeToString(bytes),reader.read(0,p),
                    w+" \u00d7 "+h+" px   \u00b7   "+(type.endsWith("png")?"PNG":"JPEG")+"   \u00b7   "+Math.max(1,(bytes.length+1023)/1024)+" KiB");
            } finally{reader.dispose();}
        }
    }
    @Override public void close() { pool.shutdownNow(); }
}
