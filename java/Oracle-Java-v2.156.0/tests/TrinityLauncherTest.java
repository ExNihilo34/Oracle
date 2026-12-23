package oracle;

import java.io.File;
import java.nio.file.*;
import java.util.Arrays;

/** Inspect the launch command only. Never start an application. */
public final class TrinityLauncherTest {
    private static void check(boolean yes) { if (!yes) throw new AssertionError(); }
    private static Path install(Path parent,String name)throws Exception{
        Path file=Files.createDirectory(parent.resolve(name)).resolve(name+".jar");
        create(file);return file;
    }
    private static void create(Path file)throws Exception{
        java.util.jar.Manifest mf=new java.util.jar.Manifest();
        mf.getMainAttributes().putValue("Manifest-Version","1.0");
        mf.getMainAttributes().putValue("Main-Class","trinity.Trinity");
        try(java.util.jar.JarOutputStream zip=new java.util.jar.JarOutputStream(Files.newOutputStream(file),mf)){
            zip.putNextEntry(new java.util.jar.JarEntry("trinity/Trinity.class"));zip.closeEntry();
        }
    }
    public static void main(String[] args) throws Exception {
        Path root = Files.createTempDirectory("oracle shortcut ").toRealPath();
        Path oracle = root.resolve("Oracle-Java-v"+Oracle.VERSION);
        Path trinity = root.resolve("Trinity-v1.1.0");
        Path app = oracle.resolve("Oracle-Java-v"+Oracle.VERSION+".jar");
        Path jar = trinity.resolve("Trinity-v1.1.0.jar");
        try {
            Files.createDirectory(oracle);
            Files.createFile(app);
            check(TrinityLauncher.command(app) == null);
            Files.createDirectory(trinity);
            check(TrinityLauncher.command(app) == null);
            Files.createFile(jar);check(TrinityLauncher.command(app)==null);
            create(jar);
            ProcessBuilder cmd = TrinityLauncher.command(app);
            String java = Paths.get(System.getProperty("java.home"), "bin",
                    File.separatorChar == '\\' ? "javaw.exe" : "java").toString();
            check(cmd.command().equals(Arrays.asList(java, "-Xmx1024m", "-Dfile.encoding=UTF-8",
                    "-Dswing.aatext=true", "-Dawt.useSystemAAFontSettings=on", "-jar", jar.toString())));
            check(cmd.directory().toPath().equals(trinity));
            check(!cmd.environment().containsKey("JAVA_TOOL_OPTIONS"));
            check(TrinityLauncher.command(oracle) == null);
            java.util.List<Path> jars=new java.util.ArrayList<>();
            try{
                for(String name:new String[]{"Trinity-v2.9.0","Trinity-v2.10.0","Trinity-v2.10.2","Trinity-v2.15.0-beta","Trinity-v2.33.0","Trinity-v2.011.0","Trinity-v3.0.0"})
                    jars.add(install(root,name));
                Files.write(jars.get(4),new byte[0]);
                check(TrinityLauncher.command(app).command().contains(jars.get(2).toString()));
            }finally{
                for(Path file:jars){Files.deleteIfExists(file);Files.deleteIfExists(file.getParent());}
            }
        } finally {
            Files.deleteIfExists(jar);
            Files.deleteIfExists(trinity);
            Files.deleteIfExists(app);
            Files.deleteIfExists(oracle);
            Files.deleteIfExists(root);
        }
        System.out.println("Optional Trinity shortcut passed.");
    }
}
