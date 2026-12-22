package oracle;

import java.io.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;

/** Launch an isolated Java 8 VM per offline suite, retaining ordered diagnostics. */
public final class TestRunner {
    private static boolean run(String name,Path scratch)throws Exception{
        if(!name.matches("[A-Za-z0-9]+Test"))throw new IllegalArgumentException("Unexpected suite");
        String executable=File.separatorChar=='\\'?"java.exe":"java";
        String runtime=Paths.get(System.getProperty("java.home"),"bin",executable).toString();
        Path log=scratch.resolve(name+".log");
        Process child=new ProcessBuilder(runtime,"-Djava.awt.headless=true","-Doracle.web.offline=true",
                "-Dfile.encoding=UTF-8","-Djava.io.tmpdir="+scratch,"-Dpdfbox.fontcache="+scratch,
                "-cp",System.getProperty("java.class.path"),"oracle."+name)
                .redirectErrorStream(true).redirectOutput(log.toFile()).start();
        try{
            if(!child.waitFor(120,TimeUnit.SECONDS))return false;
            return child.exitValue()==0;
        }finally{
            if(child.isAlive()){child.destroyForcibly();child.waitFor(3,TimeUnit.SECONDS);}
        }
    }
    public static void main(String[] args)throws Exception{
        int limit=Integer.parseInt(args[0]);
        if(limit<1 || limit>4 || args.length<2)throw new IllegalArgumentException("Test limits");
        Path temp=Paths.get(System.getProperty("java.io.tmpdir"));
        ExecutorService workers=Executors.newFixedThreadPool(limit);
        Map<String,Future<Boolean>> results=new LinkedHashMap<>();
        try{
            for(int i=1;i<args.length;i++){
                String name=args[i];
                if(!name.matches("[A-Za-z0-9]+Test") || results.containsKey(name))throw new IllegalArgumentException("Suite list");
                results.put(name,workers.submit(()->run(name,temp)));
            }
            boolean ok=true;
            for(Map.Entry<String,Future<Boolean>> row:results.entrySet()){
                String name=row.getKey();
                boolean passed=row.getValue().get();
                System.out.println((passed?"Passed ":"FAILED ")+name);
                Path log=temp.resolve(name+".log");
                if(Files.isRegularFile(log))Files.copy(log,System.out);
                ok&=passed;
            }
            if(!ok)throw new AssertionError("One or more offline suites failed or timed out");
        }finally{
            workers.shutdownNow();
            workers.awaitTermination(5,TimeUnit.SECONDS);
        }
    }
}
