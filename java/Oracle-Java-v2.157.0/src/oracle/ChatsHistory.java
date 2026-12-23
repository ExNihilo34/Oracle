package oracle;

import com.google.gson.*;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.regex.*;

import static oracle.Util.*;

/** Pure chat operations. Only the visible branch of a chat goes to the model and browser. */
final class ChatsHistory {
    private static final String[] REASONS = {"Not true", "Didn't do what I asked", "Too long", "Too short",
            "Should have searched the web", "Hard to follow", "Other"};
    static String[] feedbackReasons(){return REASONS.clone();}
    private static final Pattern WORD = Pattern.compile("[\\p{L}\\p{N}]+");
    private static final DateTimeFormatter CLOCK = DateTimeFormatter
            .ofPattern("EEEE, d MMMM yyyy, h:mm a", Locale.ENGLISH).withZone(ZoneId.systemDefault());

    private ChatsHistory() {}

    /** Before llama.cpp has loaded the model, prefer its configured window to the auto default. */
    static int contextSize(JsonObject model) {
        int n = num(model, "contextSize", 0);
        if (n <= 0) n = num(model, "contextSetting", 0);
        return n > 0 ? n : 8192;
    }

    static String value(JsonObject o, String k) { return str(o, k, ""); }
    static JsonArray items(JsonObject o, String k) {
        return o.has(k) && o.get(k).isJsonArray() ? o.getAsJsonArray(k) : new JsonArray();
    }
    static String clip(String text, int n) {
        if (text.length() <= n) return text;
        if (n > 0 && Character.isHighSurrogate(text.charAt(n-1))) n--;
        return text.substring(0, n);
    }
    static String title(String content) {
        for (String line : content.split("\\R", 128)) {
            line = line.trim().replaceFirst("^[#>\\s]+", "").replaceAll("\\s+", " ");
            if (line.isEmpty() || line.startsWith("```") || line.startsWith("~~~")) continue;
            if (line.length() <= 60) return line;
            int space = line.lastIndexOf(' ', 59);
            return clip(line, space < 20 ? 59 : space) + "…";
        }
        return "New chat";
    }

    static JsonObject summary(JsonObject chat) {
        JsonArray messages = items(chat, "messages");
        String preview = "";
        for (int i = messages.size()-1; i >= 0 && preview.isEmpty(); i--)
            preview = clip(value(messages.get(i).getAsJsonObject(), "content").trim(), 160).replaceAll("\\s+", " ");
        JsonObject result = obj("id", value(chat, "id"), "title", value(chat, "title"),
                "updatedAt", value(chat, "updatedAt"), "starred", bool(chat, "starred", false),"archived",bool(chat,"archived",false),
                "messages", messages.size(), "preview", preview, "generating", false);
        if (chat.has("projectId")) result.add("projectId", chat.get("projectId"));
        return result;
    }

    static int findItem(JsonArray a, String id, String role) {
        for (int i = a.size() - 1; i >= 0; --i) {
            JsonObject item = a.get(i).getAsJsonObject();
            if ((id.isEmpty() || id.equals(value(item, "id"))) &&
                    (role.isEmpty() || role.equals(value(item, "role")))) return i;
        }
        throw new Problem(404, "That message is no longer available.");
    }

    static JsonObject light(JsonObject message) {
        JsonObject out = new JsonObject();
        for (Map.Entry<String, JsonElement> field : message.entrySet()) {
            String name = field.getKey();
            if (!name.equals("alts") && !name.equals("alt")) out.add(name, field.getValue());
        }
        if (message.has("alts")) {
            out.addProperty("version", num(message, "alt", 0));
            out.addProperty("versionCount", items(message, "alts").size());
        }
        return out;
    }

    /** Newest matching visible turns. Exclude hidden branches, filenames, summaries, prompts and reasoning. */
    static JsonObject findText(JsonObject chat,String term){
        if(term.isEmpty() || term.length()>200)throw new Problem(400,"Enter a phrase up to 200 characters.");
        Pattern needle=Pattern.compile(term,Pattern.LITERAL|Pattern.CASE_INSENSITIVE|Pattern.UNICODE_CASE);
        JsonArray rows=items(chat,"messages"),hits=new JsonArray();
        boolean more=false;
        for(int i=rows.size()-1;i>=0;i--){
            JsonObject row=rows.get(i).getAsJsonObject();
            String role=value(row,"role"),id=value(row,"id");
            if(!("user".equals(role) || "assistant".equals(role)) || id.isEmpty())continue;
            if(!needle.matcher(value(row,"content")).find())continue;
            if(hits.size()>=1000){more=true;break;}
            hits.add(id);
        }
        return obj("matches",hits,"more",more,"updatedAt",value(chat,"updatedAt"));
    }
    static final int PAGE=150;
    /** Slice the active branch only. Count pages backwards so adding earlier pages never overlaps the latest. */
    static JsonObject window(JsonObject chat,boolean generating,JsonObject request){
        JsonArray all=items(chat,"messages");
        int total=all.size(),page=num(request,"page",0);
        String anchor=value(request,"anchor");
        if(!anchor.isEmpty())page=(total-1-findItem(all,anchor,""))/PAGE;
        if(page<0 || page>Math.max(0,(total-1)/PAGE))throw new Problem(404,"That conversation page is unavailable.");
        if(request.has("expected") && !value(request,"expected").equals(value(chat,"updatedAt")))
            throw new Problem(409,"The conversation changed. Return to the latest messages.");
        int end=total-page*PAGE,start=Math.max(0,end-PAGE);
        JsonArray rows=new JsonArray();
        for(int i=start;i<end;i++)rows.add(light(all.get(i).getAsJsonObject()));
        JsonObject out=obj("messages",rows,"page",page,"offset",start,"total",total,"generating",generating);
        for(String name:new String[]{"id","updatedAt","title","projectId","archived","starred","tools","effort"})
            if(chat.has(name))out.add(name,chat.get(name));
        return out;
    }

    static JsonObject visible(JsonObject chat, boolean generating) {
        JsonObject out = new JsonObject();
        for (Map.Entry<String, JsonElement> field : chat.entrySet())
            if (!"messages".equals(field.getKey())) out.add(field.getKey(), field.getValue());
        JsonArray messages = new JsonArray();
        for (JsonElement e : items(chat, "messages")) messages.add(light(e.getAsJsonObject()));
        out.add("messages", messages);
        out.addProperty("generating", generating);
        return out;
    }

    // Each alternative holds its entire continuation. The selected slot is null to avoid
    // duplicating the continuation already shown in chat.messages.
    private static JsonArray takeBranches(JsonArray msgs, int index) {
        JsonObject head = msgs.get(index).getAsJsonObject();
        JsonArray branches = items(head, "alts");
        int selected = num(head, "alt", 0);
        head.remove("alts");
        head.remove("alt");
        JsonArray tail = new JsonArray();
        for (int i = index; i < msgs.size(); ++i) tail.add(msgs.get(i));
        while (msgs.size() > index) msgs.remove(msgs.size()-1);
        if (branches.size() == 0) branches.add(tail);
        else branches.set(selected, tail);
        return branches;
    }
    private static void show(JsonArray msgs, JsonArray branches, int next) {
        JsonArray tail = branches.get(next).getAsJsonArray();
        if (branches.size() > 1) {
            branches.set(next, JsonNull.INSTANCE);
            JsonObject head = tail.get(0).getAsJsonObject();
            head.add("alts", branches);
            head.addProperty("alt", next);
        }
        msgs.addAll(tail);
    }
    private static void guardDepth(JsonArray branches, int depth) {
        if (depth > 16) throw new Problem(409, "This chat has many nested edits. Start a new chat to continue.");
        for (JsonElement branch : branches) {
            if (!branch.isJsonArray()) continue;
            for (JsonElement item : branch.getAsJsonArray()) {
                JsonObject m = item.getAsJsonObject();
                if (m.has("alts")) guardDepth(items(m, "alts"), depth+1);
            }
        }
    }
    static void fork(JsonArray msgs, int index, JsonObject replacement) {
        JsonArray branches = takeBranches(msgs, index);
        if (branches.size() >= 10) branches.remove(0);
        guardDepth(branches, 1);
        JsonArray tail = new JsonArray();
        tail.add(replacement);
        branches.add(tail);
        show(msgs, branches, branches.size()-1);
    }
    static void version(JsonArray msgs, int index, int which) {
        JsonArray branches = takeBranches(msgs, index);
        if (which < 0 || which >= branches.size()) throw new Problem(404, "That version is no longer available.");
        show(msgs, branches, which);
    }
    static void removeMessage(JsonArray msgs, int index) {
        JsonObject message = msgs.get(index).getAsJsonObject();
        if (message.has("alts")) {
            int which = num(message, "alt", 0);
            JsonArray branches = takeBranches(msgs, index);
            branches.remove(which);
            show(msgs, branches, Math.max(0, which - 1));
        } else {
            msgs.remove(index);
            if (value(message, "role").equals("user")) {
                while (index < msgs.size() && value(msgs.get(index).getAsJsonObject(), "role").equals("assistant"))
                    msgs.remove(index);
            }
        }
    }

    static void reaction(JsonObject m, JsonObject input) {
        if (!"assistant".equals(value(m, "role")) || m.has("reminder"))
            throw new Problem(400, "Only replies from the model can be rated.");
        if (bool(m, "pending", false)) throw new Problem(409, "Wait until Oracle finishes this reply.");
        if (!input.has("value") || input.get("value").isJsonNull()) { m.remove("reaction"); return; }
        String vote = value(input, "value");
        if (!vote.equals("up") && !vote.equals("down")) throw new Problem(400, "Choose thumbs up or thumbs down.");
        JsonObject r = obj("value", vote, "at", now());
        String note = clip(value(input, "note").trim(), 500);
        if (!note.isEmpty()) r.addProperty("note", note);
        if (vote.equals("down")) {
            JsonArray reasons = new JsonArray();
            for (String reason : REASONS)
                if (items(input, "reasons").contains(new JsonPrimitive(reason))) reasons.add(reason);
            if (reasons.size() > 0) r.add("reasons", reasons);
        }
        m.add("reaction", r);
    }

    /** Receives chats newest first. Match complete words plus a partially typed final word. */
    static final class Search {
        final Set<String> terms = new HashSet<>();
        final String partial;
        final SortedMap<Integer, List<JsonObject>> hits = new TreeMap<>(Collections.reverseOrder());
        Search(String query) {
            if (query.length() > 200) throw new Problem(400, "Search with up to 200 characters.");
            Matcher m = WORD.matcher(query.toLowerCase(Locale.ROOT));
            String prefix = "";
            while (m.find()) {
                terms.add(m.group());
                if (m.hitEnd() || m.end() == query.length()) prefix = m.group();
            }
            partial = prefix;
        }
        void consider(JsonObject chat, JsonObject summary) {
            int best = 0;
            JsonObject hit = null;
            JsonArray msgs = items(chat, "messages");
            for (int i = msgs.size()-1; i >= -1 && best < terms.size(); --i) {
                boolean inTitle = i == -1;
                JsonObject item = inTitle ? chat : msgs.get(i).getAsJsonObject();
                String text = value(item, inTitle ? "title" : "content");
                Matcher m = WORD.matcher(text);
                Set<String> seen = new HashSet<>();
                int at = -1;
                while (m.find() && seen.size() < terms.size()) {
                    String word = m.group().toLowerCase(Locale.ROOT);
                    if (terms.contains(word)) seen.add(word);
                    if (!partial.isEmpty() && word.startsWith(partial)) seen.add(partial);
                    if (at < 0 && !seen.isEmpty()) at = m.start();
                }
                if (seen.size() <= best || seen.size() * 2 < terms.size()) continue;
                best = seen.size();
                int start = Math.max(0, at-65);
                if (start > 0 && Character.isLowSurrogate(text.charAt(start))) --start;
                String snippet = inTitle ? value(summary, "preview")
                        : (start > 0 ? "…" : "") + clip(text.substring(start, Math.min(start+181,text.length())), 180)
                                .replaceAll("\\s+", " ").trim();
                hit = obj("chatId", value(chat, "id"), "title", value(chat, "title"),
                        "updatedAt", value(chat, "updatedAt"), "messageId", inTitle ? "" : value(item, "id"),
                        "createdAt", value(item, "createdAt"), "role", value(item, "role"),
                        "inTitle", inTitle, "snippet", snippet);
            }
            if (hit != null) {
                List<JsonObject> bucket = hits.computeIfAbsent(best, k -> new ArrayList<>());
                if (bucket.size()<40) bucket.add(hit);
            }
        }
        boolean full() { return hits.containsKey(terms.size()) && hits.get(terms.size()).size() >= 40; }
        JsonArray results() {
            JsonArray result = new JsonArray();
            for (Map.Entry<Integer, List<JsonObject>> e : hits.entrySet()) {
                for (JsonObject hit : e.getValue()) {
                    if (result.size() == 40) return result;
                    result.add(hit);
                }
                if (e.getKey() == terms.size()) break;
            }
            return result;
        }
    }

    // These estimates are for selecting older turns only. A model's tokenizer and vision
    // encoder can differ, so the model always gets the complete newest message to evaluate.
    private static final int PICTURE_TOKENS = 1100;
    private static final String OMITTED = "[Earlier pictures omitted.]";
    private static final class Part {
        final String role, text;
        final JsonArray pictures;
        final int tokens;
        boolean include;
        Part(String role, String text, JsonArray pictures, boolean newest) {
            this.role = role;
            this.text = text;
            this.pictures = pictures;
            include = newest;
            tokens = LibraryFiles.estimate(text) + 8 +
                    (newest ? pictures.size()*PICTURE_TOKENS : pictures.size()>0 ? LibraryFiles.estimate(OMITTED) : 0);
        }
    }

    // A stopped reply can have no text, leaving two user messages in a row. Reminders can
    // likewise follow replies. Merge adjacent messages linearly for alternating-role templates.
    private static void appendTurns(JsonArray out, List<Part> reversed) {
        int i = reversed.size()-1;
        while (i >= 0) {
            String role = reversed.get(i).role;
            StringJoiner text = new StringJoiner("\n\n");
            JsonArray pictures = new JsonArray();
            while (i >= 0 && role.equals(reversed.get(i).role)) {
                Part p = reversed.get(i--);
                if (!p.text.isEmpty()) text.add(p.text);
                if (p.include) pictures.addAll(p.pictures);
                else if (p.pictures.size()>0) text.add(OMITTED);
            }
            if (pictures.size()==0) out.add(obj("role", role, "content", text.toString()));
            else {
                JsonArray parts = new JsonArray();
                if (text.length()>0) parts.add(obj("type","text","text",text.toString()));
                for (JsonElement image : pictures) parts.add(obj("type","image_url","image_url",obj("url",image)));
                out.add(obj("role",role,"content",parts));
            }
        }
    }

    /** Build one system message, the newest user turn, and as much recent conversation as fits.
     * Never send hidden reasoning, failed empty replies or alternate versions. */
    static JsonObject request(JsonObject chat, JsonObject settings, String context, JsonObject model,
                              boolean artifacts, int modelPromptTokens) {
        StringJoiner system = new StringJoiner("\n\n");
        if (bool(settings, "personalityOn", true)) {
            String persona = value(settings, "personality").trim();
            if (persona.isEmpty()) persona = value(settings, "personalityDefault").trim();
            String name = value(settings, "userName").trim();
            if (!persona.isEmpty()) system.add(persona.replace("{name}", name.isEmpty() ? "the user" : name));
        }
        if (!value(chat, "systemPrompt").isEmpty()) system.add(value(chat, "systemPrompt"));
        if (artifacts && bool(settings, "artifacts", true)) system.add("For a reusable document or code file, use one line Artifact: <title>, "
                + "followed by a fenced code block labeled with its language. Repeat the same title to update it.");
        if (context != null && !context.isEmpty()) system.add(context);
        JsonArray history = items(chat, "messages");
        int newest = history.size()-2; // last entry is the reply placeholder
        if (newest < 0 || !"user".equals(value(history.get(newest).getAsJsonObject(), "role")))
            throw new Problem(400, "Send a message before asking Oracle to reply.");
        if (bool(history.get(newest).getAsJsonObject(), "spoken", false))
            system.add("Answer conversationally in a few spoken sentences.");
        if (newest > 0) {
            JsonObject previous = history.get(newest-1).getAsJsonObject();
            if (previous.has("reaction") && previous.get("reaction").isJsonObject()) {
                JsonObject vote = previous.getAsJsonObject("reaction");
                system.add("The user rated your previous answer thumbs " + value(vote, "value")
                        + ". Reasons: " + items(vote, "reasons") + ". Feedback: " + value(vote, "note"));
            }
        }
        String instructions = system.toString();
        int size = contextSize(model);
        int reserve = Math.min(size/4, Math.min(4096, Math.max(1024, size/5)));
        int budget = size - reserve - LibraryFiles.estimate(instructions) - modelPromptTokens - 16;
        boolean tellTime = bool(settings, "tellTime", true);
        List<Part> selected = new ArrayList<>();
        for (int i = newest; i >= 0; --i) {
            JsonObject m = history.get(i).getAsJsonObject();
            String role = value(m, "role");
            boolean user = "user".equals(role);
            if ((!user && !"assistant".equals(role)) || bool(m, "pending", false)) continue;
            String text = value(m, "content");
            JsonArray pictures = user ? items(m, "images") : new JsonArray();
            if (text.trim().isEmpty() && pictures.size()==0) continue;
            // Every three characters cost at least one estimated token. Avoid copying or
            // timestamping a very large previous message that cannot fit.
            if (i != newest && text.length()/3 > budget) break;
            if (user && tellTime && m.has("createdAt")) {
                try { text = "[" + CLOCK.format(Instant.parse(value(m, "createdAt"))) + "]\n" + text; }
                catch (DateTimeException ignored) { /* Older chats can omit a timestamp. */ }
            }
            Part part = new Part(role, text, pictures, i == newest);
            if (i != newest && part.tokens > budget) break;
            selected.add(part);
            budget -= part.tokens;
            if (budget <= 0) break;
        }
        // If the oldest question did not fit, discard its orphan reply too.
        while (!selected.isEmpty() && !"user".equals(selected.get(selected.size()-1).role))
            budget += selected.remove(selected.size()-1).tokens;
        if (selected.isEmpty()) throw new Problem(400, "Write a message or attach a picture.");
        // Put earlier pictures back, newest first, only when there is room beyond the text.
        if (bool(model, "vision", false)) {
            int remaining = 8 - selected.get(0).pictures.size();
            for (int i=1; i<selected.size() && remaining>0 && budget>=PICTURE_TOKENS; i++) {
                Part p = selected.get(i);
                int n = p.pictures.size();
                if (n==0 || n>remaining || n*PICTURE_TOKENS>budget) continue;
                p.include = true;
                remaining -= n;
                budget -= n*PICTURE_TOKENS;
            }
        }
        JsonArray outbound = new JsonArray();
        if (!instructions.isEmpty()) outbound.add(obj("role","system","content",instructions));
        appendTurns(outbound, selected);
        return obj("model", value(model, "id"), "messages", outbound, "stream", true,
                "oracle_effort", str(chat, "effort", "auto"), "stream_options", obj("include_usage", true));
    }
}
