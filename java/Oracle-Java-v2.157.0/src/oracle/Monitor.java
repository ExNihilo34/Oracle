package oracle;

import com.google.gson.*;
import java.io.*;
import java.lang.management.ManagementFactory;
import java.lang.management.OperatingSystemMXBean;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import static oracle.Util.*;

/**
 * One local inventory at startup. New readings are requested only by the open
 * Monitor panel, coalesced across tabs and taken on a single background worker.
 * No process lists, device identifiers, user names or chat text are collected.
 */
final class Monitor implements AutoCloseable {
    private static final long MIB = 1024L * 1024;
    private static final String MACHINE = "Local computer";
    private static final String GPU_FIELDS = "memory.total,memory.used,memory.free,utilization.gpu,driver_version,compute_cap,name";
    private static final Pattern PROCESSOR = Pattern.compile("(?im)^\\s*ProcessorNameString\\s+REG_SZ\\s+([^\\r\\n]{1,180})");
    private static final Pattern CORES = Pattern.compile("(?i)\\b(\\d{1,3})[- ]Core Processor\\b");
    private final OperatingSystemMXBean os = ManagementFactory.getOperatingSystemMXBean();
    private final String platform = File.separatorChar == '\\' ? "windows"
            : os.getName().toLowerCase(Locale.ROOT).contains("mac") ? "macos" : "linux";
    private final Engine engine;
    private final Path system32;
    private final ExecutorService worker = Executors.newSingleThreadExecutor(r -> {
        Thread thread = new Thread(r, "Oracle hardware readings");
        thread.setDaemon(true);
        return thread;
    });
    private volatile Process child;
    private volatile boolean closed;
    private volatile Snapshot snapshot;
    private Future<?> pending;
    private String processor;
    private JsonArray knownCards = new JsonArray();
    volatile Chats chats;

    Monitor(Engine engine) { this(engine, true); }

    Monitor(Engine engine, boolean nativeTools) {
        this.engine = engine;
        system32 = nativeTools && platform.equals("windows") ? windowsTools() : null;
        processor = System.getenv("PROCESSOR_IDENTIFIER");
        if (processor == null || processor.trim().isEmpty()) processor = os.getArch();
        snapshot = new Snapshot(inventory(0, 0), obj("cpu", obj("threads", os.getAvailableProcessors()),
                "ram", obj(), "gpus", new JsonArray()), 0);
        refresh();
    }

    private static final class Snapshot {
        final JsonObject hardware, live;
        final long time;
        Snapshot(JsonObject hardware, JsonObject live, long time) {
            this.hardware = hardware;
            this.live = live;
            this.time = time;
        }
    }

    private static Path windowsTools() {
        String root = System.getenv("SystemRoot");
        if (root == null || !root.matches("(?i)[a-z]:\\\\.+")) return null;
        try { return Paths.get(root, "System32"); }
        catch (InvalidPathException ignored) { return null; }
    }

    /** Direct executable and piped handles. No shell, terminal, inherited secrets or log files. */
    private String query(String executable, String... arguments) {
        if (closed || system32 == null) return "";
        Path path = system32.resolve(executable);
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) return "";
        List<String> command = new ArrayList<>();
        command.add(path.toString());
        Collections.addAll(command, arguments);
        ProcessBuilder pb = new ProcessBuilder(command).directory(system32.toFile());
        pb.environment().clear();
        pb.environment().put("SystemRoot", system32.getParent().toString());
        pb.environment().put("WINDIR", system32.getParent().toString());
        pb.environment().put("PATH", system32.toString());
        // NVML resolves the installed driver relative to Program Files.
        String programFiles = System.getenv("ProgramFiles");
        if (programFiles != null) pb.environment().put("ProgramFiles", programFiles);
        Process p = null;
        try {
            child = p = pb.start();
            p.getOutputStream().close();
            if (closed || !p.waitFor(1200, TimeUnit.MILLISECONDS) || p.exitValue() != 0) return "";
            try (InputStream stream = p.getInputStream()) {
                return new String(Request.bytes(stream, 16384), StandardCharsets.UTF_8);
            }
        } catch (IOException | SecurityException | Problem ignored) {
            return "";
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return "";
        } finally {
            if (p != null) {
                if (p.isAlive()) p.destroyForcibly();
                try { p.getErrorStream().close(); } catch (IOException ignored) { }
                try { p.getInputStream().close(); } catch (IOException ignored) { }
            }
            child = null;
        }
    }

    private static Long mib(String value) {
        return value.matches("[0-9]{1,9}") ? Long.parseLong(value) * MIB : null;
    }

    /** Unavailable utilization or memory remains unknown, never a false zero. */
    static JsonArray cards(String csv) {
        JsonArray cards = new JsonArray();
        for (String row : csv.split("\\r?\\n")) {
            String[] fields = row.split(",", 7);
            if (fields.length != 7) continue;
            for (int i = 0; i < fields.length; i++) fields[i] = fields[i].trim();
            String name = fields[6].replaceAll("^\\\"|\\\"$", "");
            if (name.isEmpty() || name.length() > 180 || !fields[4].matches("[0-9.]{1,24}")) continue;
            Long total = mib(fields[0]), used = mib(fields[1]), free = mib(fields[2]);
            if (total != null && used != null && used > total) used = null;
            if (total != null && free != null && free > total) free = null;
            Integer percent = fields[3].matches("[0-9]{1,3}") ? Integer.parseInt(fields[3]) : null;
            if (percent != null && percent > 100) percent = null;
            cards.add(obj("name", name, "vendor", "nvidia", "shared", false, "percent", percent,
                    "totalBytes", total == null ? 0L : total, "usedBytes", used,
                    "freeBytes", free == null ? 0L : free, "driver", fields[4],
                    "computeCap", fields[5].matches("[0-9.]{1,8}") ? fields[5] : ""));
        }
        return cards;
    }

    private JsonArray graphics() {
        JsonArray sampled = cards(query("nvidia-smi.exe", "--query-gpu=" + GPU_FIELDS, "--format=csv,noheader,nounits"));
        if (!sampled.isEmpty()) {
            JsonArray inventory = new JsonArray();
            for (JsonElement e : sampled) {
                JsonObject card = e.getAsJsonObject();
                inventory.add(obj("vendor", "nvidia", "name", card.get("name"), "vramBytes", card.get("totalBytes"),
                        "freeBytes", card.get("freeBytes"), "integrated", false, "driver", card.get("driver"),
                        "computeCap", card.get("computeCap")));
            }
            knownCards = inventory;
        } else {
            for (JsonElement e : knownCards) {
                JsonObject card = e.getAsJsonObject();
                sampled.add(obj("vendor", "nvidia", "name", card.get("name"), "shared", false,
                        "totalBytes", card.get("vramBytes"), "usedBytes", null, "percent", null));
            }
        }
        return sampled;
    }

    private JsonObject inventory(long total, long free) {
        StringJoiner description = new StringJoiner(" · ");
        description.add(os.getName()).add(processor).add(os.getAvailableProcessors() + " CPU threads");
        if (total > 0) description.add(Math.round(total / (1024.0 * MIB)) + " GB RAM");
        for (JsonElement item : knownCards) {
            JsonObject gpu = item.getAsJsonObject();
            long vram = gpu.get("vramBytes").getAsLong();
            description.add(str(gpu, "name", "") + (vram > 0 ? " (" + Math.round(vram / (1024.0 * MIB)) + " GB)" : ""));
        }
        JsonObject hardware = obj("text", description.toString(), "os", os.getName(), "cpu", processor,
                "threads", os.getAvailableProcessors(), "ramBytes", total, "ramFreeBytes", free,
                "gpus", knownCards, "recommendedBackend", knownCards.isEmpty() ? "cpu" : "cuda", "detectedAt", now());
        Matcher cores = CORES.matcher(processor);
        if (cores.find()) hardware.addProperty("cores", Integer.parseInt(cores.group(1)));
        return hardware;
    }

    private void measure() {
        if (snapshot.time == 0) {
            Matcher cpuName = PROCESSOR.matcher(query("reg.exe", "query",
                    "HKLM\\HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0", "/v", "ProcessorNameString"));
            if (cpuName.find()) processor = cpuName.group(1).trim();
        }
        long total = 0, free = 0;
        Double percent = null;
        if (os instanceof com.sun.management.OperatingSystemMXBean) {
            com.sun.management.OperatingSystemMXBean bean = (com.sun.management.OperatingSystemMXBean) os;
            try {
                total = Math.max(0, bean.getTotalPhysicalMemorySize());
                free = Math.max(0, Math.min(total, bean.getFreePhysicalMemorySize()));
                double load = bean.getSystemCpuLoad();
                if (load >= 0 && load <= 1) percent = Math.round(load * 1000) / 10.0;
            } catch (RuntimeException ignored) { /* A restricted JVM can omit hardware counters. */ }
        }
        JsonArray gpus = graphics();
        JsonObject live = obj("at", System.currentTimeMillis() / 1000.0, "v", 1, "name", MACHINE,
                "os", platform, "version", Oracle.VERSION, "ram", obj("totalBytes", total, "usedBytes", total - free),
                "cpu", obj("percent", percent, "threads", os.getAvailableProcessors()), "gpus", gpus);
        snapshot = new Snapshot(inventory(total, free), live, System.nanoTime());
    }

    private synchronized Future<?> refresh() {
        if (closed) return null;
        if (pending != null && !pending.isDone()) return pending;
        if (snapshot.time != 0 && System.nanoTime() - snapshot.time < TimeUnit.SECONDS.toNanos(1)) return null;
        pending = worker.submit(this::measure);
        return pending;
    }

    JsonObject hardware() { return snapshot.hardware.deepCopy(); }

    private JsonArray jobs() {
        Chats source = chats;
        return source == null ? new JsonArray() : source.monitorJobs();
    }

    private JsonObject models() {
        JsonArray loaded = new JsonArray(), replies = new JsonArray();
        if (engine != null) {
            JsonObject model = engine.status().getAsJsonObject("model");
            String state = str(model, "state", "unloaded");
            if (state.equals("loaded") || state.equals("loading") || state.equals("sleeping")) {
                JsonObject row = obj("state", state, "id", str(model, "id", ""), "name", str(model, "name", ""));
                if (state.equals("loading") && model.has("progress")) row.add("progress", model.get("progress"));
                loaded.add(row);
            }
        }
        for (JsonElement item : jobs()) {
            JsonObject job = item.getAsJsonObject();
            if (!str(job, "state", "").equals("writing")) continue;
            JsonObject reply = obj("phase", str(job, "phase", "writing"), "machine", "",
                    "model", str(job, "model", ""), "name", str(job, "modelName", ""));
            if (job.has("tokensPerSecond")) reply.add("tokensPerSecond", job.get("tokensPerSecond"));
            replies.add(reply);
        }
        return obj("loaded", loaded, "replies", replies, "forOthers", 0, "lentTo", new JsonArray(), "last", null);
    }

    JsonObject reading() throws InterruptedException {
        Future<?> update = refresh();
        // Never hold up the app status feed. Even the monitor request itself waits
        // only briefly before falling back to the most recent completed sample.
        if (update != null) {
            try { update.get(250, TimeUnit.MILLISECONDS); }
            catch (TimeoutException | ExecutionException | CancellationException ignored) { }
        }
        Snapshot sample = snapshot;
        JsonObject machine = obj("id", "local", "name", MACHINE, "os", platform, "self", true);
        if (sample.time == 0 || System.nanoTime() - sample.time > TimeUnit.SECONDS.toNanos(10)) {
            machine.addProperty("state", "waiting");
            machine.addProperty("text", "Checking this computer…");
        } else {
            JsonObject live = sample.live.deepCopy();
            live.add("models", models());
            machine.addProperty("state", "ok");
            machine.add("live", live);
        }
        JsonArray machines = new JsonArray();
        machines.add(machine);
        return obj("machines", machines);
    }

    boolean handle(Request r) throws Exception {
        if (!r.path.equals("/api/monitor") && !r.path.equals("/api/jobs") && !r.path.equals("/api/shared")) return false;
        if (!r.method.equals("GET")) throw new Problem(405, "Use GET to read the monitor.");
        switch (r.path) {
            case "/api/jobs": r.json(obj("jobs", jobs(), "machine", MACHINE, "shareWork", engine==null?"off":engine.machines.mode())); break;
            case "/api/shared": r.json(obj("on", false, "available", false)); break;
            default: r.json(reading());
        }
        return true;
    }

    @Override public synchronized void close() {
        if (closed) return;
        closed = true;
        worker.shutdownNow();
        Process p = child;
        if (p != null && p.isAlive()) p.destroyForcibly();
    }
}
