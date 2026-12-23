package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.io.*;
import java.net.*;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import java.util.zip.*;
import org.apache.pdfbox.pdmodel.*;
import org.apache.pdfbox.pdmodel.font.PDType1Font;
import static java.nio.charset.StandardCharsets.*;
import static oracle.Util.*;

/** Run via java -cp "classes;lib/*" oracle.LibraryTest. Uses only synthetic data and a loopback test server. */
public final class LibraryTest {
    private int port;
    private static void check(boolean good) { if (!good) throw new AssertionError(); }

    private byte[] request(String method, String path, JsonObject body, int expected) throws IOException {
        try (Socket socket = new Socket("127.0.0.1", port)) {
            socket.setSoTimeout(150000);
            byte[] json = body == null ? new byte[0] : GSON.toJson(body).getBytes(UTF_8);
            String head = method + " /api/" + path + " HTTP/1.1\r\nHost: 127.0.0.1:" + port +
                    "\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: " + json.length + "\r\n\r\n";
            socket.getOutputStream().write(head.getBytes(US_ASCII));
            socket.getOutputStream().write(json);
            byte[] bytes = Request.bytes(socket.getInputStream(), 8 * 1024 * 1024);
            String data = new String(bytes, ISO_8859_1);
            if (!data.startsWith("HTTP/1.1 " + expected + " ")) throw new AssertionError(method + " " + path + ": " + data);
            return Arrays.copyOfRange(bytes, data.indexOf("\r\n\r\n") + 4, bytes.length);
        }
    }
    private JsonObject call(String method, String path, JsonObject body, int expected) throws IOException {
        return parse(new StringReader(new String(request(method, path, body, expected), UTF_8)));
    }
    private JsonObject get(String path) throws IOException { return call("GET", path, null, 200); }
    private String post(String path, JsonObject body) throws IOException {
        return str(call("POST", path, body, 201), "id", "");
    }
    private static byte[] zipped(String... items) throws IOException {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        try (ZipOutputStream zip = new ZipOutputStream(out)) {
            for (int i = 0; i < items.length; i += 2) {
                zip.putNextEntry(new ZipEntry(items[i]));
                zip.write(items[i+1].getBytes(UTF_8));
                zip.closeEntry();
            }
        }
        return out.toByteArray();
    }
    private static byte[] pdf() throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (PDDocument pdf = new PDDocument()) {
            PDPage page = new PDPage();
            pdf.addPage(page);
            try (PDPageContentStream stream = new PDPageContentStream(pdf, page)) {
                stream.beginText();
                stream.setFont(PDType1Font.HELVETICA, 12);
                stream.newLineAtOffset(60, 700);
                stream.showText("Library PDF example");
                stream.endText();
            }
            pdf.save(bytes);
        }
        return bytes.toByteArray();
    }
    private void document(String project, String name, byte[] data, String expected) throws IOException {
        String path = project + "/files";
        String file = path + "/" + post(path, obj("name", name, "data", Base64.getEncoder().encodeToString(data)));
        check(str(get(file + "/text"), "text", "").contains(expected));
        check(Arrays.equals(data, request("GET", file + "/download", null, 200)));
        request("GET", file + "/text?limit=200001", null, 400);
    }
    private HttpServer start(Library library) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 4);
        server.createContext("/", x -> {
            Request r = new Request(x);
            try {
                r.validate();
                if (!library.handle(r)) throw Library.unknown();
            } catch (Problem p) { r.error(p.code, p.getMessage()); }
            catch (Exception e) { e.printStackTrace(); r.error(500, "Test failed"); }
            finally { x.close(); }
        });
        port = server.getAddress().getPort();
        server.start();
        return server;
    }

    private void damagedRecords(Path scratch) throws Exception {
        Path root = Files.createDirectories(scratch.resolve("library"));
        Map<Path,byte[]> invalid = new LinkedHashMap<>();
        String bad = id();
        invalid.put(root.resolve("project-" + bad + ".json"), "{".getBytes(UTF_8));
        invalid.put(root.resolve("lessons.json"), "{\"lessons\":null}".getBytes(UTF_8));
        invalid.put(root.resolve("reminders.json"), "{\"entries\":[{}]}".getBytes(UTF_8));
        invalid.put(root.resolve("notes-app.json"), "{\"notes\":[42]}".getBytes(UTF_8));
        for (Map.Entry<Path,byte[]> entry : invalid.entrySet())
            Files.write(entry.getKey(), entry.getValue(), StandardOpenOption.CREATE_NEW);
        Library library = new Library(scratch, JsonObject::new);
        HttpServer server = start(library);
        try {
            call("GET", "projects/" + bad, null, 503);
            call("POST", "lessons", obj("text", "Explain each step in simple terms."), 503);
            call("POST", "reminders", obj("message", "Tea", "at", Instant.now().plusSeconds(60).toString()), 503);
            call("DELETE", "memory", null, 503);
            String good = post("projects", obj("name", "Working", "instructions", "Separate profile."));
            check(library.context(good).contains("Separate profile."));
            for (String feature : Arrays.asList("memory", "lessons", "reminders"))
                check(!bool(library.status().getAsJsonObject(feature), "available", true));
            Path notes = root.resolve("notes-" + good + ".json");
            invalid.put(notes, "[invalid".getBytes(UTF_8));
            Files.write(notes, invalid.get(notes), StandardOpenOption.CREATE_NEW);
            call("DELETE", "projects/" + good, null, 503);
            check(library.exists(good));
            for (Map.Entry<Path,byte[]> entry : invalid.entrySet())
                check(Arrays.equals(Files.readAllBytes(entry.getKey()), entry.getValue()));
        } finally { server.stop(0); }
    }
    private void run(Path scratch) throws Exception {
        JsonObject settings = obj("memory", true, "selfImprove", "ask", "reminders", true);
        Library library = new Library(scratch, () -> settings);
        HttpServer server = start(library);
        try {
            String pid = post("projects", obj("name", "Sample", "instructions", "Use metric units."));
            String p = "projects/" + pid;
            check(library.exists(pid));
            library.model = () -> obj("id", "", "state", "unloaded", "contextSize", 8192);
            check(!get(p).getAsJsonObject("knowledge").has("contextSize"));
            library.model = () -> obj("id", "demo", "state", "loaded", "contextSetting", 4096);
            check(num(get(p).getAsJsonObject("knowledge"), "contextSize", 0) == 4096);
            String chatId = id();
            Path chat = scratch.resolve("chats").resolve(chatId + ".json");
            JsonArray messages = new JsonArray();
            for (int i = 0; i < 2; i++) messages.add(obj("role", "assistant", "content", "Sample answer",
                    "modelId", "example", "modelName", "Example", "createdAt", now(), "id", id(),
                    "reaction", obj("at", now(), "value", "down", "reasons", Arrays.asList("Too long"))));
            save(chat, obj("id", chatId, "title", "A chat", "projectId", pid, "updatedAt", now(), "messages", messages));
            library.chats = new Chats(scratch, null, library, () -> settings);
            check(num(get(p), "chats", -1) == 1);
            JsonObject review = call("POST", "lessons/review", obj(), 202);
            check(num(review.getAsJsonObject("lastReview"), "learned", 0) == 1);
            check(!library.context("").contains("main answer first"));
            String proposal = review.getAsJsonArray("lessons").get(0).getAsJsonObject().get("id").getAsString();
            call("PATCH", "lessons/" + proposal, obj("status", "on"), 200);
            check(library.context("").contains("main answer first"));
            call("PATCH", p, obj("starred", true), 200);
            check(bool(get(p), "starred", false));
            String note = post("memory/notes", obj("name", "Guest", "text", "Friendly greetings\n- Warm tone"));
            check(num(get("memory/notes/" + note), "facts", 0) == 2);
            call("POST", "memory/notes", obj("name", "guest"), 409);
            post(p + "/memory/notes", obj("name", "Scope", "text", "Team only"));
            check(new String(request("GET", p + "/memory/export", null, 200), UTF_8).contains("Team only"));
            check(!library.context("").contains("Team only"));
            check(library.context(pid).contains("Friendly greetings") && library.context(pid).contains("Team only"));
            settings.addProperty("memory", false);
            check(!library.context(pid).contains("Team only"));
            settings.addProperty("memory", true);
            String lesson = post("lessons", obj("text", "Prefer concrete examples in answers."));
            call("PATCH", "lessons/" + lesson, obj("status", "off"), 200);
            check(!library.context(pid).contains("concrete examples"));
            String change = get("lessons").getAsJsonArray("history").get(0).getAsJsonObject().get("id").getAsString();
            call("POST", "lessons/changes/" + change + "/undo", obj(), 200);
            call("POST", "lessons/changes/" + change + "/undo", obj(), 409);
            check(library.context(pid).contains("concrete examples"));
            String reminder = post("reminders", obj("message", "Tea", "at", Instant.now().plusMillis(500).toString()));
            Thread.sleep(650);
            check(num(library.status().getAsJsonObject("reminders"), "unseen", 0) == 1);
            call("POST", "reminders/" + reminder + "/seen", obj(), 200);
            check(num(library.status().getAsJsonObject("reminders"), "unseen", -1) == 0);
            library.remind("Check oven", Instant.now().plusMillis(250), chatId, "A chat");
            Thread.sleep(350);
            check(num(library.status().getAsJsonObject("reminders"), "unseen", 0) == 1);
            library.status();
            check(read(chat, obj()).getAsJsonArray("messages").size() == 3);
            call("POST", p + "/files", obj("name", "broken.docx",
                    "data", Base64.getEncoder().encodeToString("invalid document".getBytes(UTF_8))), 400);
            try (java.util.stream.Stream<Path> entries = Files.list(scratch.resolve("library/documents"))) {
                check(entries.noneMatch(f -> f.getFileName().toString().matches(".*\\.(bin|txt|json)")));
            }
            document(p, "example.txt", "Café and tea".getBytes(UTF_8), "Café");
            document(p, "example.html", "<html><body><p>Page example</p></body></html>".getBytes(UTF_8), "Page example");
            document(p, "example.docx", zipped("word/document.xml", "<d><p><t>Report example</t></p></d>"), "Report example");
            document(p, "example.xlsx", zipped("xl/worksheets/sheet1.xml", "<row><c t='s'><v>0</v></c></row>",
                    "xl/sharedStrings.xml", "<sst><si><t>Sheet example</t></si></sst>"), "Sheet example");
            document(p, "example.pptx", zipped("ppt/slides/slide1.xml", "<s><p><t>Slide example</t></p></s>"), "Slide example");
            document(p, "example.epub", zipped("Page.xhtml", "<html><body>Book example</body></html>"), "Book example");
            document(p, "example.pdf", pdf(), "Library PDF example");
            JsonArray sources = new JsonArray();
            check(library.context(pid, "Café", 8192, sources).contains("Café"));
            check(sources.size() == 7);
            Library reloaded = new Library(scratch, () -> settings);
            check(reloaded.context(pid).contains("Library PDF example"));
            check(reloaded.context(pid).contains("Use metric units."));
            call("DELETE", p, null, 200);
            check(!library.exists(pid));
            check(!read(chat, obj()).has("projectId"));
            call("GET", p, null, 404);
        } finally {
            server.stop(0);
            if (library.chats != null) library.chats.close();
        }
    }

    public static void main(String[] args) throws Exception {
        Path scratch = Files.createTempDirectory("oracle-library-test-");
        System.setProperty("pdfbox.fontcache", scratch.toString());
        try {
            LibraryTest test = new LibraryTest();
            test.run(scratch);
            test.damagedRecords(scratch.resolve("damaged"));
            System.out.println("Library tests passed for projects, notes, lessons, reminders, damaged files and seven document formats.");
        }
        finally {
            try (java.util.stream.Stream<Path> all = Files.walk(scratch)) {
                Path[] files = all.sorted(Comparator.reverseOrder()).toArray(Path[]::new);
                for (Path file : files) Files.deleteIfExists(file);
            }
        }
    }
}
