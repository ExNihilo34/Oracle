package oracle;

import com.google.gson.JsonObject;
import com.sun.net.httpserver.Headers;
import com.sun.net.httpserver.HttpExchange;
import java.io.*;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.*;
import static oracle.Util.*;

final class Request {
    static final int MAX_BODY = 32 * 1024 * 1024;
    final HttpExchange exchange;
    final String path, method;
    private final Map<String,String> params = new LinkedHashMap<>();
    private JsonObject body;
    private boolean started;

    Request(HttpExchange x) {
        exchange = x;
        method = x.getRequestMethod();
        path = x.getRequestURI().getPath();
        Headers h = x.getResponseHeaders();
        h.set("Cache-Control","no-store");
        h.set("X-Content-Type-Options","nosniff");
        h.set("Referrer-Policy","no-referrer");
        h.set("Cross-Origin-Resource-Policy","same-origin");
        h.set("X-Frame-Options","DENY");
        h.set("Content-Security-Policy","default-src 'self'; connect-src 'self'; style-src 'self' 'unsafe-inline'; "
                + "img-src 'self' blob: data:; media-src 'self' blob: data:; frame-src 'self' blob:; "
                + "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'");
    }

    void validate() throws IOException {
        Headers h = exchange.getRequestHeaders();
        int port = exchange.getLocalAddress().getPort();
        String host = h.getFirst("Host");
        String origin = h.getFirst("Origin");
        String site = h.getFirst("Sec-Fetch-Site");
        if (!exchange.getRemoteAddress().getAddress().isLoopbackAddress() || host == null
                || h.get("Host").size() != 1
                || !(host.equals("127.0.0.1:"+port) || host.equals("localhost:"+port))
                || (origin != null && (!origin.equals("http://"+host) || h.get("Origin").size() != 1))
                || (site != null && !site.equals("none") && !site.equals("same-origin"))
                || h.containsKey("Forwarded") || h.containsKey("X-Forwarded-For") || h.containsKey("X-Forwarded-Host"))
            throw new Problem(403, "Open Oracle directly on this computer.");
        if (path == null || path.length() > 2048 || !path.matches("/[a-zA-Z0-9._/~%-]*")
                || path.contains("..") || path.contains("//") || path.contains("%") || exchange.getRequestURI().isAbsolute())
            throw new Problem(400,"Invalid path.");
        if (!Arrays.asList("GET","PUT","PATCH","POST","DELETE","HEAD").contains(method))
            throw new Problem(405,"Unsupported request method.");
        boolean write = !method.equals("GET") && !method.equals("HEAD");
        if (write) {
            String type = h.getFirst("Content-Type");
            if (type == null || !type.split(";",2)[0].trim().equalsIgnoreCase("application/json"))
                throw new Problem(415,"Send JSON with this request.");
        }
        if (h.containsKey("Content-Length")) {
            long size;
            try { size = Long.parseLong(h.getFirst("Content-Length")); }
            catch (NumberFormatException e) { throw new Problem(400,"Invalid content length."); }
            if (size < 0 || !write && size != 0) throw new Problem(400,"Unexpected body.");
            if (size > MAX_BODY) throw new Problem(413,"That file or message is too large.");
        }
        String q = exchange.getRequestURI().getRawQuery();
        if (q == null || q.isEmpty()) return;
        if (q.length() > 8192) throw new Problem(414,"Query too long.");
        try {
            for (String pair : q.split("&")) {
                String[] parts = pair.split("=",2);
                String name = URLDecoder.decode(parts[0],"UTF-8");
                String value = parts.length == 1 ? "" : URLDecoder.decode(parts[1],"UTF-8");
                if (params.put(name,value) != null) throw new Problem(400,"Repeated query parameter.");
            }
        } catch (IllegalArgumentException e) { throw new Problem(400,"Invalid query."); }
    }

    String query(String key) { return params.getOrDefault(key,""); }

    JsonObject body() throws IOException {
        if (body == null) {
            byte[] data = bytes(exchange.getRequestBody(), MAX_BODY);
            if (data.length == 0) return body = new JsonObject();
            try {
                body = parse(new InputStreamReader(new ByteArrayInputStream(data), StandardCharsets.UTF_8.newDecoder()));
            } catch (IOException | IllegalStateException | IllegalArgumentException e) {
                throw new Problem(400,"Send a valid JSON object.");
            }
        }
        return body;
    }

    static byte[] bytes(InputStream stream, int max) throws IOException {
        ByteArrayOutputStream data = new ByteArrayOutputStream();
        byte[] chunk = new byte[16384];
        for (int n; (n = stream.read(chunk)) != -1;) {
            if (n > max - data.size()) throw new Problem(413,"That file or message is too large.");
            data.write(chunk,0,n);
        }
        return data.toByteArray();
    }

    void json(Object result) throws IOException { json(200,result); }
    void json(int code, Object result) throws IOException {
        send(code,"application/json; charset=utf-8",GSON.toJson(result).getBytes(StandardCharsets.UTF_8));
    }
    void error(int code,String message) throws IOException {
        if (!started && exchange.getResponseCode() < 0) json(code, obj("error",message));
    }
    void send(int code,String type,byte[] data) throws IOException {
        started = true;
        Headers h = exchange.getResponseHeaders();
        h.set("Content-Type",type);
        if ("HEAD".equals(method)) {
            h.set("Content-Length",Integer.toString(data.length));
            exchange.sendResponseHeaders(code,-1);
            return;
        }
        exchange.sendResponseHeaders(code,data.length);
        exchange.getResponseBody().write(data);
    }
    void sse() throws IOException {
        started = true;
        exchange.getResponseHeaders().set("Content-Type","text/event-stream; charset=utf-8");
        exchange.getResponseHeaders().set("X-Accel-Buffering","no");
        exchange.sendResponseHeaders(200,0);
    }
    void event(String name, Object data) throws IOException {
        writeStream("event: "+name+"\ndata: "+GSON.toJson(data)+"\n\n");
    }
    void ping() throws IOException { writeStream(": ping\n\n"); }
    private void writeStream(String data) throws IOException {
        OutputStream out = exchange.getResponseBody();
        out.write(data.getBytes(StandardCharsets.UTF_8));
        out.flush();
    }
}
