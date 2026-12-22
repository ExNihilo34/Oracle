package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicReference;

import static oracle.Util.*;

/** Exercises the actual chat HTTP stack against a local deterministic model. */
public final class ChatsTest {
    private static String base;
    private static final CountDownLatch release = new CountDownLatch(1);
    private static final CountDownLatch stalled = new CountDownLatch(1), unblock = new CountDownLatch(1);
    private static final AtomicReference<JsonObject> prompt = new AtomicReference<>();

    private static void verify(boolean pass, String what) {
        if (!pass) throw new AssertionError(what);
    }
    private static HttpURLConnection open(String suffix) throws IOException {
        HttpURLConnection c = (HttpURLConnection)new URL(base + suffix).openConnection(Proxy.NO_PROXY);
        c.setConnectTimeout(2000);
        c.setReadTimeout(5000);
        return c;
    }
    private static JsonElement call(String verb, String suffix, JsonObject body) throws IOException {
        HttpURLConnection c = open(suffix);
        try {
            c.setRequestMethod(verb);
            if (body != null) {
                c.setDoOutput(true);
                c.setRequestProperty("Content-Type", "application/json");
                try (OutputStream out = c.getOutputStream()) {
                    out.write(GSON.toJson(body).getBytes(StandardCharsets.UTF_8));
                }
            }
            verify(c.getResponseCode() / 100 == 2, "Unexpected HTTP response on " + suffix);
            try (Reader reader = new InputStreamReader(c.getInputStream(), StandardCharsets.UTF_8)) {
                return JsonParser.parseReader(reader);
            }
        } finally { c.disconnect(); }
    }
    private static JsonObject post(String suffix, Object... data) throws IOException {
        return call("POST", suffix, obj(data)).getAsJsonObject();
    }
    private static JsonArray complete(String chat) throws Exception {
        for (int i=0; i<100; i++) {
            JsonObject response = call("GET", chat, null).getAsJsonObject();
            if (!bool(response, "generating", false)) return response.getAsJsonArray("messages");
            Thread.sleep(30);
        }
        throw new AssertionError("Reply took too long.");
    }

    private static JsonArray messages(JsonArray history, JsonObject settings, JsonObject model, int prefix) {
        JsonArray conversation = new JsonArray();
        conversation.addAll(history);
        conversation.add(obj("role","assistant", "pending",true));
        return ChatsHistory.request(obj("messages",conversation), settings,"",model,true,prefix)
                .getAsJsonArray("messages");
    }
    private static void historyTests() {
        JsonObject settings = obj("personalityOn",false, "tellTime",false, "artifacts",false);
        JsonObject model = obj("contextSetting",512);
        verify(ChatsHistory.contextSize(model)==512, "Unloaded model context ignored.");
        verify(ChatsHistory.contextSize(obj("contextSize",4096,"contextSetting",512))==4096, "Loaded context must win.");
        verify(ChatsHistory.contextSize(obj("contextSetting",-1))==8192, "Missing context fallback.");

        JsonArray thread = new JsonArray();
        for (int i=0;i<20000;i++) {
            thread.add(obj("role","user","content","Question "+i));
            thread.add(obj("role","assistant","content","Answer "+i));
        }
        thread.add(obj("role","user","content","Current prompt"));
        JsonArray shortWindow = messages(thread, settings, model, 0);
        int n = shortWindow.size();
        verify(n>2 && n<50 && n%2==1, "Long conversation was not limited to recent complete turns.");
        verify("Question 19999".equals(str(shortWindow.get(n-3).getAsJsonObject(),"content",""))
                && "Current prompt".equals(str(shortWindow.get(n-1).getAsJsonObject(),"content","")),
                "Recent conversation lost.");
        verify(messages(thread,settings,model,350).size()==1, "Model instructions did not reduce the history budget.");

        JsonArray adjacent = new JsonArray();
        adjacent.add(obj("role","user","content","First"));
        adjacent.add(obj("role","assistant","content","","error","Stopped"));
        adjacent.add(obj("role","user","content","Second"));
        adjacent.add(obj("role","assistant","content","Reply"));
        adjacent.add(obj("role","assistant","content","Reminder"));
        adjacent.add(obj("role","user","content","Third"));
        JsonArray merged = messages(adjacent, settings, model, 0);
        verify(merged.size()==3 && "First\n\nSecond".equals(str(merged.get(0).getAsJsonObject(),"content",""))
                && "Reply\n\nReminder".equals(str(merged.get(1).getAsJsonObject(),"content","")),
                "Same-role messages after stops or reminders were not merged.");

        JsonArray illustrated = new JsonArray();
        illustrated.add(obj("role","user","content","Earlier","images",new String[]{"old-image"}));
        illustrated.add(obj("role","assistant","content","Earlier reply"));
        illustrated.add(obj("role","user","content","Latest","images",new String[]{"latest-image"}));
        String saved = illustrated.toString();
        JsonObject small = obj("contextSize",2048,"vision",true);
        String limited = messages(illustrated,settings,small,0).toString();
        verify(limited.contains("latest-image") && !limited.contains("old-image") && limited.contains("Earlier reply"),
                "Older pictures should yield to recent text.");
        JsonObject large = obj("contextSize",8192,"vision",true);
        verify(messages(illustrated,settings,large,0).toString().contains("old-image"), "Older picture lost despite room.");
        verify(!messages(illustrated,settings,obj("contextSize",8192,"vision",false),0).toString().contains("old-image"),
                "Text-only model received a historical picture.");
        verify(saved.equals(illustrated.toString()),"Budgeting must not edit stored history.");

        String huge = new String(new char[50000]).replace('\0','界');
        illustrated.get(2).getAsJsonObject().addProperty("content",huge);
        JsonObject defaults = obj("personalityDefault","Help {name}.","userName","Ana","artifacts",false);
        JsonArray kept = messages(illustrated,defaults,small,0);
        verify(kept.size()==2 && str(kept.get(0).getAsJsonObject(),"content","").equals("Help Ana."),
                "Default personality or disabled artifact preference was lost.");
        JsonArray parts = kept.get(1).getAsJsonObject().getAsJsonArray("content");
        verify(huge.equals(str(parts.get(0).getAsJsonObject(),"text","")) && parts.toString().contains("latest-image"),
                "An oversized newest turn must reach the model intact.");
    }
    private static HttpServer fixture() throws Exception {
        HttpServer fake = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 4);
        fake.createContext("/v1/models", x -> {
            byte[] response = "{\"data\":[{\"id\":\"chat-test\"}]}".getBytes(StandardCharsets.UTF_8);
            x.sendResponseHeaders(200, response.length);
            x.getResponseBody().write(response);
            x.close();
        });
        fake.createContext("/v1/chat/completions", x -> {
            try {
                prompt.set(parse(new InputStreamReader(x.getRequestBody(), StandardCharsets.UTF_8)));
                JsonArray sent = prompt.get().getAsJsonArray("messages");
                if (str(sent.get(sent.size()-1).getAsJsonObject(),"content","").endsWith("Simulate a full context.")) {
                    x.sendResponseHeaders(413,-1);
                    return;
                }
                x.getResponseHeaders().set("Content-Type", "text/event-stream");
                x.sendResponseHeaders(200, 0);
                try {
                    release.await(6, TimeUnit.SECONDS);
                    if (prompt.get().toString().contains("Cancel this reply.")) {
                        stalled.countDown();
                        unblock.await(6, TimeUnit.SECONDS);
                    }
                }
                catch (InterruptedException ex) { Thread.currentThread().interrupt(); }
                String response = "data: {\"choices\":[{\"delta\":{\"reasoning_content\":\"thinking\"}}]}\n\n"
                        + "data: {\"choices\":[{\"delta\":{\"content\":\"A simple reply\"}}]}\n\n"
                        + "data: {\"choices\":[],\"usage\":{\"completion_tokens\":3}}\n\n"
                        + "data: [DONE]\n\n";
                x.getResponseBody().write(response.getBytes(StandardCharsets.UTF_8));
            } finally { x.close(); }
        });
        fake.start();
        return fake;
    }
    public static void main(String[] args) throws Exception {
        historyTests();
        Path root = Files.createTempDirectory("oracle-chats-test-");
        HttpServer fake = fixture();
        String previous = System.setProperty("oracle.backend", "http://127.0.0.1:" + fake.getAddress().getPort());
        String chat;
        try {
            try (Oracle app = new Oracle(root, 0)) {
                app.start();
                base = app.url() + "api/chats";
                chat = "/" + str(post("","systemPrompt","Reply clearly."), "id", "");
                JsonObject current=call("GET",chat,null).getAsJsonObject();
                JsonObject saved=post(chat+"/details","expected",str(current,"updatedAt",""),"title","Draft","starred",true);
                verify(bool(saved,"starred",false) && str(saved,"title","").equals("Draft"),"Chat details");
                verify(str(call("GET",chat,null).getAsJsonObject(),"systemPrompt","").equals("Reply clearly."),"Preserve chat instructions");
                post(chat+"/details","title","","starred",false);
                verify(num(post(chat+"/history"),"total",-1)==0,"Empty history");
                verify(num(post(chat+"/watch","recent",true).getAsJsonObject("record"),"offset",-1)==0,"Native chat page");
                JsonObject view=post(chat+"/watch");
                verify(view.has("record") && bool(post(chat+"/watch","view",str(view,"view","")),"idle",false),"Idle chat poll");
                String send = chat + "/send";
                JsonObject first = post(send, "content", "How many pine trees?", "effort", "low");
                JsonObject activeView=post(chat+"/watch","view",str(view,"view",""));
                verify(activeView.has("record"),"First stream poll");
                JsonObject tail=post(chat+"/watch","view",str(activeView,"view",""));
                verify(tail.has("tail") && !tail.has("record"),"Streaming poll returned full chat");
                post(chat+"/queue", "content","More detail.");
                HttpURLConnection stream = open(chat + "/stream");
                try (BufferedReader in = new BufferedReader(new InputStreamReader(stream.getInputStream(), StandardCharsets.UTF_8))) {
                    boolean done = false, snapshot = false, delta = false;
                    String line;
                    while ((line = in.readLine()) != null) {
                        if (!line.startsWith("data: ")) continue;
                        JsonObject event = parse(new StringReader(line.substring(6)));
                        String type = str(event, "type", "");
                        if ("snapshot".equals(type)) { snapshot = true; release.countDown(); }
                        if ("delta".equals(type)) delta = true;
                        if ("done".equals(type)) done = event.has("next");
                    }
                    verify(snapshot && delta && done, "Missing chat stream event or queue handoff.");
                } finally { stream.disconnect(); }
                JsonArray msgs = complete(chat);
                verify(msgs.size()==4, "Queue did not drain.");
                verify(str(msgs.get(1).getAsJsonObject(), "content", "").equals("A simple reply"), "Incorrect text.");
                verify(!prompt.get().toString().contains("reasoning_content"), "Sent internal reasoning.");
                verify(call("GET","/search?q=pine+tre", null).getAsJsonArray().size()==1, "Prefix search failed.");
                JsonArray matches=post("/search","q","pine tre").getAsJsonArray("matches");
                verify(matches.size()==1 && matches.get(0).getAsJsonObject().has("snippet"),"Full text POST search");
                String reply = str(first, "assistantId", "");
                post(chat+"/regenerate","messageId",reply);
                msgs = complete(chat);
                JsonObject replacement = msgs.get(1).getAsJsonObject();
                verify(msgs.size()==2 && num(replacement,"versionCount",0)==2, "Retry did not create a branch.");
                String path = chat + "/messages/" + str(replacement,"id","");
                post(path + "/version","version",0);
                verify(complete(chat).size()==4, "Older branch lost later turns.");
                call("PUT", chat+"/messages/"+reply+"/reaction",obj("value","down","reasons",new String[]{"Too long"}));
                post(chat+"/messages/"+str(msgs.get(0).getAsJsonObject(),"id","")+"/edit", "content","Rephrase.");
                msgs = complete(chat);
                verify(msgs.size()==2, "Edit did not branch.");
                call("DELETE",chat+"/messages/"+str(msgs.get(0).getAsJsonObject(),"id",""),obj());
                verify(complete(chat).size()==4, "Deleting the edit did not restore the branch.");
                post(send,"content","/remind 1h Drink water");
                verify(complete(chat).size()==6, "Reminder did not succeed.");
            }
            try (Oracle app = new Oracle(root, 0)) {
                app.start();
                base = app.url()+"api/chats";
                verify(complete(chat).size()==6, "History did not survive a restart.");
                post(chat+"/send","content","Simulate a full context.");
                verify(str(complete(chat).get(7).getAsJsonObject(),"error","").contains("context size"),
                        "Rejected long message needs an actionable error.");
                post(chat+"/send","content","Cancel this reply.");
                verify(stalled.await(3, TimeUnit.SECONDS), "The model never received the cancellation test.");
                try (InputStream in = new URL(app.url()+"api/jobs").openConnection(Proxy.NO_PROXY).getInputStream()) {
                    JsonArray jobs = parse(new InputStreamReader(in,StandardCharsets.UTF_8)).getAsJsonArray("jobs");
                    verify(jobs.size()==1 && jobs.get(0).getAsJsonObject().has("modelName")
                            && !jobs.toString().contains(chat.substring(1)) && !jobs.toString().contains("Cancel this reply.")
                            && !jobs.toString().contains("pine trees"), "The monitor should report anonymous model activity.");
                }
                post(chat+"/queue","content","Hold this.");
                post(chat+"/stop");
                unblock.countDown();
                JsonObject stopped = call("GET",chat,null).getAsJsonObject();
                verify(!bool(stopped,"generating",true) && stopped.getAsJsonArray("queue").size()==1,
                        "Stopping a reply should leave the queue on hold.");
                call("DELETE",chat,obj());
                verify(call("GET","",null).getAsJsonArray().size()==0, "Chat still exists.");
            }
            System.out.println("Long history, images, stream, queue, cancellation, monitor privacy, search, reactions, versions, reminders and restart passed.");
        } finally {
            release.countDown();
            unblock.countDown();
            fake.stop(0);
            if (previous == null) System.clearProperty("oracle.backend");
            else System.setProperty("oracle.backend", previous);
            Path temp = Paths.get(System.getProperty("java.io.tmpdir")).toRealPath();
            if (root.toRealPath().getParent().equals(temp) && root.getFileName().toString().startsWith("oracle-chats-test-")) {
                Path[] paths;
                try (java.util.stream.Stream<Path> files = Files.walk(root)) {
                    paths = files.sorted(java.util.Comparator.reverseOrder()).toArray(Path[]::new);
                }
                for (Path path : paths) Files.deleteIfExists(path);
            }
        }
    }
}
