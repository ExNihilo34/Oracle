package oracle;

import java.io.File;
import java.io.IOException;
import java.net.URISyntaxException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.Paths;

/** A manual desktop shortcut only. There is no server route or message handoff. */
final class TrinityLauncher {
    private static final java.util.regex.Pattern RELEASE = java.util.regex.Pattern.compile("Trinity-v2[.](0|[1-9][0-9]{0,5})[.](0|[1-9][0-9]{0,5})");
    private static Process launched;
    private TrinityLauncher() {}

    private static Path location() throws URISyntaxException {
        return Paths.get(Oracle.class.getProtectionDomain().getCodeSource().getLocation().toURI());
    }

    private static Path current(Path parent)throws IOException {
        long best=-1;
        Path result=null;
        try(java.nio.file.DirectoryStream<Path> folders=Files.newDirectoryStream(parent,"Trinity-v*")){
            for(Path sibling:folders){
                String name=sibling.getFileName().toString();
                java.util.regex.Matcher version=RELEASE.matcher(name);
                long order;
                if(version.matches())order=1L+Long.parseLong(version.group(1))*1000000L+Long.parseLong(version.group(2));
                else if("Trinity-v1.1.0".equals(name))order=0;
                else continue;
                if(order<=best)continue;
                Path jar=sibling.resolve(name+".jar");
                if(!Files.isDirectory(sibling,LinkOption.NOFOLLOW_LINKS) || !Files.isRegularFile(jar,LinkOption.NOFOLLOW_LINKS))continue;
                try{
                    if(!jar.toRealPath().equals(jar))continue;
                    try(java.util.jar.JarFile archive=new java.util.jar.JarFile(jar.toFile(),false)){
                        if(archive.getJarEntry("trinity/Trinity.class")==null || archive.getManifest()==null ||
                                !"trinity.Trinity".equals(archive.getManifest().getMainAttributes().getValue("Main-Class")))continue;
                    }
                }catch(IOException ignored){continue;}
                result=jar;best=order;
            }
        }
        return result;
    }

    static ProcessBuilder command(Path oracleJar) throws IOException {
        if (!Files.isRegularFile(oracleJar, LinkOption.NOFOLLOW_LINKS)) return null;
        Path folder = oracleJar.toRealPath().getParent();
        if (folder == null || folder.getParent() == null) return null;
        Path jar = current(folder.getParent());
        if(jar==null)return null;
        Path sibling = jar.getParent();
        boolean windows = File.separatorChar == '\\';
        Path java = Paths.get(System.getProperty("java.home"), "bin", windows ? "javaw.exe" : "java");
        if (!Files.isRegularFile(java)) return null;
        ProcessBuilder builder = new ProcessBuilder(java.toString(), "-Xmx1024m", "-Dfile.encoding=UTF-8",
                "-Dswing.aatext=true", "-Dawt.useSystemAAFontSettings=on", "-jar", jar.toString());
        builder.directory(sibling.toFile());
        // Leave Oracle's process arguments, profile overrides and private environment behind.
        builder.environment().keySet().removeIf(k -> !k.matches("(?i)SystemRoot|WINDIR|PATH|TEMP|TMP|TMPDIR"
                + "|USERPROFILE|APPDATA|LOCALAPPDATA|ProgramData|ProgramFiles|HOME|LANG|DISPLAY|XAUTHORITY"));
        builder.redirectErrorStream(true).redirectOutput(new File(windows ? "NUL" : "/dev/null"));
        return builder;
    }

    static boolean available() {
        try { return command(location()) != null; }
        catch (IOException | URISyntaxException | RuntimeException ignored) { return false; }
    }

    static synchronized String launch() {
        if (launched != null && launched.isAlive()) return "Trinity is already open in its own window.";
        try {
            ProcessBuilder builder = command(location());
            if (builder != null) {
                launched = builder.start();
                launched.getOutputStream().close();
                return "Opening Trinity in its own window…";
            }
        } catch (IOException | URISyntaxException | RuntimeException ignored) { }
        throw new Problem(503, "Could not open Trinity. Check its installation next to Oracle.");
    }
}
