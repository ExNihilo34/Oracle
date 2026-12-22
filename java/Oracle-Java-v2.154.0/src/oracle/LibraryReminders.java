package oracle;

import com.google.gson.*;
import java.io.IOException;
import java.nio.file.Path;
import java.time.*;
import java.time.format.DateTimeParseException;
import java.util.*;
import static oracle.Library.*;
import static oracle.Util.*;

/** Driven by Oracle's regular status refresh and by reminder reads. No additional scheduler or network calls. */
final class LibraryReminders {
    private final Path file;
    private JsonArray entries;
    private JsonObject saved;
    private long version = 1;
    LibraryReminders(Path file) throws IOException {
        this.file = file;
        try {
            saved = loadRecord(file, null);
            entries = saved == null ? new JsonArray() : records(saved, "entries");
            for (JsonElement e : entries) {
                JsonObject item = e.getAsJsonObject();
                if (field(item, "message").isEmpty() ||
                        !Arrays.asList("waiting", "shown").contains(field(item, "state"))) throw new IOException();
                Instant.parse(field(item, "at"));
                if (!waiting(item)) Instant.parse(field(item, "shownAt"));
            }
        } catch (IOException | RuntimeException invalid) {
            entries = null;
            System.err.println("Reminders could not be opened. The original file has been preserved.");
        }
    }

    private void requireAvailable() {
        if (entries == null) throw new Problem(503, "Your reminders file needs repair. Oracle has preserved it.");
    }
    private void commit(JsonArray changed) throws IOException {
        unchanged(file, saved);
        JsonObject data = obj("entries", changed);
        save(file, data);
        saved = data;
        entries = changed;
        version++;
    }
    private static boolean waiting(JsonObject item) { return "waiting".equals(field(item, "state")); }

    JsonObject add(String message, Instant when, String chatId, String title, boolean enabled) throws IOException {
        requireAvailable();
        checkText(message);
        if (!enabled) throw new Problem(409, "Reminders are switched off in Settings.");
        Instant now = Instant.now();
        if (!when.isAfter(now)) throw new Problem(400, "Choose a time in the future.");
        if (when.isAfter(now.plus(Duration.ofDays(732)))) throw new Problem(400, "Choose a time within two years.");
        message = line(message, 301);
        if (message.isEmpty() || message.length() > 300) throw new Problem(400, "Enter a reminder of up to 300 characters.");
        if (!chatId.isEmpty() && !chatId.matches("[0-9a-f]{8,32}")) throw new Problem(400, "Choose a valid chat.");
        int count = 0;
        for (JsonElement e : entries) if (waiting(e.getAsJsonObject())) count++;
        if (count >= 100) throw new Problem(409, "You already have 100 reminders waiting.");
        JsonObject item = obj("message", message, "id", id(), "at", when.toString(), "chatId", chatId,
                              "chatTitle", line(title, 200), "state", "waiting");
        JsonArray changed = entries.deepCopy();
        changed.add(item);
        commit(changed);
        return item;
    }

    /** Delivery is idempotent by reminder id, including a crash between the two file saves. */
    private void update(Chats chats) throws IOException {
        if (entries.size() == 0) return;
        Instant now = Instant.now();
        JsonArray changed = new JsonArray();
        int shown = 0;
        boolean modified = false;
        for (JsonElement e : entries) {
            JsonObject item = e.getAsJsonObject();
            Instant due = Instant.parse(field(item, "at"));
            if (waiting(item) && !due.isAfter(now)) {
                item = item.deepCopy();
                item.addProperty("state", "shown");
                item.addProperty("shownAt", now.toString());
                item.addProperty("late", due.plusSeconds(300).isBefore(now));
                item.addProperty("seen", false);
                modified = true;
            }
            if (!waiting(item)) {
                if (Instant.parse(field(item, "shownAt")).isBefore(now.minus(Duration.ofDays(7)))) {
                    modified = true;
                    continue;
                }
                if (chats != null && !field(item, "chatId").isEmpty() && !bool(item, "posted", false)) {
                    try {
                        chats.reminder(field(item, "chatId"), field(item, "id"), field(item, "message"));
                        item = item.deepCopy();
                        item.addProperty("posted", true);
                        modified = true;
                    } catch (Problem busy) {
                        if (busy.code != 409) throw busy;
                    } catch (IOException unavailable) {
                        // Keep the in-app notice visible. Try the chat again on the next refresh.
                    }
                }
                shown++;
            }
            changed.add(item);
        }
        if (shown > 50) {
            JsonArray keep = new JsonArray(), history = new JsonArray();
            for (JsonElement e : changed) {
                if (waiting(e.getAsJsonObject())) keep.add(e);
                else history.add(e);
            }
            JsonArray recent = sorted(history, date("shownAt").reversed());
            for (int i = 0; i < 50; i++) keep.add(recent.get(i));
            changed = keep;
            modified = true;
        }
        if (modified) commit(changed);
    }

    JsonObject status(Chats chats) {
        if (entries == null) return obj("version", version, "unseen", 0, "available", false);
        boolean available = true;
        try { update(chats); }
        catch (IOException | Problem unavailable) { available = false; }
        int unseen = 0;
        for (JsonElement e : entries) {
            JsonObject item = e.getAsJsonObject();
            if (!waiting(item) && !bool(item, "seen", false)) unseen++;
        }
        return obj("version", version, "unseen", unseen, "available", available);
    }

    Result route(String[] p, String method, JsonObject body, boolean enabled, Chats chats) throws IOException {
        requireAvailable();
        update(chats);
        if (p.length == 1 && method.equals("GET")) {
            JsonArray waiting = new JsonArray(), shown = new JsonArray();
            for (JsonElement e : entries) {
                JsonObject item = e.getAsJsonObject().deepCopy();
                item.remove("posted");
                if (waiting(item)) waiting.add(item);
                else shown.add(item);
            }
            return new Result(200, obj("enabled", enabled, "version", version, "waiting", sorted(waiting, date("at")),
                    "shown", sorted(shown, date("shownAt").reversed())));
        }
        if (p.length == 1 && method.equals("POST")) {
            Instant when;
            try { when = Instant.parse(input(body, "at", "")); }
            catch (DateTimeParseException bad) { throw new Problem(400, "Choose a valid date and time."); }
            // A standalone reminder must not let an API caller append text to an arbitrary chat.
            return new Result(201, add(input(body, "message", ""), when, "", "", enabled));
        }
        if (p.length < 2) throw unknown();
        JsonArray changed = entries.deepCopy();
        JsonObject item = find(changed, p[1], "That reminder isn't in the list any more.");
        if (p.length == 2 && method.equals("DELETE")) changed.remove(item);
        else if (p.length == 3 && p[2].equals("seen") && method.equals("POST")) {
            if (waiting(item)) throw new Problem(409, "This reminder hasn't been shown yet.");
            item.addProperty("seen", true);
        } else throw unknown();
        commit(changed);
        return ok();
    }
}
