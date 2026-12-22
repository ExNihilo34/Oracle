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

    private HttpURLConnection connect(String path) throws IOException {
        if (!path.matches("api/[A-Za-z0-9_/-]+") || path.contains("//")) throw new IOException();
        HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection(Proxy.NO_PROXY);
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
        Picture(String data,BufferedImage preview){this.data=data;this.preview=preview;}
    }
    static Picture picture(Path file) throws IOException {
        local(file);
        String type=fileType(file);
        int limit=5<<20;
        if(!Files.isRegularFile(file,LinkOption.NOFOLLOW_LINKS) || Files.size(file)>limit)
            throw new Problem(413,"Choose a PNG or JPEG up to 5 MB.");
        byte[] bytes;
        try(InputStream in=Files.newInputStream(file,LinkOption.NOFOLLOW_LINKS)){bytes=Request.bytes(in,limit);}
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
                return new Picture("data:"+type+";base64,"+Base64.getEncoder().encodeToString(bytes),reader.read(0,p));
            } finally{reader.dispose();}
        }
    }
    @Override public void close() { pool.shutdownNow(); }
}
