package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import static oracle.Util.*;

/**
 * Without arguments, exercise a stalled stream against an in-process loopback fixture.
 * To additionally exercise a real local model, supply -Doracle.models=<one local model folder>.
 * This test loads the smallest GGUF there on CPU and never changes normal data.
 * Use --live-defaults to exercise automatic placement and optionally a bundled PNG as well.
 */
public final class EngineTest {
    public static void main(String[] args) throws Exception {
        if (!System.getProperty("oracle.backend", "").isEmpty())
            throw new IllegalArgumentException("Run this test without oracle.backend.");
        Path scratch = Files.createTempDirectory("oracle-engine-test-");
        try {
            stalledStream(scratch);
            boolean defaults = args.length == 1 && args[0].equals("--live-defaults");
            if (!defaults && System.getProperty("oracle.models", "").isEmpty()) return;
            String selected;
            try (Engine engine = new Engine(scratch)) {
                selected = str(engine.models(), "current", "");
                if (selected.isEmpty()) throw new AssertionError("No local models found.");
                if (!"unloaded".equals(str(engine.status().getAsJsonObject("model"), "state", "")))
                    throw new AssertionError("The model should load only on demand.");
            }
            if (!defaults) save(scratch.resolve("models.json"), obj("current", selected, selected, obj("contextSize", 2048, "gpuLayers", "0", "vision", false)));
            try (Engine engine = new Engine(scratch)) {
                engine.configure(obj());
                JsonArray messages = new JsonArray();
                messages.add(obj("role", "user", "content", "Reply with only the word Hello."));
                JsonObject request = obj("messages", messages, "oracle_effort", "off", "max_tokens", 32, "temperature", 0);
                StringBuilder result = new StringBuilder();
                engine.generate(request, chunk -> {
                    JsonArray choices = chunk.getAsJsonArray("choices");
                    if (choices != null && !choices.isEmpty()) {
                        JsonObject choice = choices.get(0).getAsJsonObject();
                        result.append(str(choice.getAsJsonObject("delta"), "content", ""));
                    }
                }, new AtomicBoolean());
                if (result.toString().trim().isEmpty()) throw new AssertionError("No streamed response.");
                if (!"loaded".equals(str(engine.status().getAsJsonObject("model"), "state", "")))
                    throw new AssertionError("Model was not marked as loaded.");
                JsonObject active = engine.status().getAsJsonObject("model");
                System.out.println("Context: " + num(active, "contextSize", 0) + " | Vision: " + bool(active, "vision", false));
                Path sample = Paths.get("web", "icons", "icon-192.png");
                if (defaults && bool(active, "vision", false) && Files.isRegularFile(sample)) {
                    JsonArray content = new JsonArray();
                    content.add(obj("type","text","text","Briefly describe this sample image in one sentence."));
                    content.add(obj("type","image_url","image_url",obj("url","data:image/png;base64," +
                        java.util.Base64.getEncoder().encodeToString(Files.readAllBytes(sample)))));
                    JsonArray visual = new JsonArray();
                    visual.add(obj("role","user","content",content));
                    StringBuilder description = new StringBuilder();
                    engine.generate(obj("messages", visual, "oracle_effort", "off", "max_tokens", 80), chunk -> {
                        JsonArray choices = chunk.getAsJsonArray("choices");
                        if (choices != null && !choices.isEmpty())
                            description.append(str(choices.get(0).getAsJsonObject().getAsJsonObject("delta"), "content", ""));
                    }, new AtomicBoolean());
                    if (description.toString().trim().isEmpty()) throw new AssertionError("No image description.");
                    System.out.println("Sample image response: " + description.length() + " characters.");
                }
                AtomicBoolean stop = new AtomicBoolean();
                engine.generate(request, chunk -> stop.set(true), stop);
                if (!stop.get()) throw new AssertionError("Did not receive a chunk for cancellation.");
                System.out.println("Local model streamed " + result.length() + " characters. Second request cancelled.");
            }
        } finally {
            Files.deleteIfExists(scratch.resolve("models.json"));
            Files.deleteIfExists(scratch);
        }
    }

    private static void stalledStream(Path scratch) throws Exception {
        HttpServer fake = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 4);
        CountDownLatch release = new CountDownLatch(1), first = new CountDownLatch(1);
        fake.createContext("/v1/models", x -> {
            byte[] data = "{\"data\":[{\"id\":\"sample\"}]}".getBytes(StandardCharsets.UTF_8);
            x.sendResponseHeaders(200, data.length);
            x.getResponseBody().write(data);
            x.close();
        });
        fake.createContext("/v1/chat/completions", x -> {
            x.getResponseHeaders().add("Content-Type", "text/event-stream");
            x.sendResponseHeaders(200, 0);
            x.getResponseBody().write("data: {\"choices\":[]}\n\n".getBytes(StandardCharsets.UTF_8));
            x.getResponseBody().flush();
            try { release.await(6, TimeUnit.SECONDS); }
            catch (InterruptedException e) { Thread.currentThread().interrupt(); }
            x.close();
        });
        fake.start();
        System.setProperty("oracle.backend", "http://127.0.0.1:" + fake.getAddress().getPort());
        ExecutorService worker = Executors.newSingleThreadExecutor();
        try (Engine engine = new Engine(scratch)) {
            AtomicBoolean stop = new AtomicBoolean();
            Future<Void> running = worker.submit(() -> {
                engine.generate(obj(), frame -> first.countDown(), stop);
                return null;
            });
            if (!first.await(3, TimeUnit.SECONDS)) throw new AssertionError("No partial stream.");
            Thread.sleep(200);
            stop.set(true);
            try { running.get(2, TimeUnit.SECONDS); }
            finally { release.countDown(); }
            System.out.println("Cancelled a stalled loopback stream.");
        } finally {
            System.clearProperty("oracle.backend");
            worker.shutdownNow();
            fake.stop(0);
        }
    }
}
