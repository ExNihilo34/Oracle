package oracle;

import com.google.gson.*;
import java.awt.*;
import java.util.Locale;
import javax.swing.*;
import javax.swing.event.PopupMenuEvent;
import javax.swing.event.PopupMenuListener;

import static oracle.NativeTheme.*;
import static oracle.Util.*;

/** A local snapshot while open. No machine names, prompts, chat titles or server errors. */
final class NativeMonitor {
    private final NativeClient client;
    final JPopupMenu popup = new JPopupMenu();
    private final Timer timer = new Timer(2000, event -> refresh());
    private final JLabel system = note("Checking this computer…");
    private final JLabel model = label("Chat model", 14, FG, true);
    private final JLabel activity = note("Checking activity…");
    private final Meter cpu = new Meter("Processor (CPU)", true);
    private final Meter ram = new Meter("Memory", false);
    private final Meter gpu = new Meter("Graphics (GPU)", true);
    private final Meter vram = new Meter("Video memory", false);
    private boolean busy;
    private JsonObject hardware;

    static void show(NativeClient client, JComponent anchor) {
        if (!EventQueue.isDispatchThread()) {
            EventQueue.invokeLater(() -> show(client, anchor));
            return;
        }
        if (!anchor.isShowing()) return;
        JPopupMenu popup = new NativeMonitor(client).popup;
        // Open beside the sidebar and keep the bottom edge aligned with the button.
        int top = SwingUtilities.convertPoint(anchor, 0, 0, anchor.getRootPane()).y;
        popup.show(anchor, anchor.getWidth() + 10,
                Math.max(8 - top, anchor.getHeight() - popup.getPreferredSize().height));
    }

    NativeMonitor(NativeClient client) {
        this.client = client;
        JButton close = button("Close", false, () -> popup.setVisible(false));
        close.setBorder(inset(5, 10));
        close.setFont(font(13, false));
        JLabel title = label("Resource monitor", 16, FG, true);
        // Let Swing elide long hardware and model names within the fixed popover.
        for (JLabel item : new JLabel[]{system, model, activity, cpu.device, gpu.device})
            item.setMinimumSize(new Dimension(0, item.getPreferredSize().height));
        JPanel header = line(stack(3, title, system), close, 8);
        JPanel chat = surface(new BorderLayout(), PANEL, 12);
        chat.add(stack(4, model, activity));
        JPanel body = stack(17, header, cpu.panel, ram.panel, gpu.panel, vram.panel, chat);
        body.setBorder(inset(18, 20));
        popup.setLayout(new BorderLayout());
        popup.setBorder(BorderFactory.createLineBorder(EDGE));
        popup.setBackground(BG);
        popup.add(body);
        popup.setPopupSize(376, popup.getPreferredSize().height);
        popup.getAccessibleContext().setAccessibleName("Resource monitor");
        popup.addPopupMenuListener(new PopupMenuListener() {
            public void popupMenuWillBecomeVisible(PopupMenuEvent e) { timer.start(); refresh(); }
            public void popupMenuWillBecomeInvisible(PopupMenuEvent e) { timer.stop(); }
            public void popupMenuCanceled(PopupMenuEvent e) { timer.stop(); }
        });
    }

    // NativeClient delivers callbacks on Swing's event thread. In-flight reads may
    // finish after dismissal, but cannot change hidden UI or trigger further reads.
    private void refresh() {
        if (busy || !timer.isRunning()) return;
        busy = true;
        client.async(() -> client.get("api/monitor").getAsJsonObject(), data -> {
            busy = false;
            if (!timer.isRunning()) return;
            if (hardware == null && local(data) != null) {
                busy = true;
                client.async(() -> client.get("api/hardware").getAsJsonObject(), info -> {
                    hardware = info;
                    finish(data);
                }, ignored -> finish(data));
            } else finish(data);
        }, ignored -> finish(null));
    }

    private void finish(JsonObject data) {
        busy = false;
        if (timer.isRunning()) update(data, hardware);
    }

    private static JsonObject child(JsonObject parent, String key) {
        JsonElement e = parent == null ? null : parent.get(key);
        return e != null && e.isJsonObject() ? e.getAsJsonObject() : null;
    }

    private static JsonObject first(JsonObject parent, String key) {
        JsonElement list = parent == null ? null : parent.get(key);
        if (list == null || !list.isJsonArray() || list.getAsJsonArray().size() == 0) return null;
        JsonElement e = list.getAsJsonArray().get(0);
        return e.isJsonObject() ? e.getAsJsonObject() : null;
    }

    private static JsonObject local(JsonObject data) {
        JsonObject machine = first(data, "machines");
        return bool(machine, "self", false) && "ok".equals(str(machine, "state", ""))
                ? child(machine, "live") : null;
    }

    private static String name(JsonObject source, String field, String fallback) {
        String s = str(source, field, "").trim();
        if (s.isEmpty() || s.length() > 180 || s.contains("/") || s.contains("\\")
                || Chats.CREDENTIAL.matcher(s).find()) return fallback;
        return s.replaceAll("[\\p{Cntrl}\\p{Cf}]", " ");
    }

    private static double number(JsonObject source, String key) {
        JsonElement e = source == null ? null : source.get(key);
        if (e == null || !e.isJsonPrimitive() || !e.getAsJsonPrimitive().isNumber()) return -1;
        double v = e.getAsDouble();
        return Double.isFinite(v) && v >= 0 ? v : -1;
    }

    void update(JsonObject data, JsonObject info) {
        JsonObject live = local(data), processor = child(live, "cpu"), card = first(live, "gpus");
        int threads = num(processor, "threads", 0);
        String os = name(info, "os", "This computer");
        system.setText(live == null ? data == null ? "Reconnecting…" : "Checking this computer…"
                : os + (threads > 0 ? "  ·  " + threads + " CPU threads" : ""));
        cpu.load(processor, name(info, "cpu", "CPU"));
        ram.memory(child(live, "ram"));
        gpu.load(card, name(card, "name", live == null ? "GPU" : "GPU readings unavailable"));
        vram.memory(card);

        JsonObject models = child(live, "models");
        JsonObject loaded = first(models, "loaded"), reply = first(models, "replies");
        String state = str(loaded, "state", "");
        String status;
        if (models == null) status = "Waiting for activity data…";
        else if ("loading".equals(state)) status = "Loading model…";
        else if (reply != null) {
            boolean reading = "reading".equals(str(reply, "phase", ""));
            double rate = number(reply, "tokensPerSecond");
            status = reading ? "Reading your message" : "Writing a reply";
            if (!reading && rate > 0) status += String.format(Locale.ROOT, "  ·  %.1f tokens/s", rate);
        } else if ("sleeping".equals(state)) status = "Sleeping";
        else if ("loaded".equals(state)) status = "Ready for a message";
        else status = "No model loaded";
        model.setText(name(loaded, "name", name(reply, "name", "Chat model")));
        activity.setText(status);
        activity.setForeground(loaded != null || reply != null ? MINT : SOFT);
    }

    private static final class Meter {
        final JLabel amount = label("—", 14, MINT, true);
        final JLabel device = note("…");
        final JPanel panel;
        double percent = -1;
        final JComponent bar = new JComponent() {
            @Override protected void paintComponent(Graphics graphics) {
                Graphics2D g = smooth(graphics);
                int width = getWidth();
                int used = (int)Math.round(width * percent / 100);
                // Keep the digital divisions independent of the actual reading.
                for (int x = 0; x < width; x += 9) {
                    int segment = Math.min(7, width - x);
                    g.setColor(EDGE);
                    g.fillRoundRect(x, 0, segment, getHeight(), 3, 3);
                    if (x < used) {
                        g.setColor(MINT);
                        g.fillRoundRect(x, 0, Math.min(segment, used - x), getHeight(), 3, 3);
                    }
                }
                g.dispose();
            }
        };
        Meter(String title, boolean showDevice) {
            bar.setPreferredSize(new Dimension(240, 7));
            JPanel row = line(label(title, 14, FG, true), amount, 8);
            panel = showDevice ? stack(5, row, bar, device) : stack(5, row, bar);
        }
        void load(JsonObject data, String hardware) {
            device.setText(hardware);
            double value = number(data, "percent");
            set(value <= 100 ? value : -1, "");
        }
        void memory(JsonObject data) {
            double used = number(data, "usedBytes"), total = number(data, "totalBytes");
            if (total <= 0 || used < 0 || used > total) set(-1, "");
            else set(100 * used / total, String.format(Locale.ROOT,
                    "%.1f of %.1f GB  ·  ", used / (1L << 30), total / (1L << 30)));
        }
        void set(double value, String prefix) {
            percent = value;
            amount.setText(value < 0 ? "—" : prefix + Math.round(value) + "%");
            bar.repaint();
        }
    }
}
