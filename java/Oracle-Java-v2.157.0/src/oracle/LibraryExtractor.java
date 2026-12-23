package oracle;

import java.io.*;
import java.nio.ByteBuffer;
import java.nio.charset.*;
import java.nio.file.*;
import java.util.*;
import java.util.zip.*;
import javax.swing.text.MutableAttributeSet;
import javax.swing.text.html.*;
import javax.swing.text.html.parser.ParserDelegator;
import javax.xml.stream.*;
import org.apache.pdfbox.io.MemoryUsageSetting;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.encryption.InvalidPasswordException;
import org.apache.pdfbox.text.PDFTextStripper;
import static java.nio.charset.StandardCharsets.*;
import static oracle.Util.*;

/** A short-lived, heap-bounded worker. It never executes document scripts, opens links or unpacks files on disk. */
public final class LibraryExtractor {
    private static final int MAX_CHARS = 2000000;
    private static final int ZIP_LIMIT = 80 * 1024 * 1024;
    private static final String BAD = "This document could not be read. Try saving a new copy.";
    private static final String LARGE = "This document is too large to unpack. Split it into smaller files.";
    private final StringBuilder out = new StringBuilder();
    private final List<String> strings = new ArrayList<>();
    private int pages;
    private boolean truncated;

    static String kind(String name, byte[] data) {
        String suffix = name.substring(name.lastIndexOf('.') + 1).toLowerCase(Locale.ROOT);
        if (new String(data, 0, Math.min(5, data.length), ISO_8859_1).equals("%PDF-")) return "pdf";
        if (suffix.matches("pdf|docx|xlsx|pptx|epub")) return suffix;
        if (suffix.matches("htm|html|xhtml")) return "html";
        if (suffix.matches("doc|xls|ppt")) throw new Problem(400, "Save this as .docx, .xlsx or .pptx first.");
        boolean utf16 = data.length > 1 && (data[0] == -1 && data[1] == -2 || data[0] == -2 && data[1] == -1);
        if (!utf16) for (int i = 0; i < Math.min(data.length, 8192); i++) {
            if (data[i] == 0) throw new Problem(400, "Try a PDF, Word, Excel, PowerPoint, EPUB, HTML or text file.");
        }
        return "text";
    }
    public static void main(String[] args) throws IOException {
        LibraryExtractor extractor = new LibraryExtractor();
        Path output = Paths.get(args[1]), meta = Paths.get(args[2]);
        try {
            byte[] input = Request.bytes(System.in, 20 * 1024 * 1024);
            switch (args[0]) {
                case "pdf": extractor.pdf(input); break;
                case "html": extractor.html(decode(input)); break;
                case "text": extractor.append(decode(input)); break;
                default: extractor.archive(args[0], input);
            }
            String text = extractor.out.toString().replace("\r\n", "\n").replace('\r', '\n').trim();
            Library.checkText(text);
            Files.write(output, text.getBytes(UTF_8), StandardOpenOption.CREATE_NEW);
            save(meta, obj("bytes", input.length, "pages", extractor.pages, "truncated", extractor.truncated));
        } catch (InvalidPasswordException locked) {
            save(meta, obj("error", "This document is password protected."));
        } catch (Problem known) {
            save(meta, obj("error", known.getMessage()));
        } catch (Exception invalid) {
            save(meta, obj("error", BAD));
        }
    }

    private void append(String text) {
        int room = MAX_CHARS - out.length();
        if (text.length() > room) truncated = true;
        out.append(Library.limit(text, room));
    }
    static String decode(byte[] bytes) throws CharacterCodingException {
        boolean bom = bytes.length > 1 && (bytes[0] == -1 && bytes[1] == -2 || bytes[0] == -2 && bytes[1] == -1);
        String text;
        try { text = (bom ? UTF_16 : UTF_8).newDecoder().decode(ByteBuffer.wrap(bytes)).toString(); }
        catch (CharacterCodingException invalid) {
            if (bom) throw invalid;
            text = Charset.forName("windows-1252").newDecoder().decode(ByteBuffer.wrap(bytes)).toString();
        }
        if (text.indexOf('\0') != -1) throw new Problem(400, BAD);
        return text.startsWith("\uFEFF") ? text.substring(1) : text;
    }
    private void pdf(byte[] input) throws IOException {
        try (PDDocument doc = PDDocument.load(new ByteArrayInputStream(input), MemoryUsageSetting.setupMainMemoryOnly(128L << 20))) {
            if (!doc.getCurrentAccessPermission().canExtractContent())
                throw new Problem(400, "This PDF does not allow text extraction.");
            pages = doc.getNumberOfPages();
            PDFTextStripper stripper = new PDFTextStripper();
            stripper.setEndPage(Math.min(pages, 1000));
            stripper.writeText(doc, new Writer() {
                public void write(char[] chars, int offset, int length) { LibraryExtractor.this.append(new String(chars, offset, length)); }
                public void flush() {}
                public void close() {}
            });
            truncated |= pages > 1000;
        }
    }
    private void html(String text) throws IOException {
        new ParserDelegator().parse(new StringReader(text), new HTMLEditorKit.ParserCallback() {
            private int hidden;
            private boolean skip(HTML.Tag t) { return t == HTML.Tag.SCRIPT || t == HTML.Tag.STYLE || t == HTML.Tag.HEAD; }
            public void handleStartTag(HTML.Tag t, MutableAttributeSet a, int pos) {
                if (skip(t)) hidden++;
                else if (t.isBlock()) append("\n");
            }
            public void handleEndTag(HTML.Tag t, int pos) {
                if (skip(t)) hidden = Math.max(0, hidden - 1);
                else if (t.isBlock()) append("\n");
            }
            public void handleSimpleTag(HTML.Tag t, MutableAttributeSet a, int pos) {
                if (t == HTML.Tag.BR) append("\n");
            }
            public void handleText(char[] text, int pos) { if (hidden == 0) append(new String(text)); }
        }, true);
    }

    private static boolean wanted(String kind, String name) {
        switch (kind) {
            case "docx": return name.matches("word/(document|header[0-9]*|footer[0-9]*|footnotes|endnotes)\\.xml");
            case "pptx": return name.matches("ppt/slides/slide[0-9]+\\.xml");
            case "xlsx": return name.matches("xl/(sharedStrings|worksheets/sheet[0-9]+)\\.xml");
            case "epub": return name.toLowerCase(Locale.ROOT).matches(".*\\.x?html?");
            default: return false;
        }
    }
    private void archive(String kind, byte[] input) throws IOException, XMLStreamException {
        // Even ignored members count against the unpacking budget. Retain only document text.
        Map<String,byte[]> members = new LinkedHashMap<>();
        try (ZipInputStream zip = new ZipInputStream(new ByteArrayInputStream(input))) {
            int remaining = ZIP_LIMIT, count = 0;
            byte[] chunk = new byte[16384];
            for (ZipEntry entry; (entry = zip.getNextEntry()) != null;) {
                if (++count > 20000 || entry.getSize() > remaining) throw new Problem(400, LARGE);
                String name = entry.getName();
                ByteArrayOutputStream bytes = wanted(kind, name) ? new ByteArrayOutputStream() : null;
                for (int n; (n = zip.read(chunk)) != -1;) {
                    remaining -= n;
                    if (remaining < 0) throw new Problem(400, LARGE);
                    if (bytes == null) continue;
                    if (bytes.size() + n > 30 * 1024 * 1024) throw new Problem(400, LARGE);
                    bytes.write(chunk, 0, n);
                }
                if (bytes != null && members.put(name, bytes.toByteArray()) != null) throw new Problem(400, BAD);
            }
        }
        if (members.isEmpty()) throw new Problem(400, BAD);
        List<String> names = new ArrayList<>(members.keySet());
        if (!"epub".equals(kind)) names.sort(Comparator.comparingInt((String name) ->
                name.equals("xl/sharedStrings.xml") ? -1 : name.length()).thenComparing(Comparator.naturalOrder()));
        for (String name : names) {
            if (out.length() >= MAX_CHARS) { truncated = true; break; }
            byte[] data = members.remove(name);
            if ("epub".equals(kind)) html(decode(data));
            else xml(data, name.equals("xl/sharedStrings.xml"));
            if ("pptx".equals(kind)) pages++;
            append("\n");
        }
    }

    private void xml(byte[] data, boolean shared) throws XMLStreamException {
        XMLInputFactory factory = XMLInputFactory.newFactory();
        factory.setProperty(XMLInputFactory.SUPPORT_DTD, false);
        factory.setProperty(XMLInputFactory.IS_SUPPORTING_EXTERNAL_ENTITIES, false);
        factory.setXMLResolver((publicId, systemId, base, namespace) -> { throw new XMLStreamException(); });
        XMLStreamReader reader = factory.createXMLStreamReader(new ByteArrayInputStream(data));
        StringBuilder item = new StringBuilder();
        boolean lookup = false;
        try {
            int depth = 0;
            while (reader.hasNext()) {
                int event = reader.next();
                if (event == XMLStreamConstants.DTD || event == XMLStreamConstants.ENTITY_REFERENCE)
                    throw new Problem(400, BAD);
                if (event == XMLStreamConstants.START_ELEMENT) {
                    if (++depth > 256) throw new Problem(400, BAD);
                    String tag = reader.getLocalName();
                    if (tag.equals("c")) lookup = "s".equals(reader.getAttributeValue(null, "t"));
                    if (tag.equals("br")) append("\n");
                    if (tag.equals("tab")) append("\t");
                    if (tag.equals("t") || tag.equals("v")) {
                        String value = reader.getElementText();
                        depth--;
                        if (shared) item.append(value);
                        else if (lookup && tag.equals("v")) append(strings.get(Integer.parseInt(value.trim())));
                        else append(value);
                    }
                } else if (event == XMLStreamConstants.END_ELEMENT) {
                    depth--;
                    String tag = reader.getLocalName();
                    if (shared && tag.equals("si")) {
                        if (strings.size() >= 500000) throw new Problem(400, LARGE);
                        strings.add(item.toString());
                        item.setLength(0);
                    } else if (tag.equals("row") || tag.equals("p")) append("\n");
                    else if (tag.equals("c")) { append("\t"); lookup = false; }
                }
                if (out.length() == MAX_CHARS) { truncated = true; return; }
            }
        } finally { reader.close(); }
    }
}
