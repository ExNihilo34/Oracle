package oracle;

import com.google.gson.*;

import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.locks.ReentrantLock;
import java.util.function.Consumer;
import java.util.regex.*;

import static oracle.Util.*;

/**
 * Owns at most one llama.cpp process. A configured, already running loopback
 * endpoint is an alternative transport, never a fallback for a failed model.
 * The engine lock serializes loading and inference. UI snapshots take only
 * the short metadata monitor, so streaming never blocks the status feed.
 */
final class Engine implements AutoCloseable {
    private static final Path HOME = Paths.get(System.getProperty("user.home"));
    private static final boolean WINDOWS = File.separatorChar == '\\';
    private static final Pattern BUILD = Pattern.compile("b([0-9]{1,9})-([a-z0-9]+)");
    private static final Pattern QUANT = Pattern.compile("(?i)(?:^|[-_.])((?:I?Q[0-9]|BF16|F16|F32)[A-Z0-9_]*)(?:-|$)");
    private static final Pattern SHARD = Pattern.compile("(?i).*-(\\d{5})-of-\\d{5}\\.gguf");
    private static final String UNAVAILABLE = "The local AI server is not available. Check the engine and try again.";
    private static final String MISSING = "No llama-server found. Set oracle.llama to the full path of your local llama-server.";

    final Machines machines;
    private final Path prefsFile;
    private final JsonObject prefs;
    private final Path binary;
    private final String external;
    private final ReentrantLock engineLock = new ReentrantLock(true);
    private final ScheduledExecutorService control = Executors.newSingleThreadScheduledExecutor(r -> daemon(r, "Oracle model control"));
    private final ScheduledExecutorService watchdog = Executors.newSingleThreadScheduledExecutor(r -> daemon(r, "Oracle model cancellation"));
    private final AtomicBoolean closed = new AtomicBoolean();
    private final AtomicBoolean cancelFind = new AtomicBoolean();

    // Protected by this monitor. No process waits or network I/O under it.
    private Map<String, Model> catalog = Collections.emptyMap();
    private Set<Path> folders = Collections.emptySet();
    private String current = "", state = "unloaded", message = "", discoveryError = "";
    private int actualContext;
    private JsonObject caps = new JsonObject();
    private boolean configured;
    private volatile int idleMinutes;
    private volatile long lastUse = System.nanoTime();
    private volatile Process owned;
    private volatile Socket active;
    private volatile boolean replying;
    private String endpoint;

    Engine(Path data) throws IOException { this(data,null); }
    Engine(Path data, Machines supplied) throws IOException {
        prefsFile = data.resolve("models.json");
        prefs = read(prefsFile, obj());
        external = System.getProperty("oracle.backend", "").trim().replaceFirst("/$", "");
        if (!external.isEmpty()) {
            if (!external.matches("http://127\\.0\\.0\\.1:[1-9][0-9]{0,4}") || URI.create(external).getPort() > 65535)
                throw new IOException("oracle.backend must be http://127.0.0.1 followed by a port number.");
            endpoint = external;
        }
        binary = external.isEmpty() ? findBinary() : null;
        machines = supplied == null ? new Machines(data, binary) : supplied;
        current = str(prefs, "current", "");
        scan(defaultFolders());
        control.scheduleWithFixedDelay(this::maintain, 3, 3, TimeUnit.SECONDS);
    }

    private static Thread daemon(Runnable task, String name) {
        Thread t = new Thread(task, name);
        t.setDaemon(true);
        return t;
    }

    private static Path findBinary() throws IOException {
        String override = System.getProperty("oracle.llama", "").trim();
        if (!override.isEmpty()) {
            Path p = Paths.get(override);
            if (!p.isAbsolute() || !Files.isRegularFile(p) || !Files.isExecutable(p) || p.toString().startsWith("\\\\"))
                throw new IOException("Set oracle.llama to the full path of an executable local llama-server.");
            return p;
        }
        if (WINDOWS) {
            Path root = HOME.resolve("AppData/Local/Oracle/engine");
            int newest = -1;
            Path best = null;
            if (Files.isDirectory(root)) {
                try (DirectoryStream<Path> dirs = Files.newDirectoryStream(root)) {
                    for (Path dir : dirs) {
                        Matcher m = BUILD.matcher(dir.getFileName().toString());
                        Path exe = dir.resolve("llama-server.exe");
                        if (m.matches() && Integer.parseInt(m.group(1)) > newest && Files.isRegularFile(exe)) {
                            best = exe;
                            newest = Integer.parseInt(m.group(1));
                        }
                    }
                }
            }
            return best;
        }
        for (String candidate : new String[]{"/opt/homebrew/bin/llama-server", "/usr/local/bin/llama-server", "/usr/bin/llama-server"}) {
            Path p = Paths.get(candidate);
            if (Files.isRegularFile(p) && Files.isExecutable(p)) return p;
        }
        return null;
    }

    private static Path localPath(String path, boolean rootAllowed) {
        try {
            Path p = Paths.get(path).normalize();
            if (p.isAbsolute() && !p.toString().startsWith("\\\\") && (rootAllowed || p.getParent() != null)) return p;
        } catch (InvalidPathException ignored) { }
        throw new Problem(400, "Choose a local folder with a full path.");
    }

    private static Set<Path> defaultFolders() {
        Set<Path> roots = new LinkedHashSet<>();
        String override = System.getProperty("oracle.models", "").trim();
        if (!override.isEmpty()) {
            roots.add(localPath(override, false));
            return roots;
        }
        roots.add(HOME.resolve(".cache/huggingface/hub"));
        roots.add(HOME.resolve(".lmstudio/models"));
        roots.add(HOME.resolve(".cache/lm-studio/models"));
        roots.add(HOME.resolve(".cache/llama.cpp"));
        if (WINDOWS) {
            roots.add(HOME.resolve("AppData/Local/llama.cpp"));
            roots.add(Paths.get("E:/Local AI"));
        }
        return roots;
    }

    void configure(JsonObject settings) throws IOException {
        Set<Path> next = defaultFolders();
        if (settings.has("modelFolders") && settings.get("modelFolders").isJsonArray()) {
            for (JsonElement item : settings.getAsJsonArray("modelFolders")) {
                if (!item.isJsonPrimitive() || !item.getAsJsonPrimitive().isString() || next.size() >= 64)
                    throw new Problem(400, "Provide a short list of local model folders.");
                next.add(localPath(item.getAsString(), false));
            }
        }
        boolean changed, first;
        synchronized (this) {
            changed = !folders.equals(next);
            first = !configured;
            idleMinutes = Math.max(0, num(settings, "idleUnloadMinutes", 0));
            configured = true;
        }
        if (changed && external.isEmpty()) scan(next);
        synchronized (this) {
            String saved = str(prefs, "current", "");
            if (first && changed && catalog.containsKey(saved)) current = saved;
            if (first && external.isEmpty() && bool(settings, "autoLoadLastModel", false) &&
                    !current.isEmpty() && current.equals(saved)) queueChange(current, false);
        }
    }

    private static final class Model {
        final String id, name, quant;
        final Path file, projector;
        final long bytes;
        final Machines.Remote remote;
        Model(Machines.Remote model) {
            id = model.id; name = model.name; quant = ""; bytes = model.bytes;
            file = projector = null; remote = model;
        }
        Model(String id) {
            remote = null;
            this.id = this.name = id;
            this.quant = "";
            file = projector = null;
            bytes = 0;
        }

        Model(Path path, Path projection, long size) {
            remote = null;
            file = path;
            projector = projection;
            bytes = size;
            String base = path.getFileName().toString().replaceFirst("(?i)(-00001-of-\\d{5})?\\.gguf$", "");
            Matcher m = QUANT.matcher(base);
            quant = m.find() ? m.group(1) : "";
            name = base.replaceAll("[-_]+", " ");
            // The stable id distinguishes equal file names in different folders.
            String suffix = UUID.nameUUIDFromBytes(path.toString().getBytes(StandardCharsets.UTF_8)).toString().substring(0, 10);
            id = base.replaceAll("[^a-zA-Z0-9._-]", "_") + "-" + suffix;
        }
    }

    private static boolean projector(String name) {
        return name.startsWith("mmproj") || name.contains("-mmproj") || name.contains(".mmproj");
    }

    private static boolean modelFile(Path file) {
        String name = file.getFileName().toString().toLowerCase(Locale.ROOT);
        if (!name.endsWith(".gguf") || projector(name) || name.startsWith("ggml-vocab-")) return false;
        Matcher m = SHARD.matcher(name);
        return !m.matches() || m.group(1).equals("00001");
    }

    /** Bounded search of selected folders only. Never follow directory links. */
    static long modelBytes(Path file) throws IOException {
        long size = Files.size(file);
        String name = file.getFileName().toString();
        Matcher shards = Pattern.compile("(?i)(.*-)00001-of-(\\d{5})(\\.gguf)").matcher(name);
        if (!shards.matches()) return size;
        int count = Math.min(1024,Integer.parseInt(shards.group(2)));
        for (int i=2; i<=count; i++) {
            String part = shards.group(1)+String.format(Locale.ROOT,"%05d",i)+"-of-"+shards.group(2)+shards.group(3);
            Path sibling = file.resolveSibling(part);
            if (!Files.isRegularFile(sibling,LinkOption.NOFOLLOW_LINKS)) break;
            size += Files.size(sibling);
        }
        return size;
    }

    private static List<Model> discover(Path root, AtomicBoolean stop) {
        List<Path> files = new ArrayList<>();
        Map<Path, Path> projectors = new HashMap<>();
        if (!Files.isDirectory(root)) return Collections.emptyList();
        try {
            Files.walkFileTree(root, EnumSet.noneOf(FileVisitOption.class), 9, new SimpleFileVisitor<Path>() {
                int remaining = 25000;
                @Override public FileVisitResult preVisitDirectory(Path dir, BasicFileAttributes attrs) {
                    if (stop.get() || --remaining < 0) return FileVisitResult.TERMINATE;
                    return attrs.isOther() ? FileVisitResult.SKIP_SUBTREE : FileVisitResult.CONTINUE;
                }
                @Override public FileVisitResult visitFile(Path p, BasicFileAttributes attrs) {
                    if (stop.get() || --remaining < 0 || files.size() >= 1024) return FileVisitResult.TERMINATE;
                    String name = p.getFileName().toString().toLowerCase(Locale.ROOT);
                    if (name.endsWith(".gguf") && Files.isRegularFile(p)) {
                        if (projector(name)) {
                            Path old = projectors.get(p.getParent());
                            if (old == null || old.compareTo(p) > 0) projectors.put(p.getParent(), p);
                        } else if (modelFile(p)) files.add(p);
                    }
                    return FileVisitResult.CONTINUE;
                }
                @Override public FileVisitResult visitFileFailed(Path file, IOException exc) { return FileVisitResult.CONTINUE; }
            });
        } catch (IOException ignored) { /* A drive may have gone away after the folder was chosen. */ }
        List<Model> result = new ArrayList<>();
        for (Path file : files) {
            try {
                result.add(new Model(file, projectors.get(file.getParent()), modelBytes(file)));
            } catch (IOException ignored) { }
        }
        return result;
    }

    private void scan(Set<Path> roots) {
        Map<String, Model> found = new LinkedHashMap<>();
        String error = "";
        if (!external.isEmpty()) {
            try {
                JsonObject response = getJson(external + "/v1/models", 3000);
                if (response.has("data") && response.get("data").isJsonArray()) {
                    for (JsonElement item : response.getAsJsonArray("data")) {
                        if (!item.isJsonObject()) continue;
                        String id = str(item.getAsJsonObject(), "id", "");
                        if (!id.trim().isEmpty() && id.length() <= 512) found.put(id, new Model(id));
                    }
                }
                if (found.isEmpty()) error = "No models are available from your local endpoint. Load a model there and rescan.";
            } catch (IOException | JsonParseException ex) {
                error = "Cannot list models from the local endpoint. Start it and rescan.";
            }
        } else {
            for (Path root : roots) for (Model m : discover(root, closed)) found.put(m.id, m);
        }
        synchronized (this) {
            discoveryError = error;
            folders = roots;
            catalog = found;
            if (!found.containsKey(current) && machines.remote(current)==null) {
                String saved = str(prefs, "current", "");
                String choice = found.containsKey(saved) ? saved : found.values().stream()
                        .min(Comparator.comparingLong(m -> m.bytes)).map(m -> m.id).orElse("");
                if (owned != null || state.equals("loading")) {
                    queueChange(choice, true);
                } else {
                    current = choice;
                    state = "unloaded";
                    message = "";
                    caps = obj();
                }
            }
            if (!external.isEmpty() && !found.isEmpty()) state = "loaded";
        }
    }

    private synchronized JsonObject options(String id) {
        return prefs.has(id) && prefs.get(id).isJsonObject() ? prefs.getAsJsonObject(id).deepCopy() : obj();
    }

    int modelPromptTokens(String modelId) {
        return LibraryFiles.estimate(str(options(modelId), "systemPrompt", ""));
    }

    private synchronized JsonObject describe(Model m) {
        if (m == null) return obj("id", "", "name", "", "state", "unloaded", "vision", false);
        boolean selected = m.id.equals(current);
        if (m.remote != null) return m.remote.description(selected);
        JsonObject s = options(m.id);
        JsonObject info = obj("id", m.id, "name", m.name, "quant", m.quant, "current", selected,
                "sizeBytes", m.bytes, "settings", s, "source", "folder", "fit", "unknown",
                "path", m.file == null ? "" : m.file.toString(), "contextSetting", num(s, "contextSize", 0),
                "vision", m.projector != null, "state", selected ? state : "unloaded",
                "progress", selected && "loaded".equals(state) ? 1 : 0);
        if (selected) {
            if (!message.isEmpty()) info.addProperty("message", message);
            if (actualContext > 0) info.addProperty("contextSize", actualContext);
            for (Map.Entry<String, JsonElement> e : caps.entrySet()) info.add(e.getKey(), e.getValue().deepCopy());
        }
        return info;
    }

    synchronized JsonObject models() {
        List<Model> sorted = new ArrayList<>(catalog.values());
        for (Machines.Remote remote : machines.remotes()) if (!catalog.containsKey(remote.id)) sorted.add(new Model(remote));
        sorted.sort(Comparator.comparing((Model m) -> !m.id.equals(current)).thenComparing(m -> m.name, String.CASE_INSENSITIVE_ORDER));
        JsonArray list = new JsonArray();
        for (Model m : sorted) list.add(describe(m));
        return obj("current", current, "models", list);
    }

    synchronized JsonObject status() {
        boolean missing = binary == null && external.isEmpty();
        String problem = missing ? MISSING : discoveryError;
        String tag = binary == null || binary.getParent().getFileName() == null ? "" : binary.getParent().getFileName().toString();
        Matcher build = BUILD.matcher(tag);
        boolean official = build.matches();
        JsonObject engine = obj("state", missing ? "missing" : "ready", "version", official ? "b" + build.group(1) : "",
                "path", binary == null ? "" : binary.toString(), "backend", official ? build.group(2) : "custom", "message", problem);
        String serverState = problem.isEmpty() ? ("loading".equals(state) ? "starting" : "running") : "error";
        JsonObject model = describe(find(current));
        if (model.size() > 0 && "machine".equals(str(model,"source",""))) {
            engine.addProperty("state","ready");
            engine.addProperty("message","");
            serverState = "running"; problem = "";
        }
        model.remove("path");
        if (model.has("settings")) {
            if (!bool(model.getAsJsonObject("settings"), "vision", true)) model.addProperty("vision", false);
            model.remove("settings");
        }
        return obj("engine", engine, "server", obj("state", serverState, "message", problem), "model", model, "downloads", new JsonArray());
    }

    private synchronized Model find(String id) {
        Model local = catalog.get(id);
        if (local != null) return local;
        Machines.Remote remote = machines.remote(id);
        return remote == null ? null : new Model(remote);
    }

    private synchronized Model required(String id) {
        Model m = find(id);
        if (m == null && id.contains("@")) throw new Problem(409, "That helper is unavailable. Refresh Machines or choose a local model.");
        if (m == null) throw new Problem(404, "That model is not available. Rescan your model folders.");
        return m;
    }

    private synchronized Model requested(JsonObject request) {
        String id = str(request, "model", "");
        if (catalog.containsKey(id) || id.contains("@")) return required(id);
        if (current.isEmpty()) throw new Problem(503, discoveryError.isEmpty() ?
                "Choose a model in Settings and try again." : discoveryError);
        return required(current);
    }

    private synchronized void update(String id, String next, String detail) {
        if (!current.equals(id) || !next.equals("loaded")) {
            caps = obj();
            actualContext = 0;
        }
        current = id;
        state = next;
        message = detail;
    }

    private synchronized void capabilities(JsonObject props) {
        JsonObject gen = objectIn(props, "default_generation_settings");
        actualContext = num(gen, "n_ctx", 0);
        JsonObject templateCaps = objectIn(props, "chat_template_caps");
        String template = str(props, "chat_template", "").toLowerCase(Locale.ROOT);
        if (!template.isEmpty()) {
            boolean thinking = template.contains("think") || template.contains("reasoning_effort") || template.contains("channel>thought");
            caps.addProperty("thinking", thinking);
            caps.add("effort", GSON.toJsonTree(thinking ? Arrays.asList("off", "low", "medium", "high") : Collections.emptyList()));
        }
        if (templateCaps.has("supports_tools"))
            caps.addProperty("tools", bool(templateCaps, "supports_tools", false) && bool(templateCaps, "supports_tool_calls", false));
    }

    private static JsonObject objectIn(JsonObject src, String key) {
        return src.has(key) && src.get(key).isJsonObject() ? src.getAsJsonObject(key) : obj();
    }

    private void maintain() {
        if (!engineLock.tryLock()) return;
        try {
            if (owned == null) return;
            if (!owned.isAlive()) {
                owned = null;
                machines.release();
                update(current, "failed", "llama.cpp stopped. Select the model to load it again.");
            } else if (idleMinutes > 0 && System.nanoTime() - lastUse >= TimeUnit.MINUTES.toNanos(idleMinutes)) {
                stopOwned();
                update(current, "sleeping", "");
            }
        } finally {
            engineLock.unlock();
        }
    }

    private void stopOwned() {
        machines.release();
        Process p = owned;
        if (p == null) return;
        owned = null;
        p.destroy();
        try {
            if (!p.waitFor(3, TimeUnit.SECONDS)) p.destroyForcibly().waitFor(3, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            p.destroyForcibly();
            Thread.currentThread().interrupt();
        }
    }

    private void queueChange(String id, boolean unload) {
        control.execute(() -> {
            engineLock.lock();
            try {
                if (closed.get()) return;
                stopOwned();
                update(id, "unloaded", "");
                if (!unload) {
                    Model target = required(id);
                    if (target.remote == null) load(target, closed);
                    else update(id, target.remote.loaded ? "loaded" : "unloaded", "");
                }
            } catch (Exception failed) {
                if (!closed.get()) update(id, "failed", failed instanceof Problem ? failed.getMessage() : UNAVAILABLE);
            } finally {
                engineLock.unlock();
            }
        });
    }

    private static int freePort() throws IOException {
        try (ServerSocket socket = new ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))) {
            return socket.getLocalPort();
        }
    }

    private List<String> command(Model m, int port) {
        JsonObject settings = options(m.id);
        int ctx = num(settings, "contextSize", 0);
        String layers = str(settings, "gpuLayers", "auto");
        // Explicitly name the file and projector. Do not ask llama.cpp to download anything.
        List<String> argv = new ArrayList<>(Arrays.asList(binary.toString(), "--host", "127.0.0.1",
                "--port", Integer.toString(port), "--offline", "--no-webui", "--log-disable",
                "--model", m.file.toString(), "--alias", m.id, "--parallel", "1",
                "--ctx-size", Integer.toString(ctx == 0 ? 8192 : Math.max(0, ctx))));
        if (layers.equals("all") || layers.matches("[0-9]{1,3}")) Collections.addAll(argv, "--gpu-layers", layers);
        if (m.projector != null && bool(settings, "vision", true)) Collections.addAll(argv, "--mmproj", m.projector.toString());
        else argv.add("--no-mmproj");
        return argv;
    }

    private void load(Model m, AtomicBoolean cancelled) throws IOException, InterruptedException {
        if (!external.isEmpty()) {
            update(m.id, "loaded", "");
            return;
        }
        if (binary == null) throw new Problem(503, MISSING);
        if (m.id.equals(current) && owned != null && owned.isAlive() && state.equals("loaded") && machines.currentPlan()) return;
        boolean[] pooled = {false};
        try {
            launch(m, cancelled, pooled, true);
        } catch (Problem failure) {
            if (!pooled[0] || closed.get() || cancelled.get()) throw failure;
            // No inference request has been submitted yet. Never replay a generated reply.
            machines.localOnly();
            launch(m, cancelled, pooled, false);
        }
    }

    private void launch(Model m, AtomicBoolean cancelled, boolean[] pooled, boolean borrow) throws IOException, InterruptedException {
        stopOwned();
        update(m.id, "loading", "");
        boolean ready = false;
        try {
            int port = freePort();
            endpoint = "http://127.0.0.1:" + port;
            List<String> args = command(m, port);
            if (borrow) {
                machines.awaitFirstCheck();
                if (cancelled.get() || closed.get()) return;
                pooled[0] = machines.addArguments(args, m.bytes, num(options(m.id), "contextSize", 0));
            }
            ProcessBuilder builder = new ProcessBuilder(args).directory(binary.getParent().toFile());
            // Never pass credentials, API options, or proxy settings to a model process.
            builder.environment().keySet().removeIf(name -> !name.matches("(?i)SystemRoot|WINDIR|PATH|TEMP|TMP|HOME|USERPROFILE|LANG|LC_ALL|CUDA_PATH|CUDA_VISIBLE_DEVICES|LD_LIBRARY_PATH"));
            builder.redirectErrorStream(true);
            builder.redirectOutput(ProcessBuilder.Redirect.to(new File(WINDOWS ? "NUL" : "/dev/null")));
            if (closed.get() || cancelled.get()) return;
            Process p = builder.start();
            owned = p;
            p.getOutputStream().close();
            long deadline = System.nanoTime() + TimeUnit.MINUTES.toNanos(pooled[0] ? 20 : 4);
            while (!closed.get() && !cancelled.get() && p.isAlive() && System.nanoTime() < deadline) {
                try {
                    JsonObject health = getJson(endpoint + "/health", 1200);
                    if ("ok".equals(str(health, "status", "")) && p.isAlive()) {
                        JsonObject props = getJson(endpoint + "/props", 2500);
                        if (!p.isAlive()) break;
                        capabilities(props);
                        update(m.id, "loaded", "");
                        lastUse = System.nanoTime();
                        ready = true;
                        return;
                    }
                } catch (IOException | JsonParseException starting) { /* 503 until ready */ }
                Thread.sleep(250);
            }
            if (!closed.get() && !cancelled.get())
                throw new Problem(503, "llama.cpp could not load this model. Try a smaller model or reduce context size and GPU layers.");
        } catch (IOException ex) {
            throw new Problem(503, "Could not start llama-server. Check its path, dependencies and model folder.");
        } finally {
            if (!ready) {
                stopOwned();
                if (cancelled.get() || closed.get()) update(m.id, "unloaded", "");
                else update(m.id, "failed", "The model could not load. Check memory and model settings.");
            }
        }
    }

    private static HttpURLConnection connect(String url, int timeout) throws IOException {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection(Proxy.NO_PROXY);
        c.setConnectTimeout(1500);
        c.setReadTimeout(timeout);
        c.setInstanceFollowRedirects(false);
        c.setUseCaches(false);
        c.setRequestProperty("Connection", "close");
        return c;
    }

    private static JsonObject getJson(String url, int timeout) throws IOException {
        HttpURLConnection c = connect(url, timeout);
        try {
            if (c.getResponseCode() != 200) throw new IOException("Local engine is not ready.");
            try (InputStream in = c.getInputStream()) {
                return parse(new InputStreamReader(new ByteArrayInputStream(Request.bytes(in, 4 << 20)), StandardCharsets.UTF_8));
            }
        } finally { c.disconnect(); }
    }

    /** llama.cpp accepts URLs and file references as media. Only inline image data may pass. */
    private static void checkMedia(JsonElement node) {
        if (node.isJsonArray()) {
            for (JsonElement entry : node.getAsJsonArray()) checkMedia(entry);
        } else if (node.isJsonObject()) {
            JsonObject object = node.getAsJsonObject();
            for (Map.Entry<String, JsonElement> field : object.entrySet()) {
                String key = field.getKey();
                if (key.equals("image_url")) {
                    String url = field.getValue().isJsonObject() ? str(field.getValue().getAsJsonObject(), "url", "") : str(object, key, "");
                    if (!(url.startsWith("data:image/jpeg;base64,") || url.startsWith("data:image/png;base64,") ||
                            url.startsWith("data:image/gif;base64,") || url.startsWith("data:image/webp;base64,")))
                        throw new Problem(400, "Attach image data directly. External URLs and file references are disabled.");
                }
                if (key.equals("audio_url") || key.equals("video_url") || key.equals("file_url") || key.equals("file_path"))
                    throw new Problem(400, "External files and media URLs are disabled.");
                checkMedia(field.getValue());
            }
        }
    }

    private JsonObject prepare(Model model, JsonObject body, boolean chat) {
        JsonObject request = body.deepCopy();
        request.addProperty("model", model.id);
        checkMedia(request);
        if (!chat) return request;
        JsonObject settings = options(model.id);
        for (String[] pair : new String[][]{{"temperature", "temperature"}, {"topP", "top_p"}, {"topK", "top_k"},
                {"minP", "min_p"}, {"presencePenalty", "presence_penalty"}}) {
            if (settings.has(pair[0]) && !request.has(pair[1])) request.add(pair[1], settings.get(pair[0]));
        }
        String prompt = str(settings, "systemPrompt", "").trim();
        if (!prompt.isEmpty() && request.has("messages") && request.get("messages").isJsonArray()) {
            JsonArray messages = request.getAsJsonArray("messages");
            if (!messages.isEmpty() && messages.get(0).isJsonObject() && "system".equals(str(messages.get(0).getAsJsonObject(), "role", ""))) {
                JsonObject first = messages.get(0).getAsJsonObject();
                first.addProperty("content", prompt + "\n\n" + str(first, "content", ""));
            } else {
                JsonArray combined = new JsonArray();
                combined.add(obj("role", "system", "content", prompt));
                combined.addAll(messages);
                request.add("messages", combined);
            }
        }
        String effort = str(request, "oracle_effort", "auto");
        request.remove("oracle_effort");
        if ("auto".equals(effort)) effort = str(settings, "thinking", "auto");
        if (!"auto".equals(effort) && !effort.isEmpty() && bool(caps, "thinking", true)) {
            JsonObject kwargs = objectIn(request, "chat_template_kwargs");
            kwargs.addProperty("enable_thinking", !"off".equals(effort));
            request.add("chat_template_kwargs", kwargs);
            int index = Arrays.asList("low", "medium", "high").indexOf(effort);
            if (index >= 0) {
                int context = actualContext > 0 ? actualContext : 8192;
                int budget = Math.min(512 << (2 * index), context / (16 >> index));
                request.addProperty("thinking_budget_tokens", Math.max(64, budget));
                request.addProperty("reasoning_budget_message", "\n\nPlease write the answer now.\n");
            }
        }
        request.addProperty("stream", true);
        request.add("stream_options", obj("include_usage", true));
        return request;
    }

    // On Java 8, HttpURLConnection.disconnect can itself block behind an in-progress
    // read. Owning the loopback socket lets the Stop button interrupt the read.
    private static void disconnect(Socket socket) {
        try { socket.close(); } catch (IOException ignored) { }
    }

    private static String headerLine(InputStream in) throws IOException {
        StringBuilder line = new StringBuilder();
        int next;
        while ((next = in.read()) >= 0) {
            if (next == '\n') return line.toString().trim();
            if (line.length() >= 8192) throw new IOException("Header too large.");
            line.append((char)next);
        }
        throw new EOFException("Incomplete engine response.");
    }

    /** Decode HTTP/1.1 body framing. The only peer is the configured loopback engine. */
    static final class LocalResponse extends FilterInputStream {
        String type = "";
        boolean chunked, first = true;
        long remaining = Long.MAX_VALUE;
        LocalResponse(InputStream input) throws IOException {
            super(new BufferedInputStream(input));
            String status = headerLine(in);
            if (!status.matches("HTTP/1\\.[01] [0-9]{3}( .*)?")) throw new IOException("Invalid response.");
            int code = Integer.parseInt(status.substring(9, 12));
            if (code < 200 || code >= 300) throw new Problem(code >= 400 && code < 500 ? code : 502,
                    "The local model declined this request. Check the context size, media and model settings.");
            for (int count = 0; ; count++) {
                String line = headerLine(in);
                if (line.isEmpty()) break;
                int split = line.indexOf(':');
                if (split < 1 || count >= 100) throw new IOException("Invalid response headers.");
                String value = line.substring(split + 1).trim();
                switch (line.substring(0, split).toLowerCase(Locale.ROOT)) {
                    case "content-type": type = value.toLowerCase(Locale.ROOT); break;
                    case "content-length":
                        if (!value.matches("[0-9]{1,16}")) throw new IOException("Invalid body size.");
                        remaining = Long.parseLong(value);
                        break;
                    case "transfer-encoding":
                        if (!value.equalsIgnoreCase("chunked")) throw new IOException("Unsupported encoding.");
                        chunked = true;
                        break;
                }
            }
            if (chunked) remaining = 0;
        }
        @Override public int read(byte[] buf, int offset, int length) throws IOException {
            if (length == 0) return 0;
            if (chunked && remaining == 0) {
                if (!first && !headerLine(in).isEmpty()) throw new IOException("Bad chunk delimiter.");
                first = false;
                String hex = headerLine(in).split(";", 2)[0].trim();
                if (!hex.matches("[0-9a-fA-F]{1,15}")) throw new IOException("Invalid chunk.");
                remaining = Long.parseLong(hex, 16);
                if (remaining == 0) chunked = false;
            }
            if (remaining == 0) return -1;
            int count = in.read(buf, offset, (int)Math.min(length, remaining));
            if (remaining != Long.MAX_VALUE) {
                if (count < 0) throw new EOFException("Truncated engine response.");
                remaining -= count;
            }
            return count;
        }
        @Override public int read() throws IOException {
            byte[] one = new byte[1];
            return read(one, 0, 1) == -1 ? -1 : one[0] & 255;
        }
        @Override public int available() { return 0; }
    }

    @FunctionalInterface private interface Response {
        void accept(LocalResponse stream) throws IOException;
    }

    private static boolean pictures(JsonObject body) {
        if (!body.has("messages") || !body.get("messages").isJsonArray()) return false;
        for (JsonElement message : body.getAsJsonArray("messages")) {
            if (!message.isJsonObject()) continue;
            JsonElement content = message.getAsJsonObject().get("content");
            if (content != null && content.isJsonArray()) return true;
        }
        return false;
    }

    private void infer(String path, JsonObject body, boolean chat, AtomicBoolean cancelled,
                       Consumer<Machines.Remote> routed, Response readResponse) throws Exception {
        if (closed.get() || cancelled.get()) return;
        Model selected = requested(body);
        Machines.Remote target = selected.remote;
        if (target != null && !chat && routed == null)
            throw new Problem(409, "Choose a local model for this request.");
        if (routed != null && target == null && replying) {
            String stem = selected.file == null ? selected.id : selected.file.getFileName().toString();
            target = machines.overflow(Machines.base(stem), pictures(body));
            if (!replying) target = null;
        }
        if (target != null) {
            if (cancelled.get() || closed.get()) return;
            JsonObject request = prepare(selected,body,chat);
            if (routed != null) routed.accept(target);
            try {
                machines.run(target,request,cancelled,readResponse::accept);
            } catch (IOException | JsonParseException e) {
                if (!closed.get() && !cancelled.get()) throw new Problem(502,"Helper disconnected. Refresh Machines or select a local model.");
            }
            return;
        }
        while (!engineLock.tryLock(100, TimeUnit.MILLISECONDS)) if (closed.get() || cancelled.get()) return;
        Socket connection = null;
        ScheduledFuture<?> stop = null;
        try {
            if (closed.get() || cancelled.get()) return;
            replying = path.equals("/v1/chat/completions");
            load(selected, cancelled);
            if (closed.get() || cancelled.get()) return;
            byte[] content = GSON.toJson(prepare(selected, body, chat)).getBytes(StandardCharsets.UTF_8);
            int port = URI.create(endpoint).getPort();
            Socket socket = new Socket(Proxy.NO_PROXY);
            active = connection = socket;
            socket.connect(new InetSocketAddress("127.0.0.1", port), 1500);
            socket.setSoTimeout(300000);
            stop = watchdog.scheduleWithFixedDelay(() -> {
                if (cancelled.get() || closed.get()) disconnect(socket);
            }, 100, 100, TimeUnit.MILLISECONDS);
            OutputStream out = socket.getOutputStream();
            String headers = "POST " + path + " HTTP/1.1\r\nHost: 127.0.0.1:" + port + "\r\nConnection: close\r\n"
                    + "Content-Type: application/json\r\nContent-Length: " + content.length + "\r\n\r\n";
            out.write(headers.getBytes(StandardCharsets.US_ASCII));
            out.write(content);
            out.flush();
            readResponse.accept(new LocalResponse(socket.getInputStream()));
        } catch (IOException | JsonParseException ex) {
            if (!closed.get() && !cancelled.get()) throw new Problem(502, UNAVAILABLE);
        } finally {
            if (stop != null) stop.cancel(false);
            active = null;
            replying = false;
            if (connection != null) disconnect(connection);
            lastUse = System.nanoTime();
            engineLock.unlock();
        }
    }

    void generate(JsonObject body, Consumer<JsonObject> onChunk, AtomicBoolean cancelled) throws Exception {
        streamChat(body,onChunk,cancelled,true,null);
    }

    void generateRouted(JsonObject body, Consumer<JsonObject> onChunk, AtomicBoolean cancelled, Consumer<Machines.Remote> routed) throws Exception {
        streamChat(body,onChunk,cancelled,true,routed);
    }

    // Paired devices do not inherit private desktop model instructions.
    void generateIsolated(JsonObject body, Consumer<JsonObject> onChunk, AtomicBoolean cancelled) throws Exception {
        streamChat(body,onChunk,cancelled,false,null);
    }

    private void streamChat(JsonObject body, Consumer<JsonObject> onChunk, AtomicBoolean cancelled, boolean preferences, Consumer<Machines.Remote> routed) throws Exception {
        infer("/v1/chat/completions", body, preferences, cancelled, routed, c -> {
            boolean finished = false;
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(c, StandardCharsets.UTF_8))) {
                String line;
                while (!cancelled.get() && (line = reader.readLine()) != null) {
                    if (!line.startsWith("data:")) continue;
                    String data = line.substring(5).trim();
                    if (data.equals("[DONE]")) { finished = true; break; }
                    if (data.isEmpty()) continue;
                    JsonObject chunk = parse(new StringReader(data));
                    if (chunk.has("error")) throw new Problem(502, "The local model could not finish its answer.");
                    if (chunk.has("choices") && chunk.get("choices").isJsonArray()) {
                        for (JsonElement e : chunk.getAsJsonArray("choices")) {
                            if (e.isJsonObject() && !str(e.getAsJsonObject(), "finish_reason", "").isEmpty()) finished = true;
                        }
                    }
                    onChunk.accept(chunk);
                }
            }
            if (!finished && !cancelled.get() && !closed.get()) throw new Problem(502, "The local model stopped before finishing its reply.");
        });
    }

    private synchronized JsonObject listV1(String id) {
        JsonArray data = new JsonArray();
        for (Model m : catalog.values()) {
            JsonObject model = obj("id", m.id, "object", "model", "created", 0, "owned_by", "local");
            if (id.equals(m.id)) return model;
            data.add(model);
        }
        if (!id.isEmpty()) throw new Problem(404, "Model not found.");
        return obj("object", "list", "data", data);
    }

    private void relay(Request r) throws Exception {
        if (r.path.equals("/v1/models") || r.path.startsWith("/v1/models/")) {
            requireMethod(r, "GET");
            r.json(listV1(r.path.equals("/v1/models") ? "" : r.path.substring("/v1/models/".length())));
            return;
        }
        if (!Arrays.asList("/v1/chat/completions", "/v1/completions", "/v1/embeddings", "/v1/responses").contains(r.path))
            throw new Problem(404, "This local model endpoint is not available.");
        requireMethod(r, "POST");
        JsonObject body = r.body();
        boolean helpers = r.path.equals("/v1/chat/completions") && bool(body, "oracle_helpers", false);
        body.remove("oracle_helpers");
        infer(r.path, body, false, new AtomicBoolean(), helpers ? helper -> {} : null, c -> {
            if (c.type.startsWith("text/event-stream")) {
                r.sse();
                OutputStream out = r.exchange.getResponseBody();
                byte[] buffer = new byte[8192];
                for (int n; (n = c.read(buffer)) != -1;) {
                    out.write(buffer, 0, n);
                    out.flush();
                }
            } else {
                r.send(200, "application/json; charset=utf-8", Request.bytes(c, 32 << 20));
            }
        });
    }

    private static void requireMethod(Request r, String expected) {
        if (!expected.equals(r.method)) throw new Problem(405, "Use " + expected + " for this request.");
    }

    private static JsonObject validatedOptions(JsonObject input) {
        JsonObject result = obj();
        for (Map.Entry<String, JsonElement> item : input.entrySet()) {
            String key = item.getKey();
            JsonElement value = item.getValue();
            boolean valid = false;
            switch (key) {
                case "contextSize":
                    int ctx = num(input, key, -2);
                    valid = ctx == -1 || ctx == 0 || (ctx >= 512 && ctx <= 1048576);
                    break;
                case "gpuLayers": valid = str(input, key, "-").matches("auto|all|[0-9]{1,3}"); break;
                case "thinking": valid = str(input, key, "-").matches("auto|on|off"); break;
                case "placement": valid = str(input, key, "-").matches("auto|local"); break;
                case "vision": valid = value.isJsonPrimitive() && value.getAsJsonPrimitive().isBoolean(); break;
                case "systemPrompt":
                    valid = value.isJsonPrimitive() && value.getAsJsonPrimitive().isString() && value.getAsString().length() <= 32000;
                    if (valid && Chats.CREDENTIAL.matcher(value.getAsString()).find())
                        throw new Problem(400, "Remove private credentials before saving model instructions.");
                    break;
                case "topK":
                    int k = num(input, key, -1);
                    valid = k >= 0 && k <= 200;
                    break;
                case "temperature": case "topP": case "minP": case "presencePenalty":
                    if (value.isJsonPrimitive() && value.getAsJsonPrimitive().isNumber()) {
                        double n = value.getAsDouble();
                        valid = n >= ("presencePenalty".equals(key) ? -2 : 0) && n <= (key.endsWith("P") ? 1 : 2);
                    }
                    break;
                default: break;
            }
            if (!valid) throw new Problem(400, "Invalid or unsupported model setting.");
            result.add(key, value);
        }
        return result;
    }

    private synchronized JsonObject changeSettings(JsonObject body, boolean context) throws IOException {
        String id = str(body, "id", "");
        Model model = required(id);
        if (model.remote != null) throw new Problem(409, "Change that model's settings on its own machine.");
        JsonObject updated;
        if (context) {
            updated = options(id);
            updated.add("contextSize", body.get("contextSize"));
        } else {
            if (!body.has("settings") || !body.get("settings").isJsonObject()) throw new Problem(400, "Provide model settings.");
            updated = body.getAsJsonObject("settings");
        }
        JsonObject clean = validatedOptions(updated);
        JsonObject next = prefs.deepCopy();
        next.add(id, clean);
        save(prefsFile, next);
        prefs.add(id, clean);
        if (external.isEmpty() && id.equals(current) && ("loaded".equals(state) || "loading".equals(state))) queueChange(id, false);
        JsonObject description = describe(model);
        return context ? obj("model", description, "notice", "") : description;
    }

    private synchronized JsonObject changeModel(String action, JsonObject body) throws IOException {
        boolean unload = action.equals("unload");
        String id = action.equals("select") ? str(body, "id", "") : current;
        if (machines.remote(id)!=null && !action.equals("select")) throw new Problem(409,"Manage this model on its own machine.");
        if (!unload && required(id).remote == null && binary == null && external.isEmpty()) throw new Problem(503, MISSING);
        if (!external.isEmpty() && !action.equals("select"))
            throw new Problem(409, "Use the app running your local endpoint to reload or unload this model.");
        if (action.equals("select")) {
            JsonObject next = prefs.deepCopy();
            next.addProperty("current", id);
            save(prefsFile, next);
            prefs.addProperty("current", id);
        }
        boolean busy = engineLock.isLocked();
        queueChange(id, unload);
        return obj("ok", true, "notice", busy ? "The change will take effect after the current model finishes." : "");
    }

    private static JsonObject folderEntry(Path p, String kind) {
        return obj("path", p.toString(), "name", p.getFileName() == null ? p.toString() : p.getFileName().toString(), "kind", kind);
    }

    private static JsonObject listing(String path) {
        JsonArray entries = new JsonArray();
        if (path.isEmpty()) {
            for (Path p : Arrays.asList(HOME, HOME.resolve("Documents"), HOME.resolve("Downloads"), HOME.resolve("Desktop")))
                if (Files.isDirectory(p)) entries.add(folderEntry(p, "folder"));
            for (Path p : FileSystems.getDefault().getRootDirectories()) entries.add(folderEntry(p, "drive"));
            return obj("name", "Folders", "path", "", "folders", entries, "parent", null, "usable", false);
        }
        Path dir = localPath(path, true);
        if (!Files.isDirectory(dir)) throw new Problem(400, "Choose a folder on this computer.");
        List<Path> children = new ArrayList<>();
        int count = 0;
        boolean truncated = false;
        try (DirectoryStream<Path> contents = Files.newDirectoryStream(dir)) {
            for (Path child : contents) {
                if (children.size() >= 500) { truncated = true; break; }
                if (Files.isDirectory(child, LinkOption.NOFOLLOW_LINKS)) children.add(child);
                else if (modelFile(child)) count++;
            }
        } catch (IOException | DirectoryIteratorException ex) {
            throw new Problem(403, "Oracle could not read that folder.");
        }
        Collections.sort(children);
        for (Path p : children) entries.add(folderEntry(p, "folder"));
        JsonObject result = folderEntry(dir, "folder");
        result.add("folders", entries);
        result.addProperty("parent", dir.getParent() == null ? "" : dir.getParent().toString());
        result.addProperty("truncated", truncated);
        result.addProperty("models", count);
        result.addProperty("usable", dir.getParent() != null);
        return result;
    }

    private JsonObject findMore() {
        cancelFind.set(false);
        JsonArray found = new JsonArray();
        for (Path path : Arrays.asList(HOME.resolve("Downloads"), HOME.resolve("Documents/Models"),
                HOME.resolve("Models"), HOME.resolve("AppData/Local/nomic.ai/GPT4All"), HOME.resolve("jan/models"))) {
            synchronized (this) { if (folders.contains(path)) continue; }
            List<Model> models = discover(path, cancelFind);
            if (cancelFind.get()) break;
            if (models.isEmpty()) continue;
            JsonArray names = new JsonArray();
            long bytes = 0;
            for (Model m : models) {
                bytes += m.bytes;
                if (names.size() < 3) names.add(m.name);
            }
            found.add(obj("name", path.getFileName().toString(), "path", path.toString(), "app", "", "sizeBytes", bytes,
                    "models", models.size(), "names", names));
        }
        return obj("folders", found, "complete", !cancelFind.get(), "ollama", Files.isDirectory(HOME.resolve(".ollama/models")));
    }

    boolean handle(Request r) throws Exception {
        if (machines.handle(r)) return true;
        if (r.path.startsWith("/v1/")) { relay(r); return true; }
        switch (r.path) {
            case "/api/models": requireMethod(r, "GET"); r.json(models()); return true;
            case "/api/engine":
                requireMethod(r, "GET");
                r.json(obj("status", status().get("engine"), "backends", new JsonArray(), "installed", new JsonArray(), "devices", new JsonArray()));
                return true;
            case "/api/catalog": requireMethod(r, "GET"); r.json(new JsonArray()); return true;
            case "/api/folders/list": requireMethod(r, "POST"); r.json(listing(str(r.body(), "path", ""))); return true;
            case "/api/models/select": case "/api/models/unload": case "/api/models/reload":
                requireMethod(r, "POST");
                r.json(202, changeModel(r.path.substring("/api/models/".length()), r.body()));
                return true;
            case "/api/models/context": case "/api/models/settings":
                requireMethod(r, "POST");
                r.json(changeSettings(r.body(), r.path.endsWith("/context")));
                return true;
            case "/api/models/rescan":
                requireMethod(r, "POST");
                Set<Path> roots;
                synchronized (this) { roots = folders; }
                scan(roots);
                r.json(202, obj("ok", true));
                return true;
            case "/api/models/find":
                requireMethod(r, "POST");
                r.json(findMore());
                return true;
            case "/api/models/find/cancel":
                requireMethod(r, "POST");
                cancelFind.set(true);
                r.json(obj("ok", true));
                return true;
            case "/api/models/download": case "/api/models/download/cancel": case "/api/engine/install":
                throw new Problem(501, "Oracle Java runs installed models. Add your local GGUF folder in Settings.");
            default: return false;
        }
    }

    @Override public void close() {
        if (!closed.compareAndSet(false, true)) return;
        cancelFind.set(true);
        machines.close();
        control.shutdownNow();
        Process p = owned;
        if (p != null) p.destroy();
        Socket c = active;
        if (c != null) disconnect(c);
        watchdog.shutdownNow();
        try {
            if (engineLock.tryLock(3, TimeUnit.SECONDS)) {
                try { stopOwned(); } finally { engineLock.unlock(); }
            }
        } catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        p = owned;
        if (p != null) p.destroyForcibly();
    }
}
