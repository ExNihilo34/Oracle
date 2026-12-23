package oracle;

import com.google.gson.*;
import java.io.IOException;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Supplier;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import static oracle.Util.*;
import static oracle.ChatsHistory.*;

/**
 * One file per chat, with only the summaries and active replies held in memory.
 * Transactions on chats and projects share the Library monitor. Never send HTTP bytes or
 * wait on the model while holding it. A disconnected browser does not cancel generation.
 */
final class Chats implements AutoCloseable {
    private final Path dir;
    private final Engine engine;
    private final Library library;
    private final Supplier<JsonObject> settings;
    volatile Artifacts artifacts;
    private final Map<String, JsonObject> index = new HashMap<>();
    // Guarded by library. An edit invalidates the entire desktop view, even within one millisecond.
    private final Map<String,Long> viewRevision=new HashMap<>();
    private long nextView;
    private final Map<String, Job> running = new HashMap<>();
    private final ThreadPoolExecutor worker = new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS,
            new LinkedBlockingQueue<>(), r -> {
                Thread t = new Thread(r, "Oracle chat generation");
                t.setDaemon(true);
                return t;
            });
    private boolean closed;
    private static final String BUSY = "Wait until Oracle finishes this reply, or stop it first.";
    static final Pattern CREDENTIAL = Pattern.compile(
            "(?im)-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|\\bBearer\\s+[\\w.\\-+/]{16,}"
            + "|\\b(?:sk-|ghp_|github_pat_)[\\w-]{20,}|^\\h*(?:[\\w-]+[_-])?(?:api[_-]?key|password|access[_-]?token)\\h*[:=]\\h*\\S{6,}");
    private static final Pattern REMIND = Pattern.compile("(?is)^/remind\\s+([1-9][0-9]{0,7})([smhd])\\s+(.+)$");

    Chats(Path data, Engine engine, Library library, Supplier<JsonObject> settings) throws IOException {
        this.engine = engine;
        this.library = library;
        if (engine != null) library.model = () -> {
            JsonObject selected = engine.status().getAsJsonObject("model");
            selected.addProperty("contextSize", contextSize(selected));
            return selected;
        };
        this.settings = settings;
        dir = Files.createDirectories(data.resolve("chats"));
        if (Files.isSymbolicLink(dir)) throw new IOException("Choose a regular Oracle chat folder.");
        try (DirectoryStream<Path> files = Files.newDirectoryStream(dir, "*.json")) {
            for (Path file : files) {
                String name = file.getFileName().toString();
                if (!name.matches("[a-f0-9]{8,32}\\.json") || !Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) continue;
                String id = name.substring(0, name.length()-5);
                try {
                    JsonObject chat = disk(id);
                    boolean changed = false;
                    for (JsonElement e : items(chat, "messages")) {
                        JsonObject m = e.getAsJsonObject();
                        if (bool(m, "pending", false)) {
                            m.remove("pending");
                            m.addProperty("error", "Oracle closed before the reply finished. Choose Retry to try again.");
                            changed = true;
                        }
                    }
                    if (changed) commit(chat);
                    else index.put(id, summary(chat));
                } catch (IOException | RuntimeException ex) {
                    // Leave damaged records untouched. Other chats must still open.
                    System.err.println("Oracle could not open one chat file. The file was left in place.");
                }
            }
        }
    }

    private static Problem missing() { return new Problem(404, "That chat is no longer available."); }
    private Path path(String id) {
        if (!id.matches("[a-f0-9]{8,32}")) throw missing();
        Path file = dir.resolve(id + ".json");
        if (Files.isSymbolicLink(file)) throw missing();
        return file;
    }
    private JsonObject disk(String id) throws IOException {
        JsonObject chat = read(path(id), new JsonObject());
        if (!id.equals(value(chat, "id")) || !chat.has("messages") || !chat.get("messages").isJsonArray())
            throw new IOException("Could not read this chat.");
        try { Instant.parse(value(chat, "updatedAt")); }
        catch (java.time.DateTimeException ex) { throw new IOException("Invalid chat date.", ex); }
        if (!chat.has("queue")) chat.add("queue", new JsonArray());
        return chat;
    }
    private static JsonObject last(JsonObject chat) {
        JsonArray a = items(chat, "messages");
        return a.size() == 0 ? null : a.get(a.size()-1).getAsJsonObject();
    }
    private JsonObject load(String id) throws IOException {
        if (!index.containsKey(id)) throw missing();
        Job job = running.get(id);
        if (job == null) return disk(id);
        JsonObject copy = job.chat.deepCopy();
        job.fill(last(copy));
        return copy;
    }
    private void commit(JsonObject chat) throws IOException {
        String id = value(chat, "id");
        chat.addProperty("updatedAt", now());
        save(path(id), chat);
        index.put(id, summary(chat));
        viewRevision.put(id,++nextView);
        Job job = running.get(id);
        if (job != null) job.chat = chat;
    }
    private void delete(String id) throws IOException {
        Files.deleteIfExists(path(id));
        index.remove(id);viewRevision.remove(id);
        revision.incrementAndGet();
        Job job = running.remove(id);
        if (job != null) {
            job.cancel();
            job.publish(obj("type", "error", "messageId", job.messageId, "error", "Chat deleted."));
        }
        if (artifacts != null) artifacts.deleted(id);
    }
    JsonArray active() {
        synchronized (library) {
            JsonArray ids = new JsonArray();
            for (String id : running.keySet()) ids.add(id);
            return ids;
        }
    }
    /** The machine monitor needs timings and model details only, never chat metadata. */
    JsonArray monitorJobs() {
        synchronized (library) {
            JsonArray jobs = new JsonArray();
            long now = System.nanoTime();
            for (Job job : running.values()) {
                JsonObject reply = last(job.chat);
                boolean waiting = job.started == 0;
                long elapsed = now - (waiting ? job.enqueued : job.started);
                JsonObject row = obj("model", value(reply,"modelId"), "modelName", value(reply,"modelName"),
                        "state", waiting ? "waiting" : "writing", "seconds", TimeUnit.NANOSECONDS.toSeconds(elapsed),
                        "phase", job.thinking.length()+job.answer.length() == 0 ? "reading" : "writing");
                if (!waiting && elapsed > 0 && job.completionTokens > 0)
                    row.addProperty("tokensPerSecond", job.completionTokens * 1e9 / elapsed);
                jobs.add(row);
            }
            return jobs;
        }
    }
    JsonArray summaries() {
        synchronized (library) {
            List<JsonObject> sorted = new ArrayList<>(index.values());
            sorted.sort(Comparator.comparing((JsonObject o) -> Instant.parse(value(o, "updatedAt"))).reversed());
            JsonArray out = new JsonArray();
            for (JsonObject item : sorted) {
                JsonObject copy = item.deepCopy();
                copy.addProperty("generating", running.containsKey(value(item, "id")));
                out.add(copy);
            }
            return out;
        }
    }
    JsonArray feedback() {
        synchronized (library) {
            JsonArray out = new JsonArray();
            for (JsonElement e : summaries()) {
                if (out.size() >= 400) break;
                JsonObject item = e.getAsJsonObject();
                JsonArray ratings = new JsonArray();
                try {
                    for (JsonElement m : items(load(value(item, "id")), "messages")) {
                        JsonObject message = light(m.getAsJsonObject());
                        JsonObject rating = new JsonObject();
                        for (String key : Arrays.asList("role","modelId","modelName","versionCount","reaction","createdAt"))
                            if (message.has(key)) rating.add(key, message.get(key));
                        ratings.add(rating);
                    }
                } catch (IOException ex) { continue; }
                item.remove("preview");
                item.add("messages", ratings);
                out.add(item);
            }
            return out;
        }
    }
    void removeProject(String projectId, boolean deleteChats) throws IOException {
        synchronized (library) {
            if (projectId.isEmpty()) throw new Problem(400, "Choose a project first.");
            List<String> matches = new ArrayList<>();
            for (JsonObject c : index.values()) {
                if (!projectId.equals(value(c, "projectId"))) continue;
                String id = value(c, "id");
                if (running.containsKey(id)) throw new Problem(409, BUSY);
                matches.add(id);
            }
            for (String id : matches) {
                if (deleteChats) delete(id);
                else {
                    JsonObject c = load(id);
                    c.remove("projectId");
                    commit(c);
                }
            }
        }
    }
    void reminder(String chatId, String reminderId, String text) throws IOException {
        synchronized (library) {
            if (!index.containsKey(chatId)) return;
            if (running.containsKey(chatId)) throw new Problem(409, BUSY);
            JsonObject c = load(chatId);
            JsonArray msgs = items(c, "messages");
            for (JsonElement e : msgs)
                if (reminderId.equals(value(e.getAsJsonObject(), "reminder"))) return;
            msgs.add(obj("id", id(), "role", "assistant", "content", "**Reminder:** " + text,
                    "createdAt", now(), "reminder", reminderId));
            commit(c);
        }
    }

    private static String checked(JsonObject input, String key, int limit) {
        if (input.has(key) && (!input.get(key).isJsonPrimitive() || !input.getAsJsonPrimitive(key).isString()))
            throw new Problem(400, "Please enter text for " + key + ".");
        String v = value(input, key);
        if (v.length() > limit) throw new Problem(413, "Please shorten the " + key + " to " + limit + " characters.");
        if (CREDENTIAL.matcher(v).find()) throw new Problem(400, "Remove credentials before sharing this text with Oracle.");
        return v;
    }
    private static void options(JsonObject chat, JsonObject input) {
        if (!value(input,"force").isEmpty() && !"web_search".equals(value(input,"force")))
            throw new Problem(400,"Unsupported tool.");
        if(input.has("searchWeb")){
            if(!input.get("searchWeb").isJsonPrimitive()||!input.getAsJsonPrimitive("searchWeb").isBoolean())
                throw new Problem(400,"Select web search on or off.");
            chat.add("tools",obj("web",bool(input,"searchWeb",false)));
        }
        if (!"off".equals(str(input, "council", "off")))
            throw new Problem(409, "Open Council in the desktop sidebar.");
        if (input.has("effort")) {
            String level = value(input, "effort");
            if (!Arrays.asList("auto","off","low","medium","high").contains(level))
                throw new Problem(400, "Choose Auto, Off, Low, Medium or High for thinking.");
            if (level.equals("auto")) chat.remove("effort");
            else chat.addProperty("effort", level);
        }
    }
    private void patch(JsonObject c, JsonObject in) throws IOException {
        options(c, in);
        if (in.has("title")) c.addProperty("title", checked(in,"title",500).trim());
        if (in.has("systemPrompt")) {
            c.addProperty("systemPrompt", checked(in,"systemPrompt",200000));
            c.addProperty("systemPromptBy", "pc");
        }
        if(in.has("archived")){
            if(!in.get("archived").isJsonPrimitive() || !in.get("archived").getAsJsonPrimitive().isBoolean())
                throw new Problem(400,"Choose true or false for archived.");
            c.addProperty("archived",bool(in,"archived",false));
        }
        if (in.has("starred")) {
            if (!in.get("starred").isJsonPrimitive() || !in.getAsJsonPrimitive("starred").isBoolean())
                throw new Problem(400, "Choose true or false for starred.");
            c.addProperty("starred", bool(in, "starred", false));
        }
        if (in.has("projectId")) {
            String project = checked(in, "projectId", 32);
            if (running.containsKey(value(c, "id")) && !value(c, "projectId").equals(project))
                throw new Problem(409, BUSY);
            if (project.isEmpty()) c.remove("projectId");
            else if (!project.matches("[a-f0-9]{8,32}") || !library.exists(project))
                throw new Problem(404, "That project is no longer available.");
            else c.addProperty("projectId", project);
        }
        if (in.has("tools")) {
            if (!in.get("tools").isJsonObject()) throw new Problem(400, "Check the tools setting.");
            JsonObject tools = in.getAsJsonObject("tools");
            if(bool(tools,"screen",false))throw new Problem(409,"Use Screen on the local desktop.");
            c.add("tools",obj("web",bool(tools,"web",bool(settings.get(),"webSearchDefault",true))));
        }
        if (items(in, "folders").size() > 0)
            throw new Problem(409, "Working in folders is unavailable in this release.");
        commit(c);
    }

    private static JsonArray pictures(JsonObject in) {
        if (in.has("images") && !in.get("images").isJsonArray()) throw new Problem(400, "Send a list of pictures.");
        JsonArray images = items(in, "images");
        if (images.size() > 8) throw new Problem(413, "Attach up to eight pictures per message.");
        for (JsonElement image : images) {
            String url = image.isJsonPrimitive() ? image.getAsString() : "";
            int cut = url.indexOf(',');
            if (url.length() > 8 * 1024 * 1024) throw new Problem(413, "Please use a smaller picture.");
            if (cut > 0 && cut < 32) {
                String prefix = url.substring(0, cut);
                try {
                    byte[] b = Base64.getDecoder().decode(url.substring(cut + 1));
                    if (b.length >= 8 && (
                            (prefix.equals("data:image/png;base64") && b[0] == -119 && b[1] == 'P' && b[2] == 'N'
                                    && b[3] == 'G' && b[4] == 13 && b[5] == 10 && b[6] == 26 && b[7] == 10)
                            || (prefix.equals("data:image/jpeg;base64") && b[0] == -1 && b[1] == -40 && b[2] == -1)
                            || (prefix.equals("data:image/gif;base64") && b[0] == 'G' && b[1] == 'I' && b[2] == 'F'
                                    && b[3] == '8' && (b[4] == '7' || b[4] == '9') && b[5] == 'a'))) continue;
                } catch (IllegalArgumentException ignored) { /* Invalid base64. */ }
            }
            throw new Problem(400, "Please attach a valid PNG, JPEG or GIF picture.");
        }
        return images;
    }
    private static JsonObject user(JsonObject in, JsonArray images) {
        String text = checked(in,"content",2000000);
        if (text.trim().isEmpty() && images.size() == 0) throw new Problem(400, "Write a message or attach a picture.");
        JsonObject item = obj("id", id(), "role", "user", "createdAt", now(), "content", text,
                "images", images, "via", "pc");
        if (bool(in, "spoken", false)) item.addProperty("spoken", true);
        return item;
    }

    // An explicit chat command, so a model cannot schedule a reminder through its output.
    private JsonObject remind(JsonObject chat, JsonObject in) throws IOException {
        JsonObject message = user(in, pictures(in));
        Matcher m = REMIND.matcher(value(message, "content").trim());
        if (!m.matches() || items(message, "images").size() != 0)
            throw new Problem(400, "For a reminder, type /remind 15m Check the oven. Use s, m, h or d.");
        long seconds = Long.parseLong(m.group(1));
        String unit = m.group(2).toLowerCase(Locale.ROOT);
        seconds *= unit.equals("d") ? 86400L : unit.equals("h") ? 3600L : unit.equals("m") ? 60L : 1L;
        String text = m.group(3).trim();
        if (value(chat, "title").isEmpty()) chat.addProperty("title", title(text));
        JsonObject reminder = library.remind(text, Instant.now().plusSeconds(seconds),
                value(chat, "id"), value(chat, "title"));
        JsonObject confirmation = obj("id", id(), "role", "assistant", "createdAt", now(),
                "content", "Reminder set for " + m.group(1) + unit + " from now. Keep Oracle open to see it on time.",
                "reminder", "ack-" + value(reminder, "id"));
        items(chat, "messages").add(message);
        items(chat, "messages").add(confirmation);
        try { commit(chat); }
        catch (IOException e) {
            throw new Problem(500, "The reminder was saved, but the chat could not be saved. Check free disk space.");
        }
        return obj("message", message, "assistantId", confirmation.get("id"));
    }

    /** Build and save the complete transaction before exposing the in-progress reply. */
    private JsonObject start(JsonObject chat, JsonObject in, String action, String target) throws IOException {
        String chatId = value(chat, "id");
        if (running.containsKey(chatId)) throw new Problem(409, BUSY);
        if (closed || running.size() >= 8) throw new Problem(503, "Oracle is busy. Try again shortly.");
        options(chat, in);
        if ("send".equals(action)) {
            String content = value(in, "content").trim();
            if (content.regionMatches(true, 0, "/remind", 0, 7)
                    && (content.length() == 7 || Character.isWhitespace(content.charAt(7)))) return remind(chat, in);
        }
        JsonObject model = engine.status().getAsJsonObject("model");
        if (model == null || value(model, "id").isEmpty()) throw new Problem(409, "Select a local model first.");
        JsonArray msgs = items(chat, "messages");
        JsonObject result = new JsonObject();
        JsonObject reply = obj("id", id(), "role", "assistant", "content", "", "reasoning", "",
                "createdAt", now(), "pending", true, "modelId", value(model, "id"), "modelName", value(model, "name"));
        if (chat.has("effort")) reply.add("effort", chat.get("effort"));
        if ("regenerate".equals(action)) {
            int at = msgs.size();
            if (!target.isEmpty()) {
                at = findItem(msgs, target, "assistant");
                if (msgs.get(at).getAsJsonObject().has("reminder")) throw new Problem(400, "You cannot retry a reminder.");
            }
            while (at > 0 && "assistant".equals(value(msgs.get(at-1).getAsJsonObject(), "role"))) --at;
            if (at == 0) throw new Problem(400, "Send a message first.");
            if (at < msgs.size()) fork(msgs, at, reply);
            else msgs.add(reply);
        } else {
            JsonObject message;
            if ("edit".equals(action)) {
                int at = findItem(msgs, target, "user");
                message = user(in, items(msgs.get(at).getAsJsonObject(), "images"));
                fork(msgs, at, message);
            } else {
                message = user(in, pictures(in));
                msgs.add(message);
            }
            if (value(chat, "title").isEmpty()) chat.addProperty("title", title(value(message, "content")));
            msgs.add(reply);
            result.add("message", light(message));
        }
        result.add("assistantId", reply.get("id"));
        JsonObject latest = msgs.get(msgs.size()-2).getAsJsonObject();
        JsonArray fileSources = new JsonArray();
        String context = library.context(value(chat, "projectId"), value(latest, "content"),
                contextSize(model), fileSources);
        if (fileSources.size() > 0) reply.add("sources", fileSources);
        JsonObject preferences = settings.get();
        boolean keepArtifacts = artifacts != null && bool(preferences, "artifacts", true);
        JsonObject body = request(chat, preferences, context, model, keepArtifacts,
                engine.modelPromptTokens(value(model,"id")));
        commit(chat);
        Job job = new Job(chat, body, keepArtifacts);
        boolean search=bool(preferences,"webSearch",true) && ("web_search".equals(value(in,"force")) ||
                chat.has("tools") && bool(chat.getAsJsonObject("tools"),"web",false));
        if(search){
            job.query=items(latest,"images").size()>0 || !value(chat,"projectId").isEmpty() ||
                    bool(in,"spoken",false) ? "" : WebSearch.query(value(latest,"content"));
            if(in.has("expectedSearch") && !job.query.equals(value(in,"expectedSearch")))job.query="";
            reply.addProperty("webStatus",job.query.isEmpty()?"Local reply · search skipped":"Searching the web…");
            job.webModel=model;job.webContext=context;job.webSettings=preferences;
        }
        running.put(chatId, job);
        worker.execute(job);
        return result;
    }

    private JsonObject queued(JsonObject c, String method, String[] p, JsonObject in) throws IOException {
        String id = value(c, "id");
        JsonArray q = items(c, "queue");
        Job job = running.get(id);
        if (p.length == 2 && method.equals("POST")) {
            if (job == null && q.size() == 0)
                return obj("queue", q, "sent", start(c, in, "send", ""));
            if (q.size() >= 10) throw new Problem(409, "You can line up to 10 messages.");
            options(new JsonObject(), in);
            JsonObject item = user(in, pictures(in));
            item.remove("role");
            if (in.has("effort")) item.add("effort", in.get("effort"));
            if(in.has("searchWeb"))item.add("searchWeb",in.get("searchWeb"));
            q.add(item);
        } else if (p.length >= 3) {
            int at;
            try { at = findItem(q, p[2], ""); }
            catch (Problem e) {
                if (p.length == 3 && method.equals("DELETE")) return obj("queue", q);
                throw e;
            }
            JsonObject item = q.get(at).getAsJsonObject();
            if (p.length == 4 && p[3].equals("send") && method.equals("POST")) {
                if (job != null) {
                    stop(job);
                    c = load(id);
                    q = items(c, "queue");
                }
                q.remove(at);
                return start(c, item, "send", "");
            }
            if (p.length == 3 && method.equals("DELETE")) q.remove(at);
            else if (p.length == 3 && method.equals("PATCH"))
                item.add("content", user(in, items(item, "images")).get("content"));
            else throw missing();
        } else throw missing();
        commit(c);
        if (job != null) job.publish(obj("type", "queue", "queue", q));
        return obj("queue", q);
    }

    private JsonObject dispatch(String method, String[] p, JsonObject in) throws IOException {
        if (closed) throw new Problem(503, "Oracle is shutting down.");
        if (p.length == 0 && method.equals("POST")) {
            JsonObject c = obj("id", id(), "title", "", "createdAt", now(), "starred", false,
                    "systemPrompt", "", "messages", new JsonArray(), "queue", new JsonArray());
            patch(c, in);
            return visible(c, false);
        }
        if (p.length == 0) throw new Problem(405, "Choose a chat first.");
        String id = p[0];
        if (!index.containsKey(id)) throw missing();
        Job job = running.get(id);
        if(p.length==2 && p[1].equals("history") && method.equals("POST")){
            if(job!=null)throw new Problem(409,"Wait until the reply finishes to view earlier messages.");
            return window(disk(id),false,in);
        }
        if(p.length==2 && p[1].equals("watch") && method.equals("POST")){
            String stamp=id+"/"+viewRevision.getOrDefault(id,0L)+"/"+(job==null?"idle":job.messageId);
            if(stamp.equals(value(in,"view"))){
                if(job==null)return obj("idle",true);
                JsonObject tail=light(last(job.chat));job.fill(tail);
                return obj("tail",tail);
            }
            JsonObject source=job==null?disk(id):job.chat;
            JsonObject record=bool(in,"recent",false)?window(source,job!=null,new JsonObject()):visible(source,job!=null);
            if(job!=null)job.fill(last(record));
            return obj("view",stamp,"record",record);
        }
        // Read, delete and stop do not need a mutable copy of every hidden edit branch.
        if (p.length == 1 && method.equals("DELETE")) { delete(id); return obj("ok", true); }
        if (p.length == 1 && method.equals("GET")) {
            if (job == null) return visible(disk(id), false);
            JsonObject snapshot = visible(job.chat, true);
            job.fill(last(snapshot));
            return snapshot;
        }
        if (p.length == 2 && method.equals("POST") && p[1].equals("stop")) {
            if (job != null) stop(job);
            return obj("ok", true);
        }
        JsonObject c = load(id);
        if (p.length == 1) {
            if (method.equals("PATCH")) patch(c, in);
            else throw new Problem(405, "Unsupported chat action.");
            return visible(c, job != null);
        }
        if (p.length == 2 && method.equals("POST")) {
            if (p[1].equals("details")) {
                if(in.has("expected") && !value(in,"expected").equals(value(c,"updatedAt")))
                    throw new Problem(409,"This chat changed while you were editing it. Open chat details again.");
                patch(c,in);return summary(c);
            }
            if (p[1].equals("send") || p[1].equals("regenerate"))
                return start(c, in, p[1], value(in, "messageId"));
        }
        if (p[1].equals("queue")) return queued(c, method, p, in);
        if (p[1].equals("messages") && p.length >= 3) {
            JsonArray msgs = items(c, "messages");
            int index = findItem(msgs, p[2], "");
            if (p.length == 4 && method.equals("PUT") && p[3].equals("reaction")) {
                if(in.has("expected") && !value(in,"expected").equals(value(c,"updatedAt")))
                    throw new Problem(409,"The chat changed. Review the reply before rating it.");
                JsonObject message = msgs.get(index).getAsJsonObject();
                checked(in, "note", 10000);
                reaction(message, in);
                commit(c);
                return obj("message", light(message));
            }
            if (job != null) throw new Problem(409, BUSY);
            if (p.length == 3 && method.equals("DELETE")) removeMessage(msgs, index);
            else if (p.length == 4 && method.equals("POST") && p[3].equals("edit")) {
                if(in.has("expected") && !value(c,"updatedAt").equals(value(in,"expected")))
                    throw new Problem(409,"The chat changed. Copy this edit and reopen the message.");
                return start(c, in, "edit", p[2]);
            }
            else if (p.length == 4 && method.equals("POST") && p[3].equals("version")) {
                if(in.has("expected") && !value(c,"updatedAt").equals(value(in,"expected")))
                    throw new Problem(409,"This chat changed. Choose your version again.");
                version(msgs, index, num(in, "version", -1));
            }
            else throw missing();
            commit(c);
            return visible(c, false);
        }
        throw missing();
    }
    private synchronized JsonArray search(String query) throws IOException {
        Search s = new Search(query);
        if (!s.terms.isEmpty()) for (JsonElement e : summaries()) {
            JsonObject summary = e.getAsJsonObject();
            String id = value(summary, "id");
            JsonObject chat;
            synchronized (library) {
                if (!index.containsKey(id)) continue;
                chat = load(id);
            }
            s.consider(chat, summary);
            if (s.full()) break;
        }
        return s.results();
    }
    boolean handle(Request r) throws Exception {
        String base = "/api/chats";
        if (!r.path.equals(base) && !r.path.startsWith(base + "/")) return false;
        String[] p = r.path.equals(base) ? new String[0] : r.path.substring(base.length()+1).split("/", -1);
        for (String component : p) if (component.isEmpty()) throw missing();
        if ("GET".equals(r.method)) {
            if (p.length == 0) {
                JsonArray result=summaries();
                if("1".equals(r.query("projects")))for(JsonElement element:result){
                    JsonObject row=element.getAsJsonObject();
                    if(row.has("projectId"))row.addProperty("projectName",library.projectName(value(row,"projectId")));
                }
                r.json(result);return true;
            }
            if (p.length == 1 && p[0].equals("search")) { r.json(search(r.query("q"))); return true; }
            if (p.length == 2 && p[1].equals("stream")) { stream(r, p[0]); return true; }
        }
        JsonObject in = r.method.equals("GET") || r.method.equals("DELETE") ? new JsonObject() : r.body();
        if("POST".equals(r.method) && p.length==1 && "search".equals(p[0])){
            r.json(obj("matches",search(checked(in,"q",200))));return true;
        }
        if("POST".equals(r.method) && p.length==2 && "find".equals(p[1])){
            String term=checked(in,"q",200).trim();
            JsonObject source;
            synchronized(library){
                if(!index.containsKey(p[0]))throw missing();
                if(running.containsKey(p[0]))throw new Problem(409,"Wait for this reply to finish.");
                source=disk(p[0]);
            }
            if(in.has("expected") && !value(in,"expected").equals(value(source,"updatedAt")))
                throw new Problem(409,"This chat changed. Try searching again.");
            r.json(findText(source,term));return true;
        }
        JsonObject result;
        synchronized (library) { result = dispatch(r.method, p, in); }
        r.json(p.length == 0 ? 201 : 200, result);
        return true;
    }

    /** One bounded mailbox per listener. If the browser falls behind, replace missed deltas
     * with a fresh snapshot. Never let a stalled HTTP connection block the model. */
    private void stream(Request r, String id) throws Exception {
        Job job;
        BlockingQueue<JsonObject> events = new ArrayBlockingQueue<>(64);
        synchronized (library) {
            job = running.get(id);
            if (job == null) {
                JsonObject c = load(id);
                JsonObject last = last(c);
                JsonObject event = obj("type", "idle", "queue", items(c, "queue"));
                if (last != null && "assistant".equals(value(last, "role"))) event.add("message", light(last));
                events.add(event);
            } else {
                events.add(job.snapshot());
                job.listeners.add(events);
            }
        }
        try {
            r.sse();
            for (;;) {
                JsonObject event = events.poll(15, TimeUnit.SECONDS);
                if (event == null) { r.ping(); continue; }
                String type = value(event, "type");
                r.event(type, event);
                if (terminal(type)) break;
            }
        } finally {
            if (job != null) synchronized (library) { job.listeners.remove(events); }
        }
    }
    private static boolean terminal(String type) {
        return type.equals("idle") || type.equals("done") || type.equals("error");
    }

    private final class Job implements Runnable {
        final AtomicBoolean cancelled = new AtomicBoolean(false);
        final List<BlockingQueue<JsonObject>> listeners = new ArrayList<>();
        final String chatId, messageId;
        JsonObject body,webModel,webSettings;
        String query="",webContext="";
        final long enqueued = System.nanoTime();
        final boolean keepArtifacts;
        final StringBuilder answer = new StringBuilder(), thinking = new StringBuilder();
        JsonObject chat;
        long started, checkpoint, thinkingStarted, thinkingEnded;
        int promptTokens, completionTokens;
        boolean truncated;

        Job(JsonObject chat, JsonObject body, boolean keepArtifacts) {
            this.chat = chat;
            this.body = body;
            this.keepArtifacts = keepArtifacts;
            chatId = value(chat, "id");
            messageId = value(last(chat), "id");
        }
        void cancel() {
            cancelled.set(true);
            worker.remove(this);
        }
        void fill(JsonObject message) {
            message.addProperty("content", answer.toString());
            message.addProperty("reasoning", thinking.toString());
        }
        JsonObject snapshot() {
            JsonObject msg = light(last(chat));
            fill(msg);
            return obj("type", "snapshot", "messageId", messageId, "message", msg, "queue", items(chat, "queue"));
        }
        void publish(JsonObject event) {
            for (BlockingQueue<JsonObject> q : listeners) {
                if (!q.offer(event)) {
                    q.clear();
                    q.offer(terminal(value(event, "type")) ? event : snapshot());
                }
            }
        }
        void chunk(JsonObject frame) {
            synchronized (library) {
                if (cancelled.get() || running.get(chatId) != this) return;
                if (frame.has("error")) throw new Problem(502, "The local model stopped while answering. Try a shorter message.");
                if (frame.has("usage") && frame.get("usage").isJsonObject()) {
                    JsonObject usage = frame.getAsJsonObject("usage");
                    promptTokens = num(usage, "prompt_tokens", promptTokens);
                    completionTokens = num(usage, "completion_tokens", completionTokens);
                }
                JsonArray choices = items(frame, "choices");
                if (choices.size() == 0) return;
                JsonObject choice = choices.get(0).getAsJsonObject();
                if ("length".equals(value(choice, "finish_reason"))) truncated = true;
                JsonElement part = choice.has("delta") ? choice.get("delta") : choice.get("message");
                if (part == null || !part.isJsonObject()) return;
                JsonObject delta = part.getAsJsonObject();
                String text = value(delta, "content");
                String reason = str(delta, "reasoning_content", value(delta, "reasoning"));
                if (text.isEmpty() && reason.isEmpty()) return;
                if (answer.length() + thinking.length() + text.length() + reason.length() > 2000000)
                    throw new Problem(413, "The reply reached Oracle's length limit.");
                long now = System.nanoTime();
                if (!reason.isEmpty() && thinkingStarted == 0) thinkingStarted = now;
                if (!text.isEmpty() && thinkingStarted != 0 && thinkingEnded == 0) thinkingEnded = now;
                answer.append(text);
                thinking.append(reason);
                publish(obj("type", "delta", "messageId", messageId, "content", text, "reasoning", reason));
                if (now - checkpoint > TimeUnit.SECONDS.toNanos(8)) {
                    checkpoint = now;
                    fill(last(chat));
                    try { commit(chat); }
                    catch (IOException e) { throw new Problem(500, "Oracle could not save this reply. Check free disk space."); }
                }
            }
        }
        @Override public void run() {
            synchronized (library) {
                if (cancelled.get() || running.get(chatId) != this) return;
                started = checkpoint = System.nanoTime();
            }
            String failure = "";
            try {
                if(!query.isEmpty()){
                    JsonArray results=WebSearch.lookup(query,0,cancelled);
                    synchronized(library){
                        if(cancelled.get()||running.get(chatId)!=this)return;
                        JsonObject message=last(chat);
                        boolean added=false;
                        while(results.size()>0){
                            try{
                                body=request(chat,webSettings,webContext+WebSearch.evidence(results),webModel,keepArtifacts,
                                        engine.modelPromptTokens(value(webModel,"id")));
                                message.add("sources",results);added=true;break;
                            }catch(Problem tooLong){results.remove(results.size()-1);}
                        }
                        message.addProperty("webStatus",added?"Web search · "+results.size()+" sources":"No usable web results · local reply");
                        if(!added)message.add("notices",GSON.toJsonTree(java.util.Collections.singletonList("No usable web results. Answering with the local model.")));
                        publish(snapshot());
                    }
                }
                if(!cancelled.get())engine.generateRouted(body,this::chunk,cancelled,helper->{
                    synchronized(library){
                        if(cancelled.get() || running.get(chatId)!=this)return;
                        JsonObject reply=last(chat);
                        if(!helper.id.equals(value(reply,"modelId"))){
                            JsonArray notes=items(reply,"notices");
                            notes.add("This PC was busy. Sent to "+helper.peer.name()+" using "+helper.inner+".");
                            reply.add("notices",notes);
                        }
                        reply.addProperty("modelId",helper.id);
                        reply.addProperty("modelName",helper.name);
                        publish(snapshot());
                    }
                });
            }
            catch (Problem problem) {
                failure = problem.getMessage();
                if ((problem.code == 400 || problem.code == 413 || problem.code == 422)
                        && failure != null && failure.startsWith("The local model declined")) {
                    JsonArray messages = items(body,"messages");
                    boolean pictures = messages.get(messages.size()-1).getAsJsonObject().get("content").isJsonArray();
                    failure = pictures
                            ? "The local model declined the message. Choose a model that accepts pictures or send fewer pictures."
                            : "The local model declined the message. Try shortening it or increasing the context size in Settings → Models.";
                }
            }
            catch (Exception problem) { failure = "Lost contact with the local model. Check its status and try again."; }
            synchronized (library) {
                if (running.get(chatId) == this) finish(this, cancelled.get() ? "Stopped" : failure);
            }
        }
        JsonObject stats() {
            long now = System.nanoTime();
            long duration = started == 0 ? 0 : TimeUnit.NANOSECONDS.toMillis(now - started);
            JsonObject stats = obj("durationMs", duration);
            if (thinkingStarted != 0) stats.addProperty("thinkingMs",
                    TimeUnit.NANOSECONDS.toMillis((thinkingEnded == 0 ? now : thinkingEnded) - thinkingStarted));
            if (promptTokens > 0) stats.addProperty("promptTokens", promptTokens);
            if (completionTokens > 0) {
                stats.addProperty("completionTokens", completionTokens);
                if (duration > 0) stats.addProperty("tokensPerSecond", completionTokens * 1000.0 / duration);
            }
            return stats;
        }
    }

    private void stop(Job job) {
        job.cancel();
        finish(job, "Stopped");
    }

    private void finish(Job job, String failure) {
        running.remove(job.chatId);
        JsonObject c = job.chat;
        JsonObject msg = last(c);
        job.fill(msg);
        msg.remove("pending");
        msg.add("stats", job.stats());
        if (failure == null) failure = "The local model could not answer.";
        if (failure.isEmpty() && job.answer.toString().trim().isEmpty()) {
            failure = job.thinking.length() > 0 ? "The model finished thinking without answering. Try less thinking."
                    : "The model returned an empty answer. Try a shorter message or another model.";
            if (job.thinking.length() > 0) msg.addProperty("retryEffort", "off");
        }
        if (!failure.isEmpty()) msg.addProperty("error", failure);
        else {
            if (job.truncated) msg.addProperty("truncated", true);
            if (job.keepArtifacts && artifacts != null) {
                try { artifacts.record(c, msg); }
                catch (RuntimeException e) {
                    msg.add("notices", GSON.toJsonTree(Collections.singletonList("Oracle could not save a separate artifact.")));
                }
            }
        }
        try { commit(c); }
        catch (IOException | RuntimeException e) {
            failure = "Oracle could not save this reply. Copy it now and check free disk space.";
            msg.addProperty("error", failure);
        }
        JsonObject event = obj("type", failure.isEmpty() ? "done" : "error", "messageId", job.messageId,
                "message", light(msg), "queue", items(c, "queue"));
        if (!failure.isEmpty()) event.addProperty("error", failure);
        else if (!closed && items(c, "queue").size() > 0) {
            // Commit the finished reply first. A failed hand-off must leave the queue intact.
            JsonObject next = c.deepCopy();
            JsonObject input = items(next, "queue").remove(0).getAsJsonObject();
            try {
                JsonObject sent = start(next, input, "send", "");
                event.add("queue", items(next, "queue"));
                event.add("next", obj("messageId", sent.getAsJsonObject("message").get("id"),
                        "assistantId", sent.get("assistantId")));
            } catch (IOException | RuntimeException e) {
                // This reply succeeded. The waiting message stays on disk for Send now.
            }
        }
        job.publish(event);
    }

    @Override public void close() {
        synchronized (library) {
            closed = true;
            for (Job job : new ArrayList<>(running.values())) stop(job);
            worker.shutdownNow();
        }
    }
}
