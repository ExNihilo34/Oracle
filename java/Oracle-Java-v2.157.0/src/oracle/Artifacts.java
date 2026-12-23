package oracle;

import com.google.gson.*;
import com.google.gson.stream.JsonReader;
import com.sun.net.httpserver.Headers;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.text.Normalizer;
import java.util.*;
import java.util.regex.*;
import static oracle.Util.*;

/** Versioned documents from titled fenced blocks. Only summaries stay in memory. */
final class Artifacts {
    private static final int MAX_CHARS = 1000000, MAX_VERSIONS = 40, MAX_BLOCKS = 12;
    private static final String ID = "[a-f0-9]{8,32}";
    private static final Pattern TITLE = Pattern.compile("(?i)^[ \\t]{0,3}(?:\\*\\*|__|#{1,6}[ \\t]+)?artifact[ \\t]*:(.*)$");
    private static final Pattern ROUTE = Pattern.compile("/api/artifacts/(" + ID + ")(?:/versions(?:/([1-9][0-9]{0,8})/(view|download))?)?");
    private static final Pattern TEXT=Pattern.compile("/api/artifacts/("+ID+")/text/([1-9][0-9]{0,8})");
    private static final String MISSING = "That artifact no longer exists.";
    private static final String POLICY = "sandbox; default-src 'none'; script-src 'none'; connect-src 'none'; "
            + "frame-src 'none'; object-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; "
            + "form-action 'none'; base-uri 'none'; frame-ancestors 'self'";

    private final Path dir, chatDir;
    private final Map<String, JsonObject> index = new HashMap<>();
    volatile Chats chats;

    Artifacts(Path data) throws IOException {
        dir = Files.createDirectories(data.resolve("artifacts"));
        chatDir = data.resolve("chats");
        if (Files.isSymbolicLink(dir)) throw new IOException("Use a local artifact folder.");
        try (DirectoryStream<Path> files = Files.newDirectoryStream(dir, "*.json")) {
            for (Path file : files) {
                if (!Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) continue;
                String name = file.getFileName().toString();
                if (!name.matches(ID + "\\.json")) continue;
                String id = name.substring(0, name.length() - 5);
                try {
                    JsonObject saved = load(id);
                    index.put(id, summary(saved));
                } catch (IOException | RuntimeException ex) {
                    // Preserve damaged records for recovery and leave other documents usable.
                    System.err.println("One artifact could not be read. Its file was left in place.");
                }
            }
        }
    }

    private Path path(String id) {
        if (!id.matches(ID)) throw new Problem(404, MISSING);
        Path file = dir.resolve(id + ".json");
        if (Files.isSymbolicLink(file)) throw new Problem(404, MISSING);
        return file;
    }

    private JsonObject load(String id) throws IOException {
        JsonObject item = read(path(id), obj());
        if (!str(item, "id", "").equals(id) || !str(item, "chatId", "").matches(ID)
                || !item.has("history") || !item.get("history").isJsonArray() || item.getAsJsonArray("history").isEmpty())
            throw new Problem(404, MISSING);
        return item;
    }

    private static JsonObject summary(JsonObject data) {
        JsonObject result = obj();
        for (Map.Entry<String, JsonElement> e : data.entrySet())
            if (!"history".equals(e.getKey())) result.add(e.getKey(), e.getValue());
        return result;
    }

    private void persist(JsonObject data) throws IOException {
        String id = data.get("id").getAsString();
        save(path(id), data);
        index.put(id, summary(data));
    }

    synchronized int count(String chatId) {
        int n = 0;
        for (JsonObject item : index.values()) if (chatId.equals(str(item, "chatId", ""))) n++;
        return n;
    }

    synchronized void deleted(String chatId) throws IOException {
        for (String id : new ArrayList<>(index.keySet())) {
            if (chatId.equals(str(index.get(id), "chatId", ""))) remove(id);
        }
    }

    private void remove(String id) throws IOException {
        if (!index.containsKey(id)) throw new Problem(404, MISSING);
        Files.deleteIfExists(path(id));
        index.remove(id);
        revision.incrementAndGet();
    }

    private static String cleanTitle(String raw) {
        String value = raw.replaceAll("\\s+", " ").trim();
        String edges = "*\u0060\"“”' ";
        int start = 0, end = value.length();
        while (start < end && edges.indexOf(value.charAt(start)) >= 0) start++;
        while (start < end && edges.indexOf(value.charAt(end - 1)) >= 0) end--;
        value = value.substring(start, end);
        if (value.length() > 4 && value.startsWith("__") && value.endsWith("__")) value = value.substring(2, value.length() - 2);
        value = value.replaceAll("\\p{C}", "");
        if (value.codePointCount(0, value.length()) > 120) value = value.substring(0, value.offsetByCodePoints(0, 120));
        return value.trim().isEmpty() ? "Untitled" : value.trim();
    }

    private static String key(String title) {
        return Normalizer.normalize(title, Normalizer.Form.NFKC).toLowerCase(Locale.ROOT).replaceAll("\\s+", " ").trim();
    }

    private String matching(String chatId, String title) {
        String normalized = key(title);
        for (JsonObject row : index.values())
            if (chatId.equals(str(row, "chatId", "")) && key(str(row, "title", "")).equals(normalized))
                return row.get("id").getAsString();
        return null;
    }

    private static String kind(String lang, String content) {
        if (lang.matches("html|htm|xhtml")) return "html";
        if (lang.equals("svg")) return "svg";
        if (lang.matches("md|markdown|mdx")) return "markdown";
        if (lang.matches("|text|txt|plain|plaintext|xml")) {
            String first = content.substring(0, Math.min(400, content.length())).trim().toLowerCase(Locale.ROOT);
            if (first.startsWith("<html") || first.startsWith("<!doctype html")) return "html";
            if (first.startsWith("<svg") || (first.startsWith("<?xml") && first.contains("<svg"))) return "svg";
            if (!lang.equals("xml")) return "text";
        }
        return "code";
    }

    static final class Fence {
        final char marker;
        final int width;
        final String language;
        Fence(char marker, int width, String language) {
            this.marker = marker;
            this.width = width;
            this.language = language;
        }
        static Fence open(String line) {
            int p = 0;
            while (p < line.length() && line.charAt(p) == ' ') p++;
            if (p > 3 || p == line.length()) return null;
            char mark = line.charAt(p);
            if (mark != 96 && mark != '~') return null;
            int start = p;
            while (p < line.length() && line.charAt(p) == mark) p++;
            if (p - start < 3 || line.indexOf(96, p) != -1) return null;
            String rest = line.substring(p).trim();
            int n = 0;
            while (n < rest.length() && n < 24 && !Character.isWhitespace(rest.charAt(n))) n++;
            return new Fence(mark, p - start, rest.substring(0, n).toLowerCase(Locale.ROOT));
        }
        boolean closes(String line) {
            if (line.startsWith("    ")) return false;
            String stripped = line.trim();
            if (stripped.length() < width) return false;
            for (int i = 0; i < stripped.length(); i++) if (stripped.charAt(i) != marker) return false;
            return true;
        }
        int end(String[] lines, int start) {
            Fence inside = null;
            boolean nested = kind(language, "").equals("markdown");
            for (int i = start + 1; i < lines.length; i++) {
                if (inside != null) {
                    if (inside.closes(lines[i])) inside = null;
                } else if (closes(lines[i])) return i;
                else if (nested) {
                    Fence f = open(lines[i]);
                    if (f != null && !f.language.isEmpty()) inside = f;
                }
            }
            return lines.length;
        }
    }

    /** Match the browser parser, including fenced examples nested in Markdown documents. */
    synchronized void record(JsonObject chat, JsonObject message) {
        String text = str(message, "content", "");
        String chatId = str(chat, "id", "");
        if (!chatId.matches(ID) || !text.toLowerCase(Locale.ROOT).contains("artifact")) return;
        String[] lines = text.replace("\r\n", "\n").replace('\r', '\n').split("\n", -1);
        JsonArray refs = new JsonArray();
        int at = 0;
        boolean skipped = false;
        for (int i = 0; i < lines.length && at < MAX_BLOCKS; i++) {
            Matcher title = TITLE.matcher(lines[i]);
            if (!title.matches()) {
                Fence ordinary = Fence.open(lines[i]);
                if (ordinary != null) i = ordinary.end(lines, i);
                continue;
            }
            int start = i + 1;
            if (start < lines.length && lines[start].trim().isEmpty()) start++;
            if (start >= lines.length) break;
            Fence f = Fence.open(lines[start]);
            if (f == null) continue;
            int pos = at++;
            i = f.end(lines, start);
            if (i == lines.length && (message.has("error") || bool(message, "truncated", false))) break;
            String content = String.join("\n", Arrays.asList(lines).subList(start + 1, i));
            if (content.trim().isEmpty()) continue;
            String name = cleanTitle(title.group(1));
            if (Chats.CREDENTIAL.matcher(name).find()) { skipped = true; continue; }
            try {
                String found = matching(chatId, name);
                JsonObject item = found == null ? obj("id", id(), "title", name, "chatId", chatId,
                        "chatTitle", str(chat, "title", ""), "projectId", str(chat, "projectId", ""),
                        "createdAt", now(), "language", f.language, "history", new JsonArray()) : load(found);
                append(item, content, f.language, message);
                refs.add(obj("at", pos, "id", item.get("id"), "version", item.get("version"), "title", item.get("title"),
                        "kind", item.get("kind"), "language", item.get("language")));
            } catch (IOException | Problem e) { skipped = true; }
        }
        if (!refs.isEmpty()) message.add("artifacts", refs);
        if (skipped) {
            JsonArray notices = message.has("notices") ? message.getAsJsonArray("notices") : new JsonArray();
            notices.add("Oracle could not save a separate copy of one of these documents.");
            message.add("notices", notices);
        }
    }

    private void append(JsonObject item, String content, String lang, JsonObject message) throws IOException {
        if (content.trim().isEmpty()) throw new Problem(400, "An artifact cannot be empty.");
        if (content.length() > MAX_CHARS) throw new Problem(413, "An artifact can contain up to one million characters.");
        if (Chats.CREDENTIAL.matcher(content).find()) throw new Problem(400, "Remove credentials before saving this artifact.");
        JsonArray history = item.getAsJsonArray("history");
        if (!history.isEmpty() && content.equals(str(history.get(history.size()-1).getAsJsonObject(), "content", ""))) return;
        int version = num(item, "version", 0) + 1;
        String timestamp = now();
        JsonObject edit = obj("n", version, "content", content, "createdAt", timestamp);
        if (message == null) edit.addProperty("by", "pc");
        else {
            edit.addProperty("messageId", str(message, "id", ""));
            edit.addProperty("modelName", str(message, "modelName", ""));
        }
        history.add(edit);
        while (history.size() > MAX_VERSIONS) history.remove(0);
        if (!lang.isEmpty()) item.addProperty("language", lang);
        item.addProperty("kind", kind(str(item, "language", ""), content));
        item.addProperty("updatedAt", timestamp);
        item.addProperty("version", version);
        item.addProperty("versions", history.size());
        item.addProperty("chars", content.codePointCount(0, content.length()));
        item.addProperty("lines", 1 + content.chars().filter(c -> c == '\n').count());
        persist(item);
    }

    /** A standalone store has no in-memory chat index. Read just the title and project. */
    private JsonObject chatHeader(String id) {
        JsonObject result = obj();
        Path file = chatDir.resolve(id + ".json");
        if (Files.isSymbolicLink(chatDir) || !Files.isRegularFile(file, LinkOption.NOFOLLOW_LINKS)) return result;
        try (JsonReader reader = new JsonReader(Files.newBufferedReader(file, StandardCharsets.UTF_8))) {
            reader.beginObject();
            while (reader.hasNext()) {
                String key = reader.nextName();
                if ("title".equals(key) || "projectId".equals(key)) result.addProperty(key, reader.nextString());
                else reader.skipValue();
            }
            reader.endObject();
            result.addProperty("projectId", str(result, "projectId", ""));
            return result;
        } catch (IllegalStateException | IOException ex) { return obj(); }
    }

    private JsonObject list(String chat, String project) {
        if ((!chat.isEmpty() && !chat.matches(ID)) || (!project.isEmpty() && !project.matches(ID))) throw new Problem(404, MISSING);
        // Get chat metadata outside the artifact lock. Chat writes acquire the library lock first.
        Map<String, JsonObject> current = new HashMap<>();
        Chats source = chats;
        if (source != null) for (JsonElement entry : source.summaries()) {
            JsonObject c = entry.getAsJsonObject();
            current.put(str(c, "id", ""), c);
        }
        List<JsonObject> all = new ArrayList<>(), summaries;
        synchronized (this) { summaries = new ArrayList<>(index.values()); }
        for (JsonObject row : summaries) {
            String cid = str(row, "chatId", "");
            if (!chat.isEmpty() && !cid.equals(chat)) continue;
            JsonObject item = row.deepCopy();
            JsonObject owner = source == null ? current.computeIfAbsent(cid, this::chatHeader) : current.get(cid);
            if (owner == null) continue;
            item.addProperty("chatTitle", str(owner, "title", str(item, "chatTitle", "")));
            item.addProperty("projectId", str(owner, "projectId", source == null ? str(item, "projectId", "") : ""));
            if (chat.isEmpty() && !project.isEmpty() && !project.equals(str(item, "projectId", ""))) continue;
            all.add(item);
        }
        all.sort(Comparator.comparing((JsonObject a) -> str(a, "updatedAt", "")).reversed());
        return obj("artifacts", all);
    }

    private static String filename(JsonObject artifact) {
        String title = str(artifact, "title", "Artifact").replaceAll("[^A-Za-z0-9 _-]+", "_").trim();
        if (title.isEmpty() || title.matches("(?i)con|aux|prn|nul|com[1-9]|lpt[1-9]")) title = "Artifact";
        String lang = str(artifact, "language", "");
        String type = str(artifact, "kind", "");
        String ext = "txt";
        if (type.equals("svg") || type.equals("html")) ext = type;
        else if (type.equals("markdown")) ext = "md";
        else if (lang.matches("java|py|r|css|xml|json|swift|go|js|ts|jsx|tsx|sql|yaml|ini|toml|cpp|csv|tsv|c|rs|rb|tex|lua|kt")) ext = lang;
        else if (lang.equals("python")) ext = "py";
        else if (lang.equals("javascript")) ext = "js";
        else if (lang.equals("typescript")) ext = "ts";
        return title + "." + ext;
    }

    private static void serve(Request r, JsonObject item, int version, boolean download) throws IOException {
        String text = null;
        for (JsonElement entry : item.getAsJsonArray("history")) {
            JsonObject v = entry.getAsJsonObject();
            if (num(v, "n", 0) == version) text = str(v, "content", "");
        }
        if (text == null) throw new Problem(404, "That version is no longer available.");
        byte[] bytes = text.getBytes(StandardCharsets.UTF_8);
        Headers headers = r.exchange.getResponseHeaders();
        if (download) {
            headers.set("Content-Disposition", "attachment; filename=\"" + filename(item) + "\"");
            r.send(200, "application/octet-stream", bytes);
            return;
        }
        String type = str(item, "kind", "");
        if (!type.equals("svg") && !type.equals("html")) throw new Problem(404, "This document has no HTML preview.");
        // No scripts, forms, network connections, active embeds or origin access.
        // The browser renders Markdown itself through its escaped Markdown renderer.
        if (type.equals("svg")) {
            String page = "<!doctype html><meta charset=utf-8><style>img{max-width:100%}</style>"
                    + "<img alt=\"Drawing\" src=\"data:image/svg+xml;base64," + Base64.getEncoder().encodeToString(bytes) + "\">";
            bytes = page.getBytes(StandardCharsets.UTF_8);
        }
        headers.set("Content-Security-Policy", POLICY);
        headers.set("X-Frame-Options", "SAMEORIGIN");
        headers.set("X-DNS-Prefetch-Control", "off");
        r.send(200, "text/html; charset=utf-8", bytes);
    }

    /** A single inert text excerpt. Do not serialize the other versions or render markup. */
    private static JsonObject text(JsonObject artifact,int version,int offset,int limit){
        JsonArray edits=new JsonArray();
        String chosen=null;
        for(JsonElement entry:artifact.getAsJsonArray("history")){
            JsonObject revision=entry.getAsJsonObject();
            int n=num(revision,"n",0);
            edits.add(n);
            if(n==version)chosen=str(revision,"content","");
        }
        if(chosen==null)throw new Problem(404,"That version is no longer available. Refresh your library.");
        int count=chosen.codePointCount(0,chosen.length());
        int start=chosen.offsetByCodePoints(0,Math.min(offset,count));
        int end=chosen.offsetByCodePoints(start,Math.min(limit,Math.max(0,count-offset)));
        return obj("title",str(artifact,"title",""),"versions",edits,"version",version,
                "text",chosen.substring(start,end),"total",count,"offset",offset);
    }

    boolean handle(Request r) throws Exception {
        if (r.path.equals("/api/artifacts")) {
            if (!r.method.equals("GET")) throw new Problem(405, "Use GET to list artifacts.");
            r.json(list(r.query("chat"), r.query("project")));
            return true;
        }
        if (!r.path.startsWith("/api/artifacts/")) return false;
        Matcher excerpt=TEXT.matcher(r.path);
        if(excerpt.matches()){
            if(!"GET".equals(r.method))throw new Problem(405,"Use GET to read a version.");
            JsonObject artifact;
            synchronized(this){artifact=load(excerpt.group(1));}
            String raw=r.query("offset");
            if(!raw.isEmpty() && !raw.matches("[0-9]{1,7}"))throw new Problem(400,"Choose a valid page offset.");
            r.json(text(artifact,Integer.parseInt(excerpt.group(2)),raw.isEmpty()?0:Integer.parseInt(raw),
                    "200000".equals(r.query("limit"))?200000:20000));
            return true;
        }
        Matcher route = ROUTE.matcher(r.path);
        if (!route.matches()) throw new Problem(404, MISSING);
        String id = route.group(1);
        boolean versions = r.path.endsWith("/versions"), file = route.group(2) != null;
        JsonObject body = r.method.equals("POST") || r.method.equals("PATCH") ? r.body() : null;
        JsonObject result;
        synchronized (this) {
            if (!index.containsKey(id)) throw new Problem(404, MISSING);
            if (!versions && !file && r.method.equals("DELETE")) {
                remove(id);
                result = obj("ok", true);
            } else {
                result = load(id);
                if (versions && r.method.equals("POST")) {
                    boolean checked=body.has("expectedVersion");
                    if(checked && num(body,"expectedVersion",-1)!=num(result,"version",0))
                        throw new Problem(409,"A newer version was saved. Copy your edits, then refresh the library.");
                    append(result, str(body, "content", ""), "", null);
                    if(checked)result=summary(result);
                } else if (!versions && !file && r.method.equals("PATCH")) {
                    String raw = str(body, "title", "");
                    if (raw.trim().isEmpty() || raw.length() > 500 || Chats.CREDENTIAL.matcher(raw).find())
                        throw new Problem(400, "Choose a short title without private credentials.");
                    String title = cleanTitle(raw);
                    String other = matching(str(result, "chatId", ""), title);
                    if (other != null && !other.equals(id)) throw new Problem(409, "Another artifact in this chat already has that title.");
                    result.addProperty("title", title);
                    result.addProperty("updatedAt", now());
                    persist(result);
                } else if (versions || !r.method.equals("GET")) throw new Problem(405, "Unsupported artifact action.");
            }
        }
        if (file) serve(r, result, Integer.parseInt(route.group(2)), route.group(3).equals("download"));
        else r.json(versions ? 201 : 200, result);
        return true;
    }
}
