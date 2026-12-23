package oracle;

import java.awt.*;
import java.net.URI;

/** Optional desktop controls. Closing a web tab leaves local jobs running. */
final class DesktopMenu {
    private DesktopMenu() {}

    static void open(String url) {
        try {
            if (Desktop.isDesktopSupported() && Desktop.getDesktop().isSupported(Desktop.Action.BROWSE)) {
                Desktop.getDesktop().browse(URI.create(url));
                return;
            }
        } catch (Exception ignored) { }
        System.out.println("Open " + url + " in your browser.");
    }

    static void install(Oracle app, boolean nativeUI) {
        String url = app.url();
        Runnable home = () -> { if (nativeUI) NativeDesktop.open(app); else open(url); };
        if (GraphicsEnvironment.isHeadless() || !SystemTray.isSupported()) return;
        EventQueue.invokeLater(() -> {
            try {
                SystemTray tray = SystemTray.getSystemTray();
                PopupMenu menu = new PopupMenu();
                MenuItem launch = new MenuItem("Open Oracle Java");
                launch.addActionListener(e -> home.run());
                menu.add(launch);
                menu.addSeparator();
                MenuItem quit = new MenuItem("Quit Oracle Java");
                quit.addActionListener(e -> {
                    quit.setEnabled(false);
                    // Leave the event thread available while shutdown hooks release the model.
                    new Thread(() -> System.exit(0), "Oracle quit").start();
                });
                menu.add(quit);
                TrayIcon entry = new TrayIcon(NativeTheme.mark(Math.max(16,tray.getTrayIconSize().width)),
                        "Oracle Java " + Oracle.VERSION, menu);
                entry.setImageAutoSize(true);
                entry.addActionListener(e -> home.run());
                tray.add(entry);
                System.out.println("Right-click the Oracle Java icon by the clock to reopen or quit.");
            } catch (Exception ignored) {
                System.out.println("Tray controls are unavailable. Use the address and Ctrl+C above.");
            }
        });
    }
}
