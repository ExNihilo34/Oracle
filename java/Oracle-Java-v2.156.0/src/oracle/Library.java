package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.Headers;
import java.io.*;
import java.net.URLEncoder;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Supplier;
import static java.nio.charset.StandardCharsets.UTF_8;
import static oracle.Util.*;

/**
 * Personal data in the Java profile. Chats shares this monitor, so changing
 * project membership cannot race project removal. Body reads, document
 * parsing and response writes happen away from the monitor.
 */
final class Library {
    private final Path root;
    private final Supplier<JsonObject> settings;
    private final Map<String,JsonObject> projects = new LinkedHashMap<>();
    private final Set<String> unreadableProjects = new HashSet<>();
    private final Set<String> unreadableNotes = new HashSet<>();
    private final AtomicBoolean uploading = new AtomicBoolean();
    private final LibraryFeedback feedback;
    private final LibraryReminders reminders;
    private final LibraryFiles files;
    private long memoryVersion = 1;
    volatile Chats chats;
    volatile Supplier<JsonObject> model = JsonObject::new;

    Library(Path data, Supplier<JsonObject> settings) throws IOException {
        this.settings = settings;
        root = Files.createDirectories(data.resolve("library"));
        if (Files.isSymbolicLink(root)) throw new IOException("Choose a regular library folder.");
        files = new LibraryFiles(root);
        feedback = new LibraryFeedback(root.resolve("lessons.json"));
        reminders = new LibraryReminders(root.resolve("reminders.json"));
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(root, "project-*.json")) {
            for (Path path : stream) {
                String name = path.getFileName().toString();
                if (!name.matches("project-[a-f0-9]{8,32}\\.json")) continue;
                String id = name.substring(8, name.length() - 5);
                try {
                    JsonObject project = loadRecord(path, null);
                    if (!id.equals(field(project, "id")) || field(project, "name").trim().isEmpty())
                        throw new IOException();
                    Instant.parse(field(project, "updatedAt"));
                    records(project, "files");
                    projects.put(id, project);
                } catch (IOException | RuntimeException invalid) {
                    unreadableProjects.add(id);
                    System.err.println("One project could not be opened. Its files have been left in place.");
                }
            }
        }
    }

    /** A missing file can represent a new profile. A damaged one is never treated as empty. */
    static JsonObject loadRecord(Path path, JsonObject initial) throws IOException {
        if (Files.isSymbolicLink(path)) throw new IOException("Use regular files in the library folder.");
        return read(path, initial);
    }
    static JsonArray records(JsonObject data, String key) throws IOException {
        if (data == null || !data.has(key) || !data.get(key).isJsonArray()) throw new IOException();
        JsonArray items = data.getAsJsonArray(key);
        Set<String> ids = new HashSet<>();
        for (JsonElement item : items) {
            if (!item.isJsonObject()) throw new IOException();
            String id = field(item.getAsJsonObject(), "id");
            if (!id.matches("[a-f0-9]{8,32}") || !ids.add(id)) throw new IOException();
        }
        return items;
    }
    static void unchanged(Path path, JsonObject expected) {
        try {
            if (Objects.equals(expected, loadRecord(path, null))) return;
        } catch (IOException | RuntimeException invalid) {
            // A failed read must not turn an edited or damaged record into a fresh one.
        }
        throw new Problem(409, "The saved data changed or could not be read. Restart Oracle before editing it.");
    }
    static String field(JsonObject o, String key) { return str(o, key, ""); }
    static String limit(String text, int max) {
        if (text.length() <= max) return text;
        return text.substring(0, max > 0 && Character.isHighSurrogate(text.charAt(max - 1)) ? max - 1 : max);
    }
    static String line(String raw, int max) {
        return limit(raw.trim().replaceAll("[\\p{Cntrl}\\s]+", " "), max);
    }
    static String input(JsonObject body, String key, String fallback) {
        if (!body.has(key)) return fallback;
        if (!body.get(key).isJsonPrimitive() || !body.getAsJsonPrimitive(key).isString())
            throw new Problem(400, "Please enter text for " + key + ".");
        String value = field(body, key);
        if (!"data".equals(key)) checkText(value);
        return value;
    }
    static void checkText(String text) {
        if (Chats.CREDENTIAL.matcher(text).find())
            throw new Problem(400, "Remove credentials before saving this material in Oracle.");
    }
    static JsonObject find(JsonArray list, String id, String missing) {
        for (JsonElement e : list) {
            JsonObject item = e.getAsJsonObject();
            if (id.equals(field(item, "id"))) return item;
        }
        throw new Problem(404, missing);
    }
    static JsonArray sorted(JsonArray source, Comparator<JsonObject> comparator) {
        List<JsonObject> list = new ArrayList<>();
        for (JsonElement element : source) list.add(element.getAsJsonObject());
        list.sort(comparator);
        JsonArray result = new JsonArray();
        list.forEach(result::add);
        return result;
    }
    static Comparator<JsonObject> date(String key) {
        return Comparator.comparing(item -> Instant.parse(field(item, key)));
    }
    static Problem unknown() { return new Problem(404, "That action isn't available."); }

    static final class Result {
        final int code;
        final Object value;
        final String filename;
        Result(int code, Object value) { this(code, value, null); }
        Result(String name, byte[] bytes) { this(200, bytes, name); }
        private Result(int code, Object value, String filename) {
            this.code = code; this.value = value; this.filename = filename;
        }
        void send(Request r) throws IOException {
            if (filename == null) {
                r.json(code, value);
                return;
            }
            Headers headers = r.exchange.getResponseHeaders();
            String fallback = filename.replaceAll("[^a-zA-Z0-9_.() -]", "_");
            String utf8 = URLEncoder.encode(filename, "UTF-8").replace("+", "%20");
            headers.set("Content-Type", "application/octet-stream");
            headers.set("Content-Disposition", "attachment; filename=\"" + fallback + "\"; filename*=UTF-8''" + utf8);
            headers.set("Content-Security-Policy", "sandbox");
            headers.set("X-Content-Type-Options", "nosniff");
            headers.set("Cache-Control", "no-store");
            byte[] content = (byte[])value;
            r.exchange.sendResponseHeaders(200, content.length);
            try (OutputStream out = r.exchange.getResponseBody()) { out.write(content); }
        }
    }
    static Result ok() { return new Result(200, obj("ok", true)); }

    boolean handle(Request r) throws Exception {
        if (!r.path.matches("/api/(projects|memory|lessons|reminders)(/.*)?")) return false;
        Result result;
        if ("POST".equals(r.method) && r.path.matches("/api/projects/[a-f0-9]{8,32}/files")) {
            String length = r.exchange.getRequestHeaders().getFirst("Content-Length");
            if (length == null) throw new Problem(411, "This upload needs a file length.");
            if (Long.parseLong(length) > 28 * 1024 * 1024) throw new Problem(413, "This file is larger than 20 MB.");
            if (!uploading.compareAndSet(false, true))
                throw new Problem(409, "Another file is being uploaded. Try again in a moment.");
            try {
                String pid = r.path.split("/")[3];
                synchronized (this) { files.check(project(pid), projects.values(), 0); }
                try (LibraryFiles.Upload upload = files.extract(r.body())) {
                    synchronized (this) {
                        JsonObject project = project(pid).deepCopy();
                        JsonObject file = files.attach(project, projects.values(), upload);
                        putProject(project);
                        upload.keep = true;
                        result = new Result(201, file);
                    }
                }
            } finally { uploading.set(false); }
        } else {
            JsonObject body = "GET".equals(r.method) || "DELETE".equals(r.method) ? new JsonObject() : r.body();
            synchronized (this) { result = route(r, body); }
        }
        result.send(r);
        return true;
    }

    private Result route(Request r, JsonObject body) throws IOException {
        String[] p = r.path.substring(5).split("/", -1);
        String method = r.method;
        JsonObject opts = settings.get();
        switch (p[0]) {
            case "memory": return memory("app", method, p, body, opts);
            case "lessons": return feedback.route(p, method, body, str(opts, "selfImprove", "ask"), chats);
            case "reminders": return reminders.route(p, method, body, bool(opts, "reminders", true), chats);
            case "projects": break;
            default: throw unknown();
        }
        if (p.length == 1) {
            if ("GET".equals(method)) return new Result(200, listProjects());
            if (!"POST".equals(method)) throw unknown();
            if (projects.size() >= 200) throw new Problem(409, "You can have up to 200 projects.");
            JsonObject project = obj("id", id(), "createdAt", now(), "starred", false, "files", new JsonArray(),
                                     "instructionsBy", "pc");
            edit(project, body);
            return new Result(201, detail(project));
        }

        if (p.length == 2 && "files".equals(p[1]) && "GET".equals(method)) {
            JsonArray index = new JsonArray();
            for (JsonObject owner : projects.values()) for (JsonElement e : owner.getAsJsonArray("files")) {
                JsonObject f=e.getAsJsonObject();
                index.add(obj("id",field(f,"id"),"name",field(f,"name"),"projectId",field(owner,"id"),
                        "project",field(owner,"name"),"addedAt",field(f,"addedAt"),"note",field(f,"note")));
            }
            return new Result(200,index);
        }
        JsonObject project = project(p[1]);
        if (p.length == 2) {
            if ("GET".equals(method)) return new Result(200, detail(project));
            if ("PATCH".equals(method)) {
                JsonObject changed = project.deepCopy();
                edit(changed, body);
                return new Result(200, detail(changed));
            }
            if (!"DELETE".equals(method)) throw unknown();
            String how = r.query("chats");
            if (!Arrays.asList("", "keep", "delete").contains(how))
                throw new Problem(400, "Choose whether to keep or delete this project's chats.");
            unchanged(projectPath(p[1]), project);
            notes(p[1]); // Never delete a damaged notes file while removing its project.
            if (chats != null) chats.removeProject(p[1], how.equals("delete"));
            Files.delete(projectPath(p[1]));
            projects.remove(p[1]);
            Files.deleteIfExists(notesPath(p[1]));
            for (JsonElement f : project.getAsJsonArray("files")) files.remove(f.getAsJsonObject());
            memoryVersion++;
            return ok();
        }
        if (p.length==3 && "details".equals(p[2]) && "POST".equals(method)) {
            JsonObject original=summary(project);
            for(String field:new String[]{"name","description","starred"}){
                if(!body.has(field) || !body.has("expected_"+field))
                    throw new Problem(400,"Reopen your project details.");
                if(!original.get(field).equals(body.get("expected_"+field)))
                    throw new Problem(409,"Project details changed elsewhere. Copy your draft and reopen the editor.");
            }
            String name=input(body,"name",""),description=input(body,"description","");
            if(name.length()>200 || description.length()>2000)
                throw new Problem(400,"Use up to 200 characters for the name and 2,000 for the description.");
            if(Chats.CREDENTIAL.matcher(name).find() || Chats.CREDENTIAL.matcher(description).find())
                throw new Problem(400,"Remove credentials to continue.");
            JsonObject changed=project.deepCopy();
            edit(changed,obj("name",name,"description",description,"starred",body.get("starred")));
            return new Result(200,summary(changed));
        }
        if (p.length==3 && "instructions".equals(p[2]) && "POST".equals(method)) {
            if(!body.has("expected") || !body.has("instructions"))throw new Problem(400,"Reopen your project instructions.");
            if(!input(body,"expected","").equals(field(project,"instructions")))
                throw new Problem(409,"Instructions changed elsewhere. Copy your draft and reopen the editor.");
            JsonObject changed=project.deepCopy();
            edit(changed,obj("instructions",input(body,"instructions","")));
            return ok();
        }
        if (p[2].equals("memory"))
            return memory(p[1], method, Arrays.copyOfRange(p, 2, p.length), body, opts);
        if (p[2].equals("files") && p.length >= 4) {
            JsonObject file = find(project.getAsJsonArray("files"), p[3], "That file isn't in the project any more.");
            if (p.length == 4 && "DELETE".equals(method)) {
                JsonObject changed = project.deepCopy();
                changed.getAsJsonArray("files").remove(file);
                putProject(changed);
                files.remove(file);
                return ok();
            }
            if (p.length == 5 && "GET".equals(method)) return files.get(r, file, p[4]);
        }
        throw unknown();
    }

    private Path projectPath(String id) { return root.resolve("project-" + id + ".json"); }
    private Path notesPath(String scope) {
        Path path = root.resolve("notes-" + scope + ".json");
        if (Files.isSymbolicLink(path)) throw new Problem(409, "Use an ordinary file for notes.");
        return path;
    }
    synchronized String projectName(String projectId){
        JsonObject project=projects.get(projectId);
        return project==null?"":field(project,"name");
    }
    synchronized boolean exists(String projectId) { return projects.containsKey(projectId); }

    private JsonObject project(String id) {
        if (unreadableProjects.contains(id))
            throw new Problem(503, "This project's index needs repair. Its files have been preserved.");
        if (!exists(id)) throw new Problem(404, "That project doesn't exist any more.");
        return projects.get(id);
    }
    private void putProject(JsonObject project) throws IOException {
        String id = field(project, "id");
        unchanged(projectPath(id), projects.get(id));
        project.addProperty("updatedAt", now());
        save(projectPath(id), project);
        projects.put(id, project);
    }
    private void edit(JsonObject project, JsonObject body) throws IOException {
        String name = line(input(body, "name", field(project, "name")), 200);
        if (name.isEmpty()) throw new Problem(400, "Give the project a name.");
        project.addProperty("name", name);
        project.addProperty("description", limit(input(body, "description", field(project, "description")), 2000));
        String instructions = input(body, "instructions", field(project, "instructions"));
        if (instructions.length() > 200000) throw new Problem(400, "Instructions can be up to 200,000 characters.");
        project.addProperty("instructions", instructions);
        if (body.has("starred")) {
            if (!body.get("starred").isJsonPrimitive() || !body.getAsJsonPrimitive("starred").isBoolean())
                throw new Problem(400, "Choose whether this project is starred.");
            project.addProperty("starred", bool(body, "starred", false));
        }
        if (body.has("folders")) throw new Problem(400, "Linked folders aren't supported in this edition.");
        putProject(project);
    }
    private JsonObject summary(JsonObject project) {
        return obj("id", field(project, "id"), "name", field(project, "name"),
                   "description", field(project, "description"), "starred", bool(project, "starred", false),
                   "updatedAt", field(project, "updatedAt"), "files", project.getAsJsonArray("files").size(), "chats", 0);
    }
    private void countChats(Map<String, JsonObject> byId) throws IOException {
        if (chats == null || byId.isEmpty()) return;
        for (JsonElement e : chats.summaries()) {
            JsonObject chat = e.getAsJsonObject();
            JsonObject row = byId.get(field(chat, "projectId"));
            if (row == null) continue;
            row.addProperty("chats", num(row, "chats", 0) + 1);
            if (chats.artifacts != null)
                row.addProperty("artifacts", num(row, "artifacts", 0) + chats.artifacts.count(field(chat, "id")));
            String updated = field(chat, "updatedAt");
            try {
                if (!updated.isEmpty() && Instant.parse(updated).isAfter(Instant.parse(field(row, "updatedAt"))))
                    row.addProperty("updatedAt", updated);
            } catch (java.time.format.DateTimeParseException invalid) { /* Keep the project's own date. */ }
        }
    }
    private JsonArray listProjects() throws IOException {
        Map<String,JsonObject> rows = new LinkedHashMap<>();
        projects.forEach((id, project) -> rows.put(id, summary(project)));
        countChats(rows);
        JsonArray list = new JsonArray();
        rows.values().forEach(list::add);
        return sorted(list, Comparator.comparing((JsonObject p) -> bool(p, "starred", false))
                                      .thenComparing(date("updatedAt")).reversed());
    }
    private int contextSize() {
        return Math.min(131072, ChatsHistory.contextSize(model.get()));
    }
    private JsonObject detail(JsonObject project) throws IOException {
        String pid = field(project, "id");
        JsonObject result = project.deepCopy();
        result.addProperty("chats", 0);
        countChats(Collections.singletonMap(pid, result));
        JsonObject active = model.get();
        JsonObject knowledge = files.knowledge(project, Math.min(131072, ChatsHistory.contextSize(active)));
        knowledge.addProperty("modelId", field(active, "id"));
        knowledge.addProperty("modelName", field(active, "name"));
        if (field(active, "id").isEmpty() || !Arrays.asList("loaded", "sleeping").contains(field(active, "state"))) {
            knowledge.remove("contextSize");
            knowledge.remove("budget");
            knowledge.remove("mode");
        }
        result.add("knowledge", knowledge);
        try { result.addProperty("memoryNotes", notes(pid).size()); }
        catch (Problem unreadable) { result.addProperty("memoryAvailable", false); }
        return result;
    }

    private JsonArray notes(String scope) throws IOException {
        try {
            JsonArray list = records(loadRecord(notesPath(scope), obj("notes", new JsonArray())), "notes");
            for (JsonElement e : list) {
                JsonObject n = e.getAsJsonObject();
                if (field(n, "name").isEmpty() || str(n, "text", null) == null) throw new IOException();
                Instant.parse(field(n, "updatedAt"));
            }
            unreadableNotes.remove(scope);
            return list;
        } catch (IOException | RuntimeException invalid) {
            if (unreadableNotes.add(scope))
                System.err.println("Some memory notes could not be opened. The original file has been preserved.");
            throw new Problem(503, "These notes need repair. Oracle has left the original file in place.");
        }
    }

    private Result memory(String scope, String method, String[] path, JsonObject body, JsonObject opts)
            throws IOException {
        JsonArray notes = notes(scope);
        if (path.length == 1) {
            if ("GET".equals(method)) {
                for (JsonElement n : notes) n.getAsJsonObject().remove("text");
                return new Result(200, obj("scope", scope, "enabled", bool(opts, "memory", true), "auto", false,
                        "notes", notes, "recent", new JsonArray()));
            }
            if (!"DELETE".equals(method)) throw unknown();
            Files.deleteIfExists(notesPath(scope));
            memoryVersion++;
            return ok();
        }
        if (path.length == 2 && path[1].equals("export") && "GET".equals(method)) {
            StringBuilder md = new StringBuilder("# Oracle memory\n");
            for (JsonElement e : notes) {
                JsonObject n = e.getAsJsonObject();
                md.append("\n## ").append(field(n, "name")).append("\n\n").append(field(n, "text")).append('\n');
            }
            return new Result("Oracle-memory-" + scope + ".md", md.toString().getBytes(UTF_8));
        }
        if (!path[1].equals("notes") || path.length > 3) throw unknown();
        boolean create = path.length == 2;
        JsonObject note;
        if (create) {
            if (!"POST".equals(method)) throw unknown();
            if (notes.size() >= 100) throw new Problem(409, "A memory can have up to 100 notes.");
            note = obj("id", id());
        } else {
            note = find(notes, path[2], "That note isn't in the memory any more.");
            if ("GET".equals(method)) return new Result(200, note);
            if ("DELETE".equals(method)) {
                notes.remove(note);
                save(notesPath(scope), obj("notes", notes));
                memoryVersion++;
                return ok();
            }
            if (!"PATCH".equals(method)) throw unknown();
        }
        String name = line(input(body, "name", field(note, "name")), 60);
        if (name.isEmpty()) throw new Problem(400, "Give the note a name.");
        for (JsonElement e : notes)
            if (e != note && name.equalsIgnoreCase(field(e.getAsJsonObject(), "name")))
                throw new Problem(409, "A note with that name already exists.");
        String raw = input(body, "text", field(note, "text"));
        if (raw.length() > 6000) throw new Problem(400, "A note can have up to 6,000 characters.");
        List<String> facts = new ArrayList<>();
        for (String fact : raw.split("\\r?\\n|\\r")) {
            String cleaned = fact.trim().replaceFirst("^[-*•]\\s+", "").trim();
            if (!cleaned.isEmpty()) facts.add("- " + cleaned);
        }
        String text = String.join("\n", facts);
        if (text.length() > 6000) throw new Problem(400, "A note can have up to 6,000 characters.");
        note.addProperty("name", name);
        note.addProperty("text", text);
        note.addProperty("description", facts.isEmpty() ? "" : limit(facts.get(0).substring(2), 160));
        note.addProperty("updatedAt", now());
        note.addProperty("chars", text.length());
        note.addProperty("facts", facts.size());
        if (create) notes.add(note);
        save(notesPath(scope), obj("notes", sorted(notes, date("updatedAt").reversed())));
        memoryVersion++;
        return new Result(create ? 201 : 200, note);
    }

    private String memoryText(String scope, int budget, Set<String> query) throws IOException {
        StringBuilder out = new StringBuilder();
        JsonArray saved;
        try { saved = notes(scope); }
        catch (Problem unreadable) { return ""; }
        JsonArray notes = sorted(saved, Comparator.comparingInt((JsonObject note) ->
                LibraryFiles.score(field(note, "name") + "\n" + field(note, "text"), query)).reversed());
        for (JsonElement e : notes) {
            JsonObject n = e.getAsJsonObject();
            if (field(n, "text").isEmpty()) continue;
            out.append('\n').append(field(n, "name")).append("\n").append(field(n, "text")).append('\n');
            if (out.length() >= budget) break;
        }
        return limit(out.toString(), budget);
    }

    String context(String projectId) { return context(projectId, ""); }
    String context(String projectId, String prompt) { return context(projectId, prompt, contextSize()); }
    String context(String projectId, String prompt, int modelContext) {
        return context(projectId, prompt, modelContext, new JsonArray());
    }
    synchronized String context(String projectId, String prompt, int modelContext, JsonArray sources) {
        try {
            JsonObject project = projects.get(projectId);
            int ctx = modelContext > 0 ? Math.min(modelContext, 131072) : contextSize();
            StringBuilder out = new StringBuilder();
            Set<String> words = LibraryFiles.terms(prompt);
            if (project != null) {
                String instructions = field(project, "instructions").trim();
                if (LibraryFiles.estimate(instructions) > ctx / 4)
                    throw new Problem(409, "Shorten this project's instructions or increase the model's context size.");
                out.append("Project: ").append(field(project, "name")).append('\n').append(instructions).append('\n');
            }
            if (bool(settings.get(), "memory", true)) {
                int room = Math.min(3000, ctx / 6);
                String app = memoryText("app", room, words);
                if (!app.isEmpty()) out.append("User's notes:").append(app);
                if (project != null) {
                    String notes = memoryText(projectId, room, words);
                    if (!notes.isEmpty()) out.append("Project notes:").append(notes);
                }
            }
            String rules = feedback.active();
            if (!rules.isEmpty()) out.append("Response preferences:\n").append(limit(rules, Math.min(4096, ctx / 3))).append('\n');
            if (project != null) out.append(files.passages(project, words, ctx, sources));
            return out.toString().trim();
        } catch (IOException e) {
            throw new Problem(500, "Oracle could not read the saved notes or project files.");
        }
    }

    synchronized JsonObject remind(String message, Instant when, String chatId, String title) throws IOException {
        return reminders.add(message, when, chatId, title, bool(settings.get(), "reminders", true));
    }
    synchronized JsonObject status() {
        return obj("memory", obj("version", memoryVersion, "learning", false, "available", unreadableNotes.isEmpty()),
                   "lessons", obj("version", feedback.version, "reviewing", false, "available", feedback.available()),
                   "reminders", reminders.status(chats));
    }
}
