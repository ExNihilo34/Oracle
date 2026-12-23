package oracle;

import com.google.gson.*;
import com.sun.net.httpserver.*;
import java.io.*;
import java.net.*;
import java.nio.channels.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import static oracle.Util.*;

/** The desktop gateway stays on loopback. Paired devices use a separate, opt-in chat service. */
public final class Oracle implements AutoCloseable {
    static final String VERSION = "2.157.0";
    private final Preferences prefs;
    private final Engine engine;
    private final Library library;
    private final Chats chats;
    private final Artifacts artifacts;
    private final HttpServer server;
    private final ThreadPoolExecutor workers;
    private final AtomicBoolean closing = new AtomicBoolean();
    private final Semaphore streams = new Semaphore(12);
    private final Semaphore uploads = new Semaphore(3);
    private final Deque<String> log = new ArrayDeque<>();
    private final FileChannel lockFile;
    private final FileLock lock;
    private final Monitor monitor;
    private final Council council;
    final RemoteAccess remote;

    Oracle(Path data, int port) throws IOException {
        Files.createDirectories(data);
        lockFile = FileChannel.open(data.resolve("instance.lock"), StandardOpenOption.CREATE,StandardOpenOption.WRITE);
        lock = lockFile.tryLock();
        if (lock == null) {
            lockFile.close();
            throw new IOException("Oracle Java is already using that data folder.");
        }
        try {
            prefs = new Preferences(data);
            library = new Library(data,prefs);
            artifacts = new Artifacts(data);
            engine = new Engine(data);
            council = new Council(engine);
            remote = new RemoteAccess(engine);
            try {
                chats = new Chats(data,engine,library,prefs);
                monitor = new Monitor(engine);
                monitor.chats = chats;
                chats.artifacts = artifacts;
                artifacts.chats = chats;
                library.chats = chats;
                server = HttpServer.create(new InetSocketAddress(InetAddress.getByName("127.0.0.1"),port),32);
                try {
                    workers = new ThreadPoolExecutor(4,36,45,TimeUnit.SECONDS,new SynchronousQueue<>(),
                        r -> { Thread t = new Thread(r,"Oracle HTTP"); t.setDaemon(true); return t; });
                    server.setExecutor(workers);
                    server.createContext("/",this::handle);
                    engine.machines.hardware=monitor::hardware;
                    engine.machines.start();
                    engine.configure(prefs.get());
                } catch (IOException | RuntimeException e) { server.stop(0); monitor.close(); chats.close(); throw e; }
            } catch (IOException | RuntimeException e) { remote.close(); council.close(); engine.close(); throw e; }
        } catch (IOException | RuntimeException e) { lockFile.close(); throw e; }
    }

    void start() {
        server.start();
        log("Oracle Java "+VERSION+" started with Java "+System.getProperty("java.version")+" (64-bit).");
    }

    String url() { return "http://127.0.0.1:"+server.getAddress().getPort()+"/"; }

    private synchronized void log(String text) {
        if (log.size()>=200) log.removeFirst();
        log.addLast(now()+"  "+text);
    }
    private synchronized String logText() { return String.join("\n",log); }

    private JsonObject status() {
        String os = System.getProperty("os.name").toLowerCase(Locale.ROOT);
        JsonObject s = engine.status();
        s.add("app",obj("name","Oracle","version",VERSION,"os",os.contains("win")?"win32":os.contains("mac")?"darwin":"linux",
            "runtime",System.getProperty("java.version"),"bits",System.getProperty("sun.arch.data.model")));
        s.add("hardware",monitor.hardware());
        String share=remote.address();
        s.add("remote",obj("mode",share.isEmpty()?"off":"tailscale","state",share.isEmpty()?"off":"ready",
                "url",share,"message",share.isEmpty()?"Sharing is off.":"Paired devices can use private text chat."));
        s.add("sync",obj("state","off","sharing",new JsonArray()));
        s.add("features",GSON.toJsonTree(Arrays.asList("projects","memory","lessons","messages","queue","effort",
                "context","ownTools","artifacts","monitor","tools","machines")));
        s.addProperty("firstRun",false);
        s.add("chats",obj("version",revision.get(),"active",chats.active()));
        for (Map.Entry<String,JsonElement> e:library.status().entrySet()) s.add(e.getKey(),e.getValue());
        return s;
    }

    private void events(Request r) throws IOException, InterruptedException {
        if (!streams.tryAcquire()) throw new Problem(429,"Close an unused Oracle window and try again.");
        try {
            r.sse();
            JsonObject last = null;
            int ticks = 0;
            while (!closing.get()) {
                JsonObject next = status();
                if (!next.equals(last)) {
                    r.event("status",next);
                    last = next;
                    ticks = 0;
                } else if (++ticks >= 30) {
                    r.ping();
                    ticks = 0;
                }
                Thread.sleep(500);
            }
        } finally { streams.release(); }
    }

    private void handle(HttpExchange x) {
        Request r = new Request(x);
        boolean permit = false;
        try {
            r.validate();
            String length = x.getRequestHeaders().getFirst("Content-Length");
            if ((length != null && Long.parseLong(length)>1048576L) || x.getRequestHeaders().containsKey("Transfer-Encoding")) {
                permit = uploads.tryAcquire();
                if (!permit) throw new Problem(429,"Wait for another upload to finish.");
            }
            route(r);
        } catch (Problem e) { fail(r,e.code,e.getMessage()); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        catch (IOException e) {
            if (x.getResponseCode()<0) fail(r,500,"Oracle couldn’t read or save local data. Check the data folder and available disk space.");
        } catch (Exception e) {
            log("Request failed ("+e.getClass().getSimpleName()+").");
            fail(r,500,"Oracle couldn’t finish that request.");
        } finally {
            if (permit) uploads.release();
            x.close();
        }
    }

    private void fail(Request r,int code,String message) {
        if (code >= 500) log("Request returned HTTP "+code+".");
        try { r.error(code,message); } catch (IOException ignored) {}
    }

    private void route(Request r) throws Exception {
        if (!r.path.startsWith("/api/") && !r.path.startsWith("/v1/")) {
            staticFile(r);
            return;
        }
        if ("GET".equals(r.method)) {
            switch (r.path) {
                case "/api/ping": r.json(obj("app","oracle","version",VERSION)); return;
                case "/api/auth": r.json(obj("authenticated",true,"local",true,"device",null,"pairingRequired",false)); return;
                case "/api/status": r.json(status()); return;
                case "/api/events": events(r); return;
                case "/api/reading": r.json(prefs.reading()); return;
                case "/api/settings": r.json(prefs.get()); return;
                case "/api/hardware": r.json(monitor.hardware()); return;
                case "/api/devices": r.json(new JsonArray()); return;
                case "/api/logs": r.send(200,"text/plain; charset=utf-8",logText().getBytes(StandardCharsets.UTF_8)); return;
            }
        }
        if("/api/reading".equals(r.path) && r.method.equals("PUT")){
            r.json(prefs.saveReading(r.body()));return;
        }
        if ("/api/settings".equals(r.path) && (r.method.equals("PUT") || r.method.equals("PATCH"))) {
            r.json(prefs.update(r.body(),engine));
            return;
        }
        if ("HEAD".equals(r.method)) throw new Problem(405,"Use GET for API requests.");
        if (monitor.handle(r) || council.handle(r) || engine.handle(r) || chats.handle(r) || library.handle(r) || artifacts.handle(r)) return;
        throw new Problem(404,"This action is unavailable in Oracle Java.");
    }

    private void staticFile(Request r) throws IOException {
        if (!"GET".equals(r.method) && !"HEAD".equals(r.method)) throw new Problem(405,"Use GET.");
        String p = "/".equals(r.path) ? "/index.html" : r.path;
        if (!p.matches("/(index\\.html|manifest\\.webmanifest|sw\\.js|(assets|icons)/[a-zA-Z0-9._/-]+)"))
            throw new Problem(404,"Page not found.");
        String type;
        switch (p.substring(p.lastIndexOf('.')+1)) {
            case "html": type="text/html; charset=utf-8"; break;
            case "css": type="text/css; charset=utf-8"; break;
            case "js": type="text/javascript; charset=utf-8"; break;
            case "svg": type="image/svg+xml"; break;
            case "png": type="image/png"; break;
            case "ttf": type="font/ttf"; break;
            case "webmanifest": type="application/manifest+json"; break;
            default: throw new Problem(404,"Unknown resource.");
        }
        try (InputStream in = Oracle.class.getResourceAsStream("/web"+p)) {
            if (in == null) throw new Problem(404,"Resource not found.");
            r.send(200,type,Request.bytes(in,4*1024*1024));
        }
    }

    public void close() {
        if (!closing.compareAndSet(false,true)) return;
        server.stop(0);
        workers.shutdownNow();
        remote.close();
        council.close();
        monitor.close();
        try { chats.close(); }
        finally {
            engine.close();
            try { lock.release(); lockFile.close(); } catch (IOException ignored) { }
        }
    }

    public static void main(String[] args) {
        List<String> options = Arrays.asList(args);
        String v = System.getProperty("java.version");
        String bits = System.getProperty("sun.arch.data.model");
        System.out.println("Oracle Java "+VERSION+" | Java "+v+" | "+bits+"-bit");
        if (!"64".equals(bits) || (!v.equals("1.8.0_321") &&
                !(options.contains("--compatible-java8") && v.startsWith("1.8.0_") && update(v)>=321))) {
            launchError(options,"This launcher requires Java 8 Update 321, 64-bit. See README.md for the separate Java 8 compatibility option.");
            System.exit(2);
        }
        if (options.contains("--check-runtime")) return;
        if (!v.equals("1.8.0_321")) System.out.println("Compatibility mode. The requested 8u321 runtime is not being used.");
        int port = Integer.getInteger("oracle.port",18484);
        Path data = Paths.get(System.getProperty("oracle.data",Paths.get(System.getProperty("user.home"),
            File.separatorChar=='\\' ? "AppData/Local/Oracle-Java-v1" : ".oracle-java-v1").toString())).toAbsolutePath().normalize();
        try {
            if (port < 1024 || port > 65535) throw new IOException("Invalid port.");
            Path original = Paths.get(System.getProperty("user.home"),"AppData/Local/Oracle");
            if (data.startsWith(original) || Files.exists(data.resolve("internal.key")) || Files.exists(data.resolve("devices.json")))
                throw new IOException("Use a separate data folder.");
            Oracle app = new Oracle(data,port);
            Runtime.getRuntime().addShutdownHook(new Thread(app::close,"Oracle shutdown"));
            app.start();
            System.out.println("Open "+app.url()+"  |  Press Ctrl+C here to stop Oracle Java.");
            if (!options.contains("--no-browser")) {
                boolean nativeUI = !options.contains("--browser") && !java.awt.GraphicsEnvironment.isHeadless();
                if (!options.contains("--no-tray")) DesktopMenu.install(app,nativeUI);
                if (nativeUI) NativeDesktop.open(app);
                else if (bool(app.prefs.get(),"openChatOnStartup",true)) DesktopMenu.open(app.url());
            }
        } catch (BindException e) {
            launchError(options,"Port "+port+" is already in use. Check whether Oracle Java or the Java preview is open.");
            System.exit(3);
        } catch (Exception e) {
            if ("Oracle Java is already using that data folder.".equals(e.getMessage())) {
                launchError(options,"Oracle Java is already running. Use its icon by the clock to reopen it.");
            } else {
                launchError(options,"Oracle Java could not start ("+e.getClass().getSimpleName()+"). Check the data folder, local engine and running instances.");
            }
            System.exit(1);
        }
    }

    private static void launchError(List<String> options,String message){
        System.err.println(message);
        if(options.contains("--desktop-launch") && !java.awt.GraphicsEnvironment.isHeadless()){
            NativeTheme.dialogs();
            javax.swing.JOptionPane.showMessageDialog(null,message,"Oracle Java "+VERSION,javax.swing.JOptionPane.ERROR_MESSAGE);
        }
    }

    private static int update(String v) {
        try { return Integer.parseInt(v.substring(6).split("[^0-9]",2)[0]); }
        catch (RuntimeException e) { return 0; }
    }
}
