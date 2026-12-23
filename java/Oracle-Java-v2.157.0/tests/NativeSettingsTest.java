package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.HttpServer;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;
import javax.swing.*;
import static oracle.Util.*;

/** Synthetic preferences and a loopback fixture. Never open a profile or launch a model. */
public final class NativeSettingsTest {
    private static void check(boolean ok) { if (!ok) throw new AssertionError(); }
    private static NativeSettings.Snapshot sample() {
        return new NativeSettings.Snapshot(obj("settingsVersion", 8, "modelFolders", new String[]{"example"},
                "idleUnloadMinutes", 17, "autoLoadLastModel", true, "personality", "private"),
                obj("id", "example", "state", "loaded", "name", "Example model", "contextSetting", 12345));
    }
    private static <T> T find(Container parent, Class<T> type, String title) {
        parent.doLayout();
        for (Component child : parent.getComponents()) {
            if (type.isInstance(child) && title.equals(child.getAccessibleContext().getAccessibleName()))
                return type.cast(child);
            if (child instanceof Container) {
                T item = find((Container) child, type, title);
                if (item != null) return item;
            }
        }
        return null;
    }
    private static void layout() {
        NativeSettings panel = new NativeSettings(null, null);
        JPanel body = panel.body;
        body.setSize(body.getPreferredSize());
        check(body.getWidth() < 700 && body.getHeight() < 615);
        panel.display(sample());
        JButton save = find(body, JButton.class, "Save");
        JButton unload = find(body, JButton.class, "Unload now");
        JButton machines=find(body,JButton.class,"Machines");
        check(machines!=null && machines.isEnabled() && machines.getWidth()>=machines.getPreferredSize().width);
        check(body.getActionMap().get("Machines")!=null);
        check(!save.isEnabled() && unload.isEnabled());
        find(body,JButton.class,"Chat").doClick(0);
        JCheckBox search=find(body,JCheckBox.class,"Allow web search");
        JCheckBox defaultSearch=find(body,JCheckBox.class,"Web search on for new chats");
        search.doClick(0);
        check(!defaultSearch.isEnabled() && save.isEnabled() && panel.patch().equals(obj("settingsVersion",8,"webSearch",false)));
        search.doClick(0);
        check(defaultSearch.isEnabled() && !save.isEnabled());
        find(body,JButton.class,"Reading").doClick(0);
        NativeReading reading=find(body,NativeReading.class,"Reading preferences");
        check("Matrix".equals(reading.family.getSelectedItem()) && reading.family.getItemCount()==4);
        check(reading.preview.getFont().getFamily().equals(NativeTheme.matrix(18,false).getFamily()));
        reading.family.setSelectedItem("Sans serif");reading.points.setSelectedIndex(5);
        check(reading.preview.getFont().getSize()==24 && reading.modified() && save.isEnabled());
        check(reading.request().equals(obj("size",24,"face","sans","version",0)));
        check(panel.patch().equals(obj("settingsVersion",8)));
        reading.reset.doClick(0);check(!save.isEnabled());
        check("Matrix".equals(reading.family.getSelectedItem()) && !reading.reset.isEnabled());
        String key="matrix";
        for(String next:new String[]{"serif","sans","mono","matrix"}){
            key=NativeReading.next(key);check(key.equals(next));
            reading.family.setSelectedItem(NativeReading.caption(key));
            check(key.equals(str(reading.request(),"face","")));
            check(reading.preview.getFont().getFamily().equals(NativeReading.forFace(key,18,false).getFamily()));
        }
        check(!reading.modified() && !save.isEnabled());
        find(body,JButton.class,"Models").doClick(0);
        JComboBox<?> context = find(body, JComboBox.class, "Context size");
        JComboBox<?> idle = find(body, JComboBox.class, "Unload after inactivity");
        check("12345 tokens".equals(context.getSelectedItem().toString()));
        check("17 minutes".equals(idle.getSelectedItem().toString()));
        check(find(body, JComboBox.class, "At startup").getSelectedIndex() == 1);
        context.setSelectedIndex(0);
        check(save.isEnabled() && !unload.isEnabled());
        context.setSelectedIndex(context.getItemCount() - 1);
        check(!save.isEnabled() && unload.isEnabled());
        find(body, JList.class, "Additional model folders").setSelectedIndex(0);
        find(body, JButton.class, "Remove").doClick();
        check(save.isEnabled() && !find(body, JButton.class, "Rescan").isEnabled());
        panel.display(new NativeSettings.Snapshot(obj("settingsVersion", 9, "modelFolders", new JsonArray()), obj()));
        check(!save.isEnabled() && !unload.isEnabled() && !context.isEnabled());
        check(find(body, JButton.class, "Add folder").isEnabled());
        BufferedImage image = new BufferedImage(body.getWidth(), body.getHeight(), BufferedImage.TYPE_INT_RGB);
        Graphics2D g = image.createGraphics();
        try { body.printAll(g); } finally { g.dispose(); }
    }
    private static void requests() throws Exception {
        NativeSettings.Snapshot data = sample();
        JsonObject same = data.patch(data.folders, 17, true);
        check(same.equals(obj("settingsVersion", 8)));
        JsonArray changed = data.folders.deepCopy();
        changed.add("new");
        JsonObject patch = data.patch(changed, 30, true);
        check(patch.equals(obj("settingsVersion", 8, "idleUnloadMinutes", 30, "modelFolders", changed)));
        AtomicInteger calls = new AtomicInteger();
        AtomicReference<JsonObject> last = new AtomicReference<>();
        AtomicReference<String> route = new AtomicReference<>();
        AtomicInteger context = new AtomicInteger(12345);
        AtomicReference<String> reject = new AtomicReference<>("");
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 4);
        server.createContext("/", x -> {
            try {
                calls.incrementAndGet();
                route.set(x.getRequestMethod() + " " + x.getRequestURI().getPath());
                JsonObject response = obj("model", obj("id", "example", "contextSetting", context.get()));
                if (!"GET".equals(x.getRequestMethod()))
                    last.set(parse(new InputStreamReader(x.getRequestBody(), StandardCharsets.UTF_8)));
                boolean conflict = reject.get().equals(route.get());
                if (conflict) response = obj("error", "Settings changed.");
                byte[] json = GSON.toJson(response).getBytes(StandardCharsets.UTF_8);
                x.sendResponseHeaders(conflict ? 409 : 200, json.length);
                x.getResponseBody().write(json);
            } finally { x.close(); }
        });
        server.start();
        try (NativeClient client = new NativeClient("http://127.0.0.1:" + server.getAddress().getPort() + "/")) {
            data.write(client, same, 12345);
            check(calls.get() == 0);
            data.write(client, patch, 12345);
            check(calls.get() == 1 && "PUT /api/settings".equals(route.get()) && patch.equals(last.get()));
            data.write(client, same, 4096);
            check(calls.get() == 3 && "POST /api/models/context".equals(route.get()));
            check(last.get().equals(obj("id", "example", "contextSize", 4096)));
            context.set(4096);
            try { data.write(client, patch, 8192); throw new AssertionError(); }
            catch (Problem e) { check(e.code == 409); }
            check(calls.get() == 4 && "GET /api/status".equals(route.get()));
            context.set(12345);
            reject.set("PUT /api/settings");
            try { data.write(client, patch, 8192); throw new AssertionError(); }
            catch (Problem e) { check(e.code == 409 && e.getMessage().equals("Settings changed.")); }
            check(calls.get() == 6 && route.get().equals(reject.get()));
            // A folder update can remove the current model before its context is saved.
            reject.set("POST /api/models/context");
            try { data.write(client, patch, 8192); throw new AssertionError(); }
            catch (Problem e) { check(e.code == 409 && e.getMessage().startsWith("Other settings saved.")); }
            check(calls.get() == 9 && route.get().equals(reject.get()));
        } finally { server.stop(0); }
    }
    private static void readingFiles() throws Exception {
        Path scratch=Files.createTempDirectory("oracle-reading-fixture-");
        Path file=scratch.resolve("desktop-reading-v1.json");
        try {
            Preferences prefs=new Preferences(scratch);
            check(prefs.reading().equals(obj("size",18,"face","matrix","version",0)) && !Files.exists(file));
            // Size-only writes retain the active face. Old clients see an accepted name.
            JsonObject first=prefs.saveReading(obj("size",22,"version",0));
            check(first.equals(obj("size",22,"face","matrix","version",1)));
            check(new Preferences(scratch).reading().equals(first));
            check("sans".equals(str(read(file,obj()),"face","")));
            try {prefs.saveReading(obj("size",24,"face","serif","version",0));throw new AssertionError();}
            catch(Problem stale){check(stale.code==409);}
            for(Object invalid:new Object[]{"unknown",1,false}){
                try {prefs.saveReading(obj("size",18,"face",invalid,"version",1));throw new AssertionError();}
                catch(Problem bad){check(bad.code==400);}
            }
            check(prefs.reading().equals(first));
            for(String name:new String[]{"serif","sans","mono"}){
                JsonObject older=obj("size",20,"face",name,"version",7);
                save(file,older);
                check(new Preferences(scratch).reading().equals(older));
                check("matrix".equals(str(prefs.saveReading(obj("size",18,"face","matrix","version",7)),"face","")));
                check(new Preferences(scratch).reading().equals(obj("size",18,"face","matrix","version",8)));
                prefs.saveReading(obj("size",20,"face",name,"version",8));
                check(read(file,obj()).equals(obj("size",20,"face",name,"version",9)));
            }
        } finally {
            Files.deleteIfExists(file);Files.deleteIfExists(scratch);
        }
    }
    public static void main(String[] args) throws Exception {
        SwingUtilities.invokeAndWait(NativeSettingsTest::layout);
        readingFiles();
        requests();
        System.out.println("Native settings tests passed");
    }
}
