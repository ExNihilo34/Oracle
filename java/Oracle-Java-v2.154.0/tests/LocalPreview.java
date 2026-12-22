package oracle;

import com.google.gson.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.TimeUnit;
import static oracle.Util.*;

/** Optional isolated browser check. Requires -Doracle.models pointing to a small local GGUF.
 * The lifetime is capped and only files in the new scratch directory are used. */
public final class LocalPreview {
    public static void main(String[] args) throws Exception {
        if (args.length != 1 || System.getProperty("oracle.models","").trim().isEmpty())
            throw new IllegalArgumentException("Provide a stop file and -Doracle.models.");
        Path stop = Paths.get(args[0]).toAbsolutePath();
        Path data = Files.createTempDirectory("oracle-local-preview-");
        try {
            String id;
            try (Engine engine = new Engine(data)) {
                id = str(engine.models(),"current","");
                if (id.isEmpty()) throw new IllegalArgumentException("No installed GGUF here.");
            }
            save(data.resolve("models.json"),obj("current",id,id,
                    obj("contextSize",4096,"gpuLayers","0","vision",false,"thinking","off")));
            try (Oracle app = new Oracle(data,Integer.getInteger("oracle.port",18485))) {
                app.start();
                if (Boolean.getBoolean("oracle.testDesktop")) NativeDesktop.open(app);
                System.out.println("Browser preview "+app.url());
                long end = System.nanoTime()+TimeUnit.MINUTES.toNanos(12);
                while (!Files.exists(stop) && System.nanoTime() < end) Thread.sleep(500);
            }
        } finally {
            try (java.util.stream.Stream<Path> paths = Files.walk(data)) {
                for (Path path : paths.sorted(Comparator.reverseOrder()).toArray(Path[]::new))
                    Files.deleteIfExists(path);
            }
        }
        if (Boolean.getBoolean("oracle.testDesktop")) System.exit(0);
    }
}
