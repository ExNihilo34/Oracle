package oracle;

import com.google.gson.*;
import com.google.gson.stream.JsonReader;
import com.google.gson.stream.JsonToken;
import java.io.*;
import java.math.BigDecimal;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;

/** Shared JSON conventions and crash-safe storage. No user data is written to the log. */
final class Util {
    static final Gson GSON = new GsonBuilder().disableHtmlEscaping().serializeNulls().create();
    static final AtomicLong revision = new AtomicLong(System.currentTimeMillis());
    private Util() {}

    static String id() { return UUID.randomUUID().toString().replace("-", "").substring(0,16); }
    static String now() { return Instant.now().toString(); }

    static JsonObject obj(Object... values) {
        if (values.length % 2 != 0) throw new IllegalArgumentException("Expected name and value pairs.");
        JsonObject o = new JsonObject();
        for (int i = 0; i < values.length; i += 2) {
            Object v = values[i + 1];
            o.add((String)values[i], v instanceof JsonElement ? (JsonElement)v : GSON.toJsonTree(v));
        }
        return o;
    }

    static String str(JsonObject o, String k, String fallback) {
        JsonElement v = o == null ? null : o.get(k);
        return v != null && v.isJsonPrimitive() && v.getAsJsonPrimitive().isString() ? v.getAsString() : fallback;
    }

    static boolean bool(JsonObject o, String k, boolean fallback) {
        JsonElement v = o == null ? null : o.get(k);
        return v != null && v.isJsonPrimitive() && v.getAsJsonPrimitive().isBoolean() ? v.getAsBoolean() : fallback;
    }

    static int num(JsonObject o, String k, int fallback) {
        JsonElement v = o == null ? null : o.get(k);
        if (v == null || !v.isJsonPrimitive() || !v.getAsJsonPrimitive().isNumber()) return fallback;
        try { return new BigDecimal(v.getAsString()).intValueExact(); }
        catch (ArithmeticException | NumberFormatException ex) { return fallback; }
    }

    static JsonObject parse(Reader reader) throws IOException {
        // JSON objects only. Reject trailing input, non-finite numbers and ambiguous duplicates.
        JsonReader in = new JsonReader(reader);
        in.setStrictness(Strictness.STRICT);
        JsonElement v = value(in, 0);
        if (!v.isJsonObject() || in.peek() != JsonToken.END_DOCUMENT) throw new IOException("Expected one JSON object.");
        return v.getAsJsonObject();
    }

    private static JsonElement value(JsonReader in, int depth) throws IOException {
        if (depth > 80) throw new IOException("JSON is too deeply nested.");
        switch (in.peek()) {
            case BEGIN_OBJECT:
                JsonObject result = new JsonObject();
                in.beginObject();
                while (in.hasNext()) {
                    String name = in.nextName();
                    if (result.has(name)) throw new IOException("Duplicate JSON property.");
                    result.add(name, value(in, depth+1));
                }
                in.endObject();
                return result;
            case BEGIN_ARRAY:
                JsonArray list = new JsonArray();
                in.beginArray();
                while (in.hasNext()) list.add(value(in, depth+1));
                in.endArray();
                return list;
            case NULL: in.nextNull(); return JsonNull.INSTANCE;
            case BOOLEAN: return new JsonPrimitive(in.nextBoolean());
            case STRING: return new JsonPrimitive(in.nextString());
            case NUMBER:
                String n = in.nextString();
                if (n.length() > 128) throw new IOException("Invalid number.");
                return new JsonPrimitive(new BigDecimal(n));
            default: throw new IOException("Invalid JSON.");
        }
    }

    static JsonObject read(Path file, JsonObject fallback) throws IOException {
        try (Reader in = Files.newBufferedReader(file, StandardCharsets.UTF_8)) {
            return parse(in);
        } catch (NoSuchFileException e) { return fallback; }
        catch (IllegalArgumentException | IllegalStateException e) { throw new IOException("Invalid data file.",e); }
    }

    static void save(Path file, JsonObject object) throws IOException {
        Path parent = Files.createDirectories(file.toAbsolutePath().getParent());
        Path tmp = Files.createTempFile(parent, ".oracle-", ".tmp");
        try {
            try (FileChannel f = FileChannel.open(tmp, StandardOpenOption.WRITE)) {
                ByteBuffer data = StandardCharsets.UTF_8.encode(GSON.toJson(object));
                while (data.hasRemaining()) f.write(data);
                f.force(true);
            }
            try { Files.move(tmp, file, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE); }
            catch (AtomicMoveNotSupportedException e) { Files.move(tmp, file, StandardCopyOption.REPLACE_EXISTING); }
            revision.incrementAndGet();
        } finally { Files.deleteIfExists(tmp); }
    }
}
