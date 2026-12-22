package oracle;

import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.jar.*;

/** Prevent version updates from silently changing unrelated dependency or launcher names. */
public final class BundleTest {
    private static void require(boolean condition){if(!condition)throw new AssertionError("Release identity or contents mismatch");}
    public static void main(String[] args)throws Exception{
        String version=Oracle.VERSION;
        Path app=Paths.get(Oracle.class.getProtectionDomain().getCodeSource().getLocation().toURI());
        Path root=app.getParent();
        require(app.getFileName().toString().equals("Oracle-Java-v"+version+".jar"));
        try(JarFile archive=new JarFile(app.toFile())){
            Attributes keys=archive.getManifest().getMainAttributes();
            require(version.equals(keys.getValue("Implementation-Version")));
            require("oracle.Oracle".equals(keys.getValue("Main-Class")));
            for(String path:keys.getValue("Class-Path").trim().split(" +"))
                require(path.startsWith("lib/") && !path.contains("..") && Files.isRegularFile(root.resolve(path)));
            require(archive.getEntry("web/index.html")!=null && archive.getEntry("oracle/NativeDesktop.class")!=null);
            Enumeration<JarEntry> entries=archive.entries();
            while(entries.hasMoreElements()){
                String name=entries.nextElement().getName();
                require(name.startsWith("oracle/")||name.startsWith("META-INF/")||name.startsWith("web/"));
                require(!name.endsWith(".gguf") && !name.endsWith(".exe") && !name.endsWith("Test.class"));
            }
        }
        String launcher=new String(Files.readAllBytes(root.resolve("Start Oracle Java v"+version+".cmd")),StandardCharsets.UTF_8);
        require(launcher.contains(app.getFileName().toString()) && launcher.contains("jre1.8.0_321"));
        for(String file:new String[]{"README.md","TESTING.md","web/sw.js"})
            require(new String(Files.readAllBytes(root.resolve(file)),StandardCharsets.UTF_8).contains("v"+version));
        System.out.println("Release version, launcher, dependencies, web cache and package boundary passed.");
    }
}
