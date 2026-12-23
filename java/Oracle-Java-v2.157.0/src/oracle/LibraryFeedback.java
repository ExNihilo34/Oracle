package oracle;

import com.google.gson.*;
import java.io.IOException;
import java.nio.file.Path;
import java.time.Instant;
import java.util.*;
import java.util.regex.Pattern;
import static oracle.Library.*;
import static oracle.Util.*;

/** Reviews aggregate structured ratings only. Free-form comments are never promoted to standing instructions. */
final class LibraryFeedback {
    private static final Pattern URL = Pattern.compile("(?i)\\b(?:https?://|www\\.)");
    private static final int MAX = 15;
    private static final String FULL = "Oracle follows up to 15 lessons. Pause or delete a lesson first.";
    private static final Map<String, String> RULES = new LinkedHashMap<>();
    static {
        RULES.put("Too long", "Give the main answer first and keep explanations short unless more detail is requested.");
        RULES.put("Too short", "Include the important details and a concrete example when that would help.");
        RULES.put("Hard to follow", "Use plain language and break complicated tasks into clear steps.");
        RULES.put("Not true", "Distinguish verified facts from guesses. Say when an answer is uncertain.");
        RULES.put("Didn't do what I asked", "Check each part of the request before answering, including any format the user requested.");
    }
    private final Path file;
    private JsonObject state;
    private boolean saved;
    long version = 1;
    LibraryFeedback(Path file) throws IOException {
        this.file = file;
        try {
            state = loadRecord(file, null);
            saved = state != null;
            if (!saved) state = obj("lessons", new JsonArray(), "history", new JsonArray(), "lastReview", new JsonObject());
            for (JsonElement e : records(state, "lessons")) {
                JsonObject lesson = e.getAsJsonObject();
                if (field(lesson, "text").isEmpty() ||
                        !Arrays.asList("on", "off", "proposed").contains(field(lesson, "status"))) throw new IOException();
            }
            for (JsonElement e : records(state, "history")) {
                JsonObject entry = e.getAsJsonObject();
                if (!entry.has("before") || !(entry.get("before").isJsonNull() || entry.get("before").isJsonObject()))
                    throw new IOException();
            }
            if (!state.has("lastReview") || !state.get("lastReview").isJsonObject()) throw new IOException();
            Instant.parse(str(state.getAsJsonObject("lastReview"), "at", Instant.EPOCH.toString()));
        } catch (IOException | RuntimeException invalid) {
            state = null;
            System.err.println("Lessons could not be opened. The original file has been preserved.");
        }
    }

    boolean available() { return state != null; }
    String active() {
        if (!available()) return "";
        StringBuilder out = new StringBuilder();
        for (JsonElement e : state.getAsJsonArray("lessons")) {
            JsonObject lesson = e.getAsJsonObject();
            if (field(lesson, "status").equals("on")) out.append("- ").append(field(lesson, "text")).append('\n');
        }
        return out.toString();
    }

    private static String text(String input) {
        String text = line(input, 241);
        if (text.length() < 12 || text.length() > 240 || URL.matcher(text).find())
            throw new Problem(400, "Write one rule of 12 to 240 characters without a web address.");
        return text;
    }
    private static int count(JsonArray lessons, String status) {
        int count = 0;
        for (JsonElement e : lessons) if (status.equals(field(e.getAsJsonObject(), "status"))) count++;
        return count;
    }
    private static JsonObject rule(String text, String status, String author, JsonArray from) {
        return obj("id", id(), "text", text, "status", status, "by", author, "createdAt", now(), "from", from);
    }
    private void commit(JsonObject changed) throws IOException {
        unchanged(file, saved ? state : null);
        save(file, changed);
        state = changed;
        saved = true;
        version++;
    }
    private static void change(JsonObject data, String action, JsonObject before, JsonObject after, String why) {
        JsonArray lessons = data.getAsJsonArray("lessons");
        if (before != null) lessons.remove(before);
        if (after != null) lessons.add(after);
        if (count(lessons, "on") > MAX) throw new Problem(409, FULL);
        if (count(lessons, "proposed") > 10) throw new Problem(409, "Review pending lesson suggestions first.");
        JsonObject item = after == null ? before : after;
        String lessonId = field(item, "id");
        JsonArray history = new JsonArray();
        history.add(obj("id", id(), "at", now(), "action", action, "lessonId", lessonId, "why", why,
                "text", field(item, "text"), "from", item.get("from"), "before", before, "undoable", !"undone".equals(action)));
        for (JsonElement e : data.getAsJsonArray("history")) {
            if (history.size() >= 100) break;
            JsonObject previous = e.getAsJsonObject();
            if (lessonId.equals(field(previous, "lessonId"))) previous.addProperty("undoable", false);
            history.add(previous);
        }
        data.add("history", history);
    }

    private static final class Ratings {
        final JsonArray models = new JsonArray();
        final Map<String,JsonArray> sources = new LinkedHashMap<>();
        int cases;
        Ratings(Chats chats, Instant since) {
            if (chats == null) return;
            Map<String,JsonObject> rows = new LinkedHashMap<>();
            for (JsonElement c : chats.feedback()) {
                JsonObject chat = c.getAsJsonObject();
                for (JsonElement e : chat.getAsJsonArray("messages")) {
                    JsonObject msg = e.getAsJsonObject();
                    if (!"assistant".equals(field(msg, "role"))) continue;
                    int retries = Math.max(0, num(msg, "versionCount", 1) - 1);
                    JsonObject reaction = msg.getAsJsonObject("reaction");
                    if (reaction == null && retries == 0) continue;
                    String key = field(msg, "modelId"), name = field(msg, "modelName");
                    if (name.isEmpty()) name = key.isEmpty() ? "Local model" : key;
                    JsonObject row = rows.get(key);
                    if (row == null) {
                        row = obj("id", key, "name", name, "up", 0, "down", 0, "retried", 0, "corrected", 0);
                        rows.put(key, row);
                    }
                    row.addProperty("retried", num(row, "retried", 0) + retries);
                    if (reaction == null) continue;
                    String vote = field(reaction, "value");
                    if (!vote.equals("up") && !vote.equals("down")) continue;
                    row.addProperty(vote, num(row, vote, 0) + 1);
                    String at = str(reaction, "at", field(msg, "createdAt"));
                    try {
                        if (!at.isEmpty() && !Instant.parse(at).isAfter(since)) continue;
                    } catch (java.time.format.DateTimeParseException invalid) { continue; }
                    cases++;
                    if (vote.equals("down") && reaction.has("reasons")) {
                        for (JsonElement reason : reaction.getAsJsonArray("reasons")) {
                            if (!RULES.containsKey(reason.getAsString())) continue;
                            sources.computeIfAbsent(reason.getAsString(), k -> new JsonArray())
                                    .add(obj("id", field(chat, "id"), "title", field(chat, "title")));
                        }
                    }
                }
            }
            rows.values().forEach(models::add);
        }
    }
    private void review(String mode, JsonObject data, Ratings ratings) throws IOException {
        if ("off".equals(mode)) throw new Problem(409, "Learning from feedback is switched off.");
        JsonArray lessons = data.getAsJsonArray("lessons");
        int added = 0;
        String status = "auto".equals(mode) ? "on" : "proposed";
        for (Map.Entry<String,String> rule : RULES.entrySet()) {
            JsonArray matches = ratings.sources.get(rule.getKey());
            if (matches == null || matches.size() < 2) continue;
            if (added == 3 || count(lessons, status) >= (status.equals("on") ? MAX : 10)) break;
            boolean exists = false;
            for (JsonElement e : lessons)
                if (field(e.getAsJsonObject(), "text").equalsIgnoreCase(rule.getValue())) exists = true;
            if (exists) continue;
            JsonArray from = new JsonArray();
            for (JsonElement match : matches) if (from.size() < 5 && !from.contains(match)) from.add(match);
            change(data, status.equals("on") ? "learned" : "proposed", null,
                    rule(rule.getValue(), status, "oracle", from), matches.size() + " ratings said “" + rule.getKey() + "”.");
            added++;
        }
        data.add("lastReview", obj("at", now(), "cases", ratings.cases, "learned", added, "dropped", 0,
                "summary", "Reviewed " + ratings.cases + " new ratings. " +
                        (status.equals("on") ? "Added " : "Suggested ") + added + (added == 1 ? " lesson." : " lessons.")));
        commit(data);
    }
    private Result view(String mode, Chats chats, boolean review) throws IOException {
        Instant since = Instant.parse(str(state.getAsJsonObject("lastReview"), "at", Instant.EPOCH.toString()));
        Ratings ratings = new Ratings(chats, since);
        if (review) review(mode, state.deepCopy(), ratings);
        JsonObject out = state.deepCopy();
        for (JsonElement e : out.getAsJsonArray("history")) e.getAsJsonObject().remove("before");
        out.addProperty("mode", mode);
        out.addProperty("reviewing", false);
        out.addProperty("max", MAX);
        out.add("report", obj("models", ratings.models, "tips", new JsonArray(), "trend", null));
        return new Result(review ? 202 : 200, out);
    }

    Result route(String[] p, String method, JsonObject body, String mode, Chats chats) throws IOException {
        if (!available()) throw new Problem(503, "Your lessons file needs repair. Oracle has preserved it.");
        if (p.length == 1 && method.equals("GET")) return view(mode, chats, false);
        if (p.length == 2 && p[1].equals("review") && method.equals("POST")) return view(mode, chats, true);
        JsonObject data = state.deepCopy();
        JsonArray lessons = data.getAsJsonArray("lessons");
        if (p.length == 1 && method.equals("POST")) {
            JsonObject lesson = rule(text(input(body, "text", "")), "on", "you", new JsonArray());
            change(data, "added", null, lesson, "");
            commit(data);
            return new Result(201, lesson);
        }
        if (p.length == 4 && p[1].equals("changes") && p[3].equals("undo") && method.equals("POST")) {
            JsonObject entry = find(data.getAsJsonArray("history"), p[2], "That change isn't available.");
            if (!bool(entry, "undoable", false)) throw new Problem(409, "That lesson has changed since this edit.");
            JsonObject current = null;
            for (JsonElement e : lessons)
                if (field(e.getAsJsonObject(), "id").equals(field(entry, "lessonId"))) current = e.getAsJsonObject();
            JsonObject before = entry.get("before").isJsonNull() ? null : entry.getAsJsonObject("before");
            change(data, "undone", current, before, "");
            commit(data);
            return view(mode, chats, false);
        }
        if (p.length != 2) throw unknown();
        JsonObject lesson = find(lessons, p[1], "That lesson isn't available.");
        String previous = field(lesson, "status");
        if (method.equals("DELETE")) {
            change(data, previous.equals("proposed") ? "turned down" : "deleted", lesson, null, "");
            commit(data);
            return ok();
        }
        if (!method.equals("PATCH")) throw unknown();
        JsonObject changed = lesson.deepCopy();
        String action = "edited";
        if (body.has("status")) {
            String status = input(body, "status", "");
            if (!status.equals("on") && !status.equals("off")) throw new Problem(400, "Choose on or off.");
            changed.addProperty("status", status);
            action = status.equals("off") ? "paused" : previous.equals("proposed") ? "kept" : "resumed";
        }
        if (body.has("text")) changed.addProperty("text", text(input(body, "text", "")));
        if (!changed.equals(lesson)) {
            change(data, action, lesson, changed, "");
            commit(data);
        }
        return new Result(200, changed);
    }
}
