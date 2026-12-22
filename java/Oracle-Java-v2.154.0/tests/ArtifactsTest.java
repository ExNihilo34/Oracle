package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.util.Locale;
import static java.nio.charset.StandardCharsets.*;
import static oracle.Util.*;

/** Parser, storage and HTTP tests using temporary data only. */
public final class ArtifactsTest {
    private int port;
    private String headers;
    private static void check(boolean ok) { if (!ok) throw new AssertionError(); }
    private String call(String method, String route, JsonObject body, int expected) throws IOException {
        try (Socket socket = new Socket("127.0.0.1", port)) {
            socket.setSoTimeout(3000);
            byte[] request = body == null ? new byte[0] : GSON.toJson(body).getBytes(UTF_8);
            String head = method + " /api/artifacts" + route + " HTTP/1.1\r\nHost: 127.0.0.1:" + port
                    + "\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: " + request.length + "\r\n\r\n";
            socket.getOutputStream().write(head.getBytes(US_ASCII));
            socket.getOutputStream().write(request);
            String reply = new String(Request.bytes(socket.getInputStream(), 1 << 20), UTF_8);
            int split = reply.indexOf("\r\n\r\n");
            check(split > 0 && reply.startsWith("HTTP/1.1 " + expected + " "));
            headers = reply.substring(0, split).toLowerCase(Locale.ROOT);
            return reply.substring(split+4);
        }
    }
    private JsonObject get(String route) throws IOException {
        return parse(new StringReader(call("GET", route, null, 200)));
    }

    private void run(Path scratch) throws Exception {
        String cid = id(), project = id();
        JsonObject chat = obj("id", cid, "projectId", project, "title", "Test chat");
        Artifacts first = new Artifacts(scratch);
        String html = "<!doctype html><title>Test page</title><p>Example</p>";
        String example = "~~~text\nArtifact: ignored\n~~~\n**Artifact: Page**\n\n~~~html\n" + html + "\n~~~\n"
                + "Artifact: Guide\n~~~markdown\n# Start\n~~~java\nint n = 1;\n~~~\nEnd\n~~~";
        JsonObject message = obj("content", example, "id", id(), "modelName", "Mock");
        first.record(chat, message);
        check(first.count(cid) == 2);
        first.record(chat, message);
        JsonArray refs = message.getAsJsonArray("artifacts");
        check(refs.size() == 2);
        String page = "/" + refs.get(0).getAsJsonObject().get("id").getAsString();
        String guide = "/" + refs.get(1).getAsJsonObject().get("id").getAsString();
        Artifacts store = new Artifacts(scratch);
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 4);
        server.createContext("/", x -> {
            Request r = new Request(x);
            try { r.validate(); check(store.handle(r)); }
            catch (Problem p) { r.error(p.code, p.getMessage()); }
            catch (Exception ex) { r.error(500, "Unexpected test failure."); }
            finally { x.close(); }
        });
        port = server.getAddress().getPort();
        server.start();
        try {
            check(get("?chat=" + cid).getAsJsonArray("artifacts").size() == 2);
            check(get("?project=" + project).getAsJsonArray("artifacts").size() == 2);
            check(get("?project=" + id()).getAsJsonArray("artifacts").isEmpty());
            check(get(guide).getAsJsonArray("history").size() == 1);
            check(call("GET", guide + "/versions/1/download", null, 200).endsWith("End"));
            check(headers.contains("attachment;") && headers.contains("guide.md"));
            call("GET", guide + "/versions/1/view", null, 404);
            check(call("GET", page + "/versions/1/view", null, 200).equals(html));
            check(headers.contains("content-security-policy: sandbox;") && headers.contains("script-src 'none'")
                    && headers.contains("connect-src 'none'") && headers.contains("x-frame-options: sameorigin"));
            call("PATCH", page, obj("title", "GUIDE"), 409);
            call("PATCH", page, obj("title", "Renamed"), 200);
            check(str(get(page), "title", "").equals("Renamed"));
            call("POST", guide + "/versions", obj("content", "  "), 400);
            call("POST", guide + "/versions", obj("content", "Version two"), 201);
            check(get(guide).get("version").getAsInt() == 2);
            call("GET", guide + "/versions/3/download", null, 404);
            call("DELETE", page, null, 200);
            call("GET", page, null, 404);
            store.deleted(cid);
            check(store.count(cid) == 0 && new Artifacts(scratch).count(cid) == 0);
            System.out.println("Artifact parser, persistence, preview policy, version and deletion tests passed.");
        } finally {
            server.stop(0);
            store.deleted(cid);
        }
    }
    public static void main(String[] args) throws Exception {
        Path dir = Files.createTempDirectory("oracle-artifacts-test-");
        try { new ArtifactsTest().run(dir); }
        finally { Files.deleteIfExists(dir.resolve("artifacts")); Files.deleteIfExists(dir); }
    }
}
