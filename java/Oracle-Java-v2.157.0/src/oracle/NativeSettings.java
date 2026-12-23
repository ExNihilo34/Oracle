package oracle;

import com.google.gson.*;
import java.awt.*;
import java.io.IOException;
import java.nio.file.*;
import java.util.Locale;
import javax.swing.*;

import static oracle.NativeTheme.*;
import static oracle.Util.*;

/** Local model preferences. All edits stay in the dialog until Save. */
final class NativeSettings {
    private final NativeClient client;
    private final Runnable refresh;
    private JDialog dialog;
    private Snapshot original;
    private boolean busy;
    final JPanel body = new JPanel(new BorderLayout(0, 14));
    private final JLabel model = label("Reading model…", 15, FG, true);
    private final JLabel status = note("Loading settings…");
    private final DefaultListModel<String> paths = new DefaultListModel<>();
    private final JList<String> folders = new JList<>(paths);
    private final JPanel folderList = new JPanel(new CardLayout());
    private final JLabel empty = note("Using the standard model folders.");
    private final JComboBox<Option> context = choice("Context size", new Option[0]);
    private final JComboBox<Option> idle = choice("Unload after inactivity", new Option[0]);
    private final JComboBox<String> startup = choice("At startup", new String[]{"Load on first message", "Load last model"});
    private final JCheckBox enter=new JCheckBox("Send with Enter");
    private final JCheckBox web=new JCheckBox("Allow web search");
    private final JCheckBox startWeb=new JCheckBox("Web search on for new chats");
    private final JCheckBox rain=new JCheckBox("Digital rain on new chats");
    private final JPanel pages=panel(new CardLayout());
    private final JButton modelsTab=button("Models",false,()->tab("models"));
    private final JButton chatTab=button("Chat",false,()->tab("chat"));
    private final JButton readingTab=button("Reading",false,()->tab("reading"));
    private final JButton machines=button("Machines",false,this::machines);
    private final NativeReading reading=new NativeReading(()->{if(original!=null)controls();});
    private Runnable resize=()->{};
    private final JButton unload = button("Unload now", false, this::unload);
    private final JButton scan = button("Rescan", false, () -> load(true));
    private final JButton add = button("Add folder", false, this::choose);
    private final JButton remove = button("Remove", false, this::remove);
    private final JButton save = button("Save", true, this::save);
    private final JButton cancel = button("Cancel", false, this::close);

    static void show(NativeClient client, JComponent anchor, Runnable refresh, Runnable resize) {
        if (!EventQueue.isDispatchThread()) {
            EventQueue.invokeLater(() -> show(client, anchor, refresh, resize));
            return;
        }
        NativeSettings view = new NativeSettings(client, refresh);view.resize=resize;
        JDialog dialog = view.dialog = new JDialog(SwingUtilities.getWindowAncestor(anchor),
                "Settings", Dialog.ModalityType.APPLICATION_MODAL);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
        dialog.setContentPane(view.body);
        dialog.getRootPane().setDefaultButton(view.save);
        dialog.pack();
        dialog.setMinimumSize(dialog.getSize());
        dialog.setLocationRelativeTo(dialog.getOwner());
        view.load(false);
        dialog.setVisible(true);
    }

    NativeSettings(NativeClient client, Runnable refresh) {
        this.client = client;
        this.refresh = refresh;
        body.setBackground(BG);
        body.setBorder(inset(18, 22));
        JLabel heading = label("Settings", 22, FG, true);heading.setFont(NativeTheme.display(22,true));
        heading.setIcon(glyph("sliders", 22, MINT));
        heading.setIconTextGap(10);
        machines.setIcon(glyph("cpu",15,MINT));
        machines.setToolTipText("Open borrowing and memory settings in a separate window  (Ctrl+8)");
        for(JButton tab:new JButton[]{modelsTab,chatTab,readingTab,machines})tab.setBorder(inset(8,10));
        body.add(line(heading,row(5,modelsTab,chatTab,readingTab,machines),10), BorderLayout.NORTH);
        key(body,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 8"),"Machines",()->machines.doClick(0));
        for (JComboBox<?> box : new JComboBox<?>[]{context, idle, startup}) {
            box.setPreferredSize(new Dimension(218, 35));
            box.addActionListener(e -> controls());
        }
        model.setMinimumSize(new Dimension(0, 20));
        model.setPreferredSize(new Dimension(348, 24));
        unload.setToolTipText("Release memory now. The next message loads the model again.");
        JPanel settings = surface(new BorderLayout(), SIDE, 14);
        settings.add(stack(8, line(model, unload, 12),
                line(label("Context size", 14, FG, false), context, 12),
                note("More context keeps more of the chat in view and uses more memory."),
                line(label("Unload when idle", 14, FG, false), idle, 12),
                line(label("At startup", 14, FG, false), startup, 12)));

        folders.setFont(font(14, false));
        folders.setBackground(PANEL);
        folders.setForeground(FG);
        folders.setSelectionBackground(SEL);
        folders.setSelectionForeground(MINT);
        folders.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        folders.setFixedCellHeight(30);
        folders.getAccessibleContext().setAccessibleName("Additional model folders");
        folders.setCellRenderer((list, path, i, selected, focus) -> {
            JLabel item = label(path, 13, selected ? MINT : FG, false);
            item.setOpaque(true);
            item.setBackground(selected ? SEL : PANEL);
            item.setBorder(inset(3, 8));
            return item;
        });
        folders.addListSelectionListener(e -> controls());
        empty.setHorizontalAlignment(SwingConstants.CENTER);
        folderList.setBackground(PANEL);
        folderList.setPreferredSize(new Dimension(480, 60));
        folderList.add(empty, "empty");
        folderList.add(scroll(folders, PANEL), "paths");
        add.setIcon(glyph("folder", 16, MINT));
        scan.setIcon(glyph("refresh", 16, MINT));
        remove.setToolTipText("Stop scanning this folder. Files stay on disk.");
        JPanel locations = surface(new BorderLayout(), SIDE, 14);
        locations.add(stack(8, label("Additional model folders", 15, FG, true),
                note("Choose folders with GGUF files. Removing a folder keeps its files."), folderList,
                line(row(6, add, remove), scan, 10)));
        pages.add(stack(12,settings,locations),"models");
        for(JCheckBox item:new JCheckBox[]{enter,web,startWeb,rain}){
            NativeWorkspace.toggle(item);item.setFont(font(15,false));
            item.addActionListener(event->controls());
        }
        JPanel options=surface(new BorderLayout(),SIDE,16);
        options.add(stack(10,label("Writing",16,FG,true),enter,
                note("Turn off to write multiple lines. Ctrl+Enter still sends."),rain,
                label("Search and privacy",16,FG,true),web,
                note("Web search can send public terms to Bing or Wikipedia."),startWeb,
                note("Project chats and image messages skip public searches.")),BorderLayout.NORTH);
        pages.add(options,"chat");pages.add(reading,"reading");body.add(pages,BorderLayout.CENTER);tab("models");
        status.setPreferredSize(new Dimension(500, 21));
        body.add(stack(8, status, line(note(" "), row(6, cancel, save), 8)), BorderLayout.SOUTH);
        key(body, JComponent.WHEN_IN_FOCUSED_WINDOW, KeyStroke.getKeyStroke("ESCAPE"), "Cancel", this::close);
        controls();
    }

    private void machines(){
        NativeMachines.open(client,body,refresh);
    }
    private void tab(String name){
        modelsTab.setSelected(name.equals("models"));chatTab.setSelected(name.equals("chat"));readingTab.setSelected(name.equals("reading"));
        ((CardLayout)pages.getLayout()).show(pages,name);
        if(!busy && original!=null)inform(name.equals("models")?"Changing context reloads a running model.":
                name.equals("chat")?"Save applies these choices to this local profile.":"Reading preferences are local to this desktop.",false);
    }
    private static final class Option {
        final int value;
        final String text;
        Option(int value, String text) { this.value = value; this.text = text; }
        @Override public String toString() { return text; }
    }
    private static void choices(JComboBox<Option> box, int selected, boolean tokens) {
        box.removeAllItems();
        int[] values = tokens ? new int[]{0, 2048, 4096, 8192, 16384, 32768, 65536, 131072, -1}
                : new int[]{0, 5, 10, 30, 60};
        int index = -1;
        for (int n : values) {
            String title = tokens ? (n == 0 ? "Auto (8,192 tokens)" : n == -1 ? "Model maximum"
                    : String.format(Locale.US, "%,d tokens", n)) : n == 0 ? "Never" : "After " + n + " minutes";
            if (n == selected) index = box.getItemCount();
            box.addItem(new Option(n, title));
        }
        if (index < 0) {
            index = box.getItemCount();
            box.addItem(new Option(selected, selected + (tokens ? " tokens" : " minutes")));
        }
        box.setSelectedIndex(index);
    }

    /** Keep only the fields the dialog needs. Never send a settings object back wholesale. */
    static final class Snapshot {
        JsonObject reading=obj("size",18,"face",NativeReading.DEFAULT,"version",0);
        final JsonArray folders;
        final int version, idle, context;
        final boolean startup,enter,web,startWeb,rain;
        final String id, name, state;
        Snapshot(JsonObject prefs, JsonObject model) {
            folders = prefs.getAsJsonArray("modelFolders").deepCopy();
            version = num(prefs, "settingsVersion", -1);
            if (version < 0) throw new Problem(409, "Reopen Settings to read the latest preferences.");
            idle = num(prefs, "idleUnloadMinutes", 0);
            startup = bool(prefs, "autoLoadLastModel", false);
            enter=bool(prefs,"sendWithEnter",true);web=bool(prefs,"webSearch",true);
            startWeb=bool(prefs,"webSearchDefault",true);rain=bool(prefs,"digitalRain",true);
            id = str(model, "id", "");
            name = str(model, "name", "");
            state = str(model, "state", "");
            context = num(model, "contextSetting", 0);
        }
        JsonObject patch(JsonArray paths, int minutes, boolean autoload) {
            JsonObject patch = obj("settingsVersion", version);
            if (!folders.equals(paths)) patch.add("modelFolders", paths);
            if (minutes != idle) patch.addProperty("idleUnloadMinutes", minutes);
            if (startup != autoload) patch.addProperty("autoLoadLastModel", autoload);
            return patch;
        }
        void checkModel(NativeClient client) throws IOException {
            JsonObject current = client.get("api/status").getAsJsonObject().getAsJsonObject("model");
            if (id.isEmpty() || !id.equals(str(current, "id", "")) || context != num(current, "contextSetting", 0))
                throw new Problem(409, "The model changed. Reopen Settings to see the latest values.");
        }
        void write(NativeClient client, JsonObject patch, int size) throws IOException {
            boolean changeContext = size != context;
            if (changeContext) checkModel(client);
            if (patch.size() > 1) client.put("api/settings", patch);
            if (changeContext) {
                try {
                    client.post("api/models/context", obj("id", id, "contextSize", size));
                } catch (IOException | Problem e) {
                    if (patch.size() > 1)
                        throw new Problem(409, "Other settings saved. Reopen Settings to check the model context.");
                    throw e;
                }
            }
        }
    }

    private void load(boolean rescan) {
        begin(rescan ? "Looking for GGUF models…" : "Loading settings…");
        client.async(() -> {
            if (rescan) client.post("api/models/rescan", obj());
            Snapshot info=new Snapshot(client.get("api/settings").getAsJsonObject(),
                    client.get("api/status").getAsJsonObject().getAsJsonObject("model"));
            info.reading=client.get("api/reading").getAsJsonObject();
            return info;
        }, data -> {
            if (rescan) refresh.run();
            if (!dialog.isDisplayable()) return;
            display(data);
        }, this::failed);
    }
    void display(Snapshot data) {
        busy = true;
        original = data;
        paths.clear();
        for (JsonElement item : data.folders) paths.addElement(item.getAsString());
        choices(context, data.context, true);
        choices(idle, data.idle, false);
        startup.setSelectedIndex(data.startup ? 1 : 0);
        reading.display(data.reading);
        enter.setSelected(data.enter);web.setSelected(data.web);
        startWeb.setSelected(data.startWeb);rain.setSelected(data.rain);
        boolean remote = !System.getProperty("oracle.backend", "").trim().isEmpty();
        model.setText(remote ? "Managed by a separate local server" :
                data.id.isEmpty() ? "No local model found" : data.name);
        busy = false;
        controls();
        inform(remote ? "Use the local server’s own settings to manage its models." :
                data.id.isEmpty() ? "Add a model folder or rescan after installing a GGUF file."
                        : "Changing context reloads a running model.", false);
    }

    JsonObject patch() {
        JsonArray list = new JsonArray();
        for (int i = 0; i < paths.size(); i++) list.add(paths.get(i));
        JsonObject changes=original.patch(list, ((Option)idle.getSelectedItem()).value, startup.getSelectedIndex()==1);
        if(original.enter!=enter.isSelected())changes.addProperty("sendWithEnter",enter.isSelected());
        if(original.web!=web.isSelected())changes.addProperty("webSearch",web.isSelected());
        if(original.startWeb!=startWeb.isSelected())changes.addProperty("webSearchDefault",startWeb.isSelected());
        if(original.rain!=rain.isSelected())changes.addProperty("digitalRain",rain.isSelected());
        return changes;
    }
    private int size() { return ((Option)context.getSelectedItem()).value; }
    private void controls() {
        machines.setEnabled(!busy);
        boolean ready = !busy && original != null && System.getProperty("oracle.backend", "").trim().isEmpty();
        boolean editable=!busy && original!=null;
        reading.controls(editable);
        boolean changed=editable && (size()!=original.context || patch().size()>1 || reading.modified());
        enter.setEnabled(editable);web.setEnabled(editable);rain.setEnabled(editable);
        startWeb.setEnabled(editable && web.isSelected());
        boolean hasModel = ready && !original.id.isEmpty();
        context.setEnabled(hasModel);
        idle.setEnabled(ready);
        startup.setEnabled(ready);
        unload.setEnabled(hasModel && !changed && "loaded".equals(original.state));
        save.setEnabled(changed);
        scan.setEnabled(!busy && !changed);
        add.setEnabled(ready && paths.size() < 50);
        remove.setEnabled(ready && !folders.isSelectionEmpty());
        folders.setEnabled(ready);
        ((CardLayout)folderList.getLayout()).show(folderList, paths.isEmpty() ? "empty" : "paths");
    }
    private void inform(String text, boolean warning) {
        status.setForeground(warning ? WARN : SOFT);
        status.setText(text);
    }
    private void begin(String message) { busy = true; controls(); inform(message, false); }
    private void failed(String message) {
        if (!dialog.isDisplayable()) return;
        busy = false;
        cancel.setText("Cancel");
        controls();
        inform(message, true);
    }
    private void choose() {
        JFileChooser picker = new JFileChooser();
        picker.setFileSelectionMode(JFileChooser.DIRECTORIES_ONLY);
        picker.setDialogTitle("Choose a local GGUF model folder");
        picker.setAcceptAllFileFilterUsed(false);
        if (picker.showDialog(dialog, "Add folder") != JFileChooser.APPROVE_OPTION) return;
        Path selected = picker.getSelectedFile().toPath().normalize();
        begin("Checking folder…");
        client.async(() -> {
            NativeClient.local(selected);
            if (!selected.isAbsolute() || selected.getParent() == null || !Files.isDirectory(selected, LinkOption.NOFOLLOW_LINKS))
                throw new Problem(400, "Choose a local folder inside a drive.");
            return selected;
        }, path -> {
            if (!dialog.isDisplayable()) return;
            busy = false;
            int index = 0;
            while (index < paths.size() && !Paths.get(paths.get(index)).normalize().equals(path)) index++;
            boolean duplicate = index < paths.size();
            if (!duplicate) paths.addElement(path.toString());
            folders.setSelectedIndex(index);
            controls();
            folders.ensureIndexIsVisible(index);
            inform(duplicate ? "This folder is already listed." : "Save to scan the new folder.", false);
        }, this::failed);
    }
    private void remove() {
        paths.remove(folders.getSelectedIndex());
        controls();
        inform("Save to update the folder list. Files stay on disk.", false);
    }
    private void save() {
        JsonObject changes = patch();
        int size = size();
        cancel.setText("Close");
        begin("Saving settings…");
        JsonObject text=reading.modified()?reading.request():null;
        client.async(() -> {
            original.write(client,changes,size);
            if(text!=null)try{client.put("api/reading",text);}
            catch(IOException | Problem e){
                if(changes.size()>1 || size!=original.context)throw new Problem(409,"Other settings saved. Reopen Settings to update Reading.");
                throw e;
            }
            return true;
        },ok->{if(text!=null)resize.run();done();},this::failed);
    }
    private void unload() {
        cancel.setText("Close");
        begin("Requesting unload…");
        client.async(() -> {
            original.checkModel(client);
            return client.post("api/models/unload", obj());
        }, ok -> done(), this::failed);
    }
    private void done() { refresh.run(); close(); }
    private void close() { dialog.dispose(); }
}
