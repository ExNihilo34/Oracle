package oracle;
import java.io.*;
import java.nio.file.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.Comparator;
import com.google.gson.*;
import static oracle.Util.*;

/** Exercise the packaged UI, settings, request limits and isolation of the local server. */
public final class GatewayTest {
    private static int port;
    private static String send(String request, int status) throws Exception {
        try (Socket socket = new Socket("127.0.0.1", port)) {
            socket.setSoTimeout(4000);
            socket.getOutputStream().write(request.replace("@port",Integer.toString(port)).getBytes(StandardCharsets.UTF_8));
            socket.shutdownOutput();
            String result = new String(Request.bytes(socket.getInputStream(), 2 << 20),StandardCharsets.UTF_8);
            if (!result.startsWith("HTTP/1.1 " + status + " ")) throw new AssertionError("Expected " +status+" for "+request.split(" ")[1]+", got "+result.split("\r\n")[0]);
            return result.substring(result.indexOf("\r\n\r\n")+4);
        }
    }
    private static String get(String path, int expected) throws Exception {
        return send("GET "+path+" HTTP/1.1\r\nHost: 127.0.0.1:@port\r\nConnection: close\r\n\r\n",expected);
    }
    private static JsonObject settings(String patch,int status) throws Exception {
        String response = send("PUT /api/settings HTTP/1.1\r\nHost: localhost:@port\r\nOrigin: http://localhost:@port\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: "+patch.getBytes(StandardCharsets.UTF_8).length+"\r\n\r\n"+patch,status);
        return parse(new StringReader(response));
    }
    private static void check(boolean yes) { if (!yes) throw new AssertionError("Unexpected response."); }
    public static void main(String[] args) throws Exception {
        Path data = Files.createTempDirectory("oracle-http-test-");
        String previous = System.setProperty("oracle.models",data.toString());
        try {
            try (Oracle server = new Oracle(data,0)) {
                server.start();
                port = new URL(server.url()).getPort();
                check(get("/",200).contains("Oracle Java"));
                check(get("/assets/app.js",200).contains("openSettings"));
                String chat = get("/assets/ui/chat.js",200);
                check(chat.contains("Copy reply") && !chat.contains("oracleMediaDraft"));
                check(!get("/assets/ui/sidebar.js",200).contains("/media/"));
                check(get("/assets/ui/lessons.js",200).contains("historyOf"));
                check(javax.imageio.ImageIO.read(DesktopMenu.class.getResource("/web/icons/tray-light.png")) != null);
                get("/media/",404);
                get("/api/media/health",404);
                get("/api/media/jobs",404);
                check(!Files.exists(data.resolve("media")));
                check(get("/assets/app.css",200).contains("#78d6ff"));
                check(get("/api/status",200).contains("\"bits\":\"64\""));
                check(get("/v1/models",200).contains("\"data\":[]"));
                get("/web/../settings.json",400);
                get("/src/oracle/Oracle.java",404);
                get("/api/fake",404);
                try(NativeClient client=new NativeClient(server.url())){
                    check(num(client.get("api/reading").getAsJsonObject(),"size",0)==18);
                    for(Object invalid:new Object[]{12,17,32,18.5,"18"}){
                        try{client.put("api/reading",obj("size",invalid,"version",0));throw new AssertionError();}
                        catch(Problem expected){check(expected.code==400);}
                    }
                    client.put("api/reading",obj("size",22,"version",0));
                    try{client.put("api/reading",obj("size",24,"version",0));throw new AssertionError();}
                    catch(Problem expected){check(expected.code==409);}
                }
                send("GET /api/settings HTTP/1.1\r\nHost: invalid.example:@port\r\nConnection: close\r\n\r\n",403);
                send("GET /api/chats HTTP/1.1\r\nHost: localhost:@port\r\nOrigin: https://invalid.example\r\nConnection: close\r\n\r\n",403);
                send("POST /api/chats HTTP/1.1\r\nHost: localhost:@port\r\nContent-Type: text/plain\r\nConnection: close\r\nContent-Length: 0\r\n\r\n",415);
                settings("{\"userName\":\"a\",\"userName\":\"b\"}",400);
                settings("{\"idleUnloadMinutes\":-1}",400);
                settings("{\"userName\":\"Sample\",\"settingsVersion\":0}",200);
                settings("{\"userName\":\"Stale\",\"settingsVersion\":0}",409);
                settings("{\"remoteMode\":\"on\"}",400);
                check(get("/api/settings",200).contains("\"userName\":\"Sample\""));
            }
            try (Oracle server = new Oracle(data,0)) {
                server.start();
                port = new URL(server.url()).getPort();
                check(get("/api/settings",200).contains("\"userName\":\"Sample\""));
                check(!get("/api/logs",200).contains("Sample"));
                check(get("/api/reading",200).contains("\"size\":22"));
                check(!read(data.resolve("settings.json"),obj()).has("size"));
            }
        } finally {
            if (previous == null) System.clearProperty("oracle.models"); else System.setProperty("oracle.models",previous);
            try (java.util.stream.Stream<Path> paths = Files.walk(data)) {
                for (Path path : paths.sorted(Comparator.reverseOrder()).toArray(Path[]::new))
                    Files.deleteIfExists(path);
            }
        }
        System.out.println("Packaged UI, request validation, settings and restart passed.");
    }
}
