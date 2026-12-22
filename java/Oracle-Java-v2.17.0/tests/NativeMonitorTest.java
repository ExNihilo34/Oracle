package oracle;

import com.google.gson.JsonObject;
import com.sun.net.httpserver.HttpServer;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import javax.swing.*;
import javax.swing.event.PopupMenuEvent;
import javax.swing.event.PopupMenuListener;
import static oracle.Util.*;

/** Exercise layout and dismissal without a desktop, actual models or OS counters. */
public final class NativeMonitorTest {
    private static final long GB = 1L << 30;
    private static void check(boolean ok) { if (!ok) throw new AssertionError(); }

    private static String labels(Container parent) {
        StringBuilder text = new StringBuilder();
        parent.doLayout();
        for (Component c : parent.getComponents()) {
            if (c instanceof JLabel) {
                check(c.getWidth() > 0 && c.getHeight() > 0);
                text.append(((JLabel)c).getText()).append('\n');
            } else if (c instanceof Container) text.append(labels((Container)c));
        }
        return text.toString();
    }

    private static void layout() {
        NativeMonitor monitor = new NativeMonitor(null);
        JPopupMenu popup = monitor.popup;
        popup.setSize(popup.getPreferredSize());
        check(popup.getHeight() < 520 && popup.getWidth() < 410);
        JsonObject info = obj("cpu", "Test Processor", "os", "Test OS");
        JsonObject gpu = obj("percent", 75, "usedBytes", GB, "totalBytes", 8 * GB, "name", "Test GPU");
        JsonObject loaded = obj("state", "loading", "name", "Example model");
        JsonObject reply = obj("phase", "reading", "tokensPerSecond", 16.75, "title", "Private title");
        JsonObject models = obj("loaded", new JsonObject[]{loaded}, "replies", new JsonObject[]{reply});
        JsonObject live = obj("ram", obj("totalBytes", 32 * GB, "usedBytes", 12 * GB),
                "cpu", obj("threads", 12, "percent", 20.6), "gpus", new JsonObject[]{gpu}, "models", models);
        JsonObject machine = obj("self", true, "state", "ok", "live", live, "name", "Private machine");
        JsonObject data = obj("machines", new JsonObject[]{machine});
        live = data.getAsJsonArray("machines").get(0).getAsJsonObject().getAsJsonObject("live");
        monitor.update(data, info);
        String text = labels(popup);
        check(text.contains("Test OS") && text.contains("Test Processor") && text.contains("12 CPU threads"));
        check(text.contains("Test GPU") && text.contains("75%") && text.contains("21%"));
        check(text.contains("12.0 of 32.0 GB") && text.contains("1.0 of 8.0 GB"));
        check(text.contains("Example model") && text.contains("Loading model") && !text.contains("Private"));
        BufferedImage image = new BufferedImage(popup.getWidth(), popup.getHeight(), BufferedImage.TYPE_INT_RGB);
        Graphics2D graphics = image.createGraphics();
        try { popup.printAll(graphics); } finally { graphics.dispose(); }
        live.getAsJsonObject("models").getAsJsonArray("loaded").get(0).getAsJsonObject().addProperty("state", "loaded");
        monitor.update(data, info);
        check(labels(popup).contains("Reading your message"));
        live.getAsJsonObject("models").getAsJsonArray("replies").get(0).getAsJsonObject().addProperty("phase", "writing");
        live.getAsJsonArray("gpus").get(0).getAsJsonObject().addProperty("percent", 101);
        live.getAsJsonObject("ram").addProperty("usedBytes", -1);
        info.addProperty("cpu", "C:\\Private\\file");
        monitor.update(data, info);
        text = labels(popup);
        check(text.contains("Writing a reply") && text.contains("16.8 tokens/s"));
        check(!text.contains("101%") && !text.contains("32.0 GB") && !text.contains("Private"));
        monitor.update(null, info);
        check(labels(popup).contains("Reconnecting") && !labels(popup).contains("Test GPU"));
        data.getAsJsonArray("machines").get(0).getAsJsonObject().addProperty("self", false);
        monitor.update(data, info);
        check(!labels(popup).contains("Example model"));
    }

    private static void lifecycle() throws Exception {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 2);
        CountDownLatch started = new CountDownLatch(1), release = new CountDownLatch(1);
        AtomicInteger requests = new AtomicInteger();
        server.createContext("/", exchange -> {
            requests.incrementAndGet();
            started.countDown();
            try {
                release.await(4, TimeUnit.SECONDS);
                byte[] json = "{\"machines\":[{\"state\":\"ok\",\"self\":true,\"live\":{}}]}".getBytes(StandardCharsets.UTF_8);
                exchange.sendResponseHeaders(200, json.length);
                exchange.getResponseBody().write(json);
            } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
            finally { exchange.close(); }
        });
        server.start();
        try (NativeClient client = new NativeClient("http://127.0.0.1:" + server.getAddress().getPort() + "/")) {
            JPopupMenu[] menu = new JPopupMenu[1];
            SwingUtilities.invokeAndWait(() -> {
                menu[0] = new NativeMonitor(client).popup;
                for (PopupMenuListener listener : menu[0].getPopupMenuListeners())
                    listener.popupMenuWillBecomeVisible(new PopupMenuEvent(menu[0]));
            });
            try { check(started.await(3, TimeUnit.SECONDS)); }
            finally {
                SwingUtilities.invokeAndWait(() -> {
                    for (PopupMenuListener listener : menu[0].getPopupMenuListeners())
                        listener.popupMenuWillBecomeInvisible(new PopupMenuEvent(menu[0]));
                });
                release.countDown();
            }
            Thread.sleep(2200);
            check(requests.get() == 1);
        } finally { server.stop(0); }
    }

    public static void main(String[] args) throws Exception {
        SwingUtilities.invokeAndWait(NativeMonitorTest::layout);
        lifecycle();
        System.out.println("Native monitor tests passed");
    }
}
