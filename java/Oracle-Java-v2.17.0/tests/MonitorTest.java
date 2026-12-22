package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.*;
import java.util.concurrent.TimeUnit;
import static java.nio.charset.StandardCharsets.UTF_8;
import static oracle.Util.*;

/** Standalone hardware and local monitor API checks. No model loads or user data needed. */
public final class MonitorTest {
    private static void check(boolean ok) { if (!ok) throw new AssertionError(); }

    private static void parser() {
        String csv = "8188, 3210, 4550, 36, 610.88, 8.9, Example card\r\n"
                + "[N/A], [Not Supported], [N/A], unavailable, 550.03, [N/A], Second GPU\n"
                + "unexpected diagnostic\n";
        JsonArray list = Monitor.cards(csv);
        check(list.size() == 2);
        JsonObject one = list.get(0).getAsJsonObject();
        check(one.get("totalBytes").getAsLong() == 8188L * 1024 * 1024);
        check(one.get("usedBytes").getAsLong() == 3210L * 1024 * 1024);
        check(one.get("percent").getAsInt() == 36);
        JsonObject two = list.get(1).getAsJsonObject();
        check(two.get("usedBytes").isJsonNull() && two.get("percent").isJsonNull());
        check(Monitor.cards("").isEmpty());
    }

    private static JsonObject waitForSample(Monitor monitor) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(6);
        while (System.nanoTime() < deadline) {
            JsonArray machines = monitor.reading().getAsJsonArray("machines");
            check(machines.size() == 1);
            JsonObject pc = machines.get(0).getAsJsonObject();
            check(bool(pc, "self", false));
            if (str(pc, "state", "").equals("ok")) return pc.getAsJsonObject("live");
            Thread.sleep(50);
        }
        throw new AssertionError("No hardware sample.");
    }

    private static JsonObject request(int port, String path) throws IOException {
        HttpURLConnection c = (HttpURLConnection)new URL("http://127.0.0.1:" + port + path).openConnection(Proxy.NO_PROXY);
        c.setConnectTimeout(1000);
        c.setReadTimeout(2000);
        try (InputStream stream = c.getInputStream()) {
            return parse(new InputStreamReader(stream, UTF_8));
        } finally { c.disconnect(); }
    }

    private static void routes(Monitor monitor) throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 4);
        server.createContext("/", x -> {
            Request r = new Request(x);
            try { r.validate(); check(monitor.handle(r)); }
            catch (Exception e) { r.error(500, "Monitor test failed."); }
            finally { x.close(); }
        });
        server.start();
        try {
            int port = server.getAddress().getPort();
            check(request(port, "/api/monitor").getAsJsonArray("machines").size() == 1);
            check(request(port, "/api/jobs").getAsJsonArray("jobs").isEmpty());
            check(!request(port, "/api/shared").get("on").getAsBoolean());
        } finally { server.stop(0); }
    }

    public static void main(String[] args) throws Exception {
        parser();
        try (Monitor disabled = new Monitor(null, false)) {
            check(waitForSample(disabled).getAsJsonArray("gpus").isEmpty());
            routes(disabled);
        }
        try (Monitor monitor = new Monitor(null)) {
            JsonObject live = waitForSample(monitor);
            JsonObject hardware = monitor.hardware();
            check(!str(hardware, "text", "").isEmpty());
            check(hardware.get("threads").getAsInt() > 0);
            JsonObject ram = live.getAsJsonObject("ram");
            check(ram.get("usedBytes").getAsLong() >= 0 && ram.get("totalBytes").getAsLong() >= ram.get("usedBytes").getAsLong());
            check(live.getAsJsonObject("models").getAsJsonArray("replies").isEmpty());
            check(hardware.getAsJsonArray("gpus").size() == live.getAsJsonArray("gpus").size());
            JsonObject cached = waitForSample(monitor);
            check(live.get("at").equals(cached.get("at")));
            Thread.sleep(1050);
            JsonObject next = waitForSample(monitor);
            for (int i = 0; i < 30 && live.get("at").equals(next.get("at")); i++) {
                Thread.sleep(100);
                next = waitForSample(monitor);
            }
            check(next.get("at").getAsDouble() > live.get("at").getAsDouble());
            if (args.length == 1 && args[0].equals("--expect-nvidia")) {
                check(!next.getAsJsonArray("gpus").isEmpty());
                JsonObject gpu = next.getAsJsonArray("gpus").get(0).getAsJsonObject();
                check(gpu.get("totalBytes").getAsLong() > 0 && gpu.get("usedBytes").getAsLong() >= 0);
                check(gpu.get("percent").getAsInt() >= 0 && gpu.get("percent").getAsInt() <= 100);
                check(!next.getAsJsonObject("cpu").get("percent").isJsonNull());
            }
            System.out.println("Live monitor passed on " + hardware.get("text").getAsString());
        }
    }
}
