package oracle;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.Base64;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;
import javax.swing.SwingUtilities;

/** One explicit Windows desktop speech operation. The fixed scripts never contain user data. */
final class VoiceSession {
    private static final String SETUP =
            "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; Add-Type -AssemblyName System.Speech; ";
    static final String SAY = SETUP +
            "$v=New-Object System.Speech.Synthesis.SpeechSynthesizer; try {" +
            "$v.Rate=[int][Console]::ReadLine(); " +
            "$text=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::ReadLine())); " +
            "$v.SetOutputToDefaultAudioDevice(); [Console]::WriteLine('READY'); $v.Speak($text) " +
            "} finally { $v.Dispose() }";
    static final String LISTEN = SETUP +
            "$r=New-Object System.Speech.Recognition.SpeechRecognitionEngine; try {" +
            "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); " +
            "$r.SetInputToDefaultAudioDevice(); $clock=[Diagnostics.Stopwatch]::StartNew(); " +
            "[Console]::WriteLine('READY'); while($clock.Elapsed.TotalSeconds -lt 90) {" +
            "$p=$r.Recognize([TimeSpan]::FromSeconds(6)); " +
            // Even correct short phrases can have low confidence. Show them for manual review.
            "if($null -ne $p -and ![String]::IsNullOrWhiteSpace($p.Text)) {" +
            "[Console]::WriteLine([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($p.Text))) } " +
            "} } finally { $r.Dispose() }";

    private final Consumer<String> phrase, done;
    private final Runnable ready;
    private volatile boolean cancelled;
    private volatile Process process;

    VoiceSession(Runnable ready,Consumer<String> phrase,Consumer<String> done) {
        this.ready=ready; this.phrase=phrase; this.done=done;
    }

    static Path executable() {
        String system=System.getenv("SystemRoot");
        if (!System.getProperty("os.name","").startsWith("Windows") || system==null) return null;
        Path path=Paths.get(system,"System32","WindowsPowerShell","v1.0","powershell.exe");
        return path.isAbsolute() && Files.isRegularFile(path) ? path : null;
    }

    static boolean safe(String value) {
        return value!=null && !Chats.CREDENTIAL.matcher(value).find()
                && !value.matches("(?is).*\\b(?:api[ _-]?key|password|passcode|secret|access[ _-]?token)\\s*(?:is|=|:).*");
    }

    static String speakable(String source) {
        if (source==null || source.length()>32000 || !safe(source)) return "";
        StringBuilder clean=new StringBuilder();
        boolean fence=false;
        for (String line : source.split("\\R")) {
            String s=line.trim();
            if (s.startsWith("```") || s.startsWith("~~~")) { fence=!fence; continue; }
            if (fence || s.isEmpty()) continue;
            s=s.replaceAll("`[^`]*`"," ").replaceAll("!?\\[([^\\]]{1,512})\\]\\([^)]*\\)","$1")
                    .replaceAll("(?i)\\b(?:https?://|www\\.)\\S+"," ")
                    .replaceAll("^[#>+* -]+","").replace("**","").replace("__","");
            clean.append(s).append(' ');
        }
        return clean.toString().replaceAll("\\s+"," ").trim();
    }

    static String encode(String text) {
        return Base64.getEncoder().encodeToString(text.getBytes(StandardCharsets.UTF_8));
    }
    static String decode(String line) {
        if (line.length()>32000) return "";
        try {
            String phrase=new String(Base64.getDecoder().decode(line),StandardCharsets.UTF_8).trim();
            return safe(phrase)?phrase:"";
        } catch(IllegalArgumentException invalid) { return ""; }
    }

    void start(String words,int speed) {
        Thread worker=new Thread(() -> perform(words,Math.max(-5,Math.min(5,speed))),"Oracle local speech");
        worker.setDaemon(true); worker.start();
    }
    private void perform(String words,int speed) {
        boolean listen=words==null;
        String error=listen ? "Check the Windows speech language and microphone access."
                : "Check that a Windows desktop voice and audio output are available.";
        Thread shutdown=new Thread(this::stop,"Stop Oracle speech");
        boolean registered=false;
        try {
            Path shell=executable();
            if(shell==null || cancelled || (!listen && (words.isEmpty() || !safe(words)))) return;
            Runtime.getRuntime().addShutdownHook(shutdown);
            registered=true;
            Process child=new ProcessBuilder(shell.toString(),"-NoLogo","-NoProfile","-NonInteractive",
                    "-WindowStyle","Hidden","-Command",listen?LISTEN:SAY)
                    .redirectError(ProcessBuilder.Redirect.to(new File("NUL"))).start();
            process=child;
            if(cancelled) return;
            try(OutputStream in=child.getOutputStream()) {
                if(!listen) in.write((speed+"\n"+encode(words)+"\n").getBytes(StandardCharsets.US_ASCII));
            }
            // Hard timeout also covers a speech provider that never returns from Recognize.
            Thread reader=new Thread(() -> receive(child,listen),"Oracle speech results");
            reader.setDaemon(true); reader.start();
            if(child.waitFor(listen?105:1200,TimeUnit.SECONDS)) {
                reader.join(1000);
                if(child.exitValue()==0) error="";
            } else error="Voice session timed out. You can start another one.";
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        } catch (IOException | RuntimeException failed) {
            // Do not show system output, transcript text or engine diagnostics.
        } finally {
            terminate();
            if(registered) try { Runtime.getRuntime().removeShutdownHook(shutdown); }
            catch(IllegalStateException ignored) {}
            final String result=cancelled?"":error;
            SwingUtilities.invokeLater(() -> done.accept(result));
        }
    }
    private void receive(Process child,boolean listen) {
        try(BufferedReader r=new BufferedReader(new InputStreamReader(child.getInputStream(),StandardCharsets.US_ASCII))) {
            if (!"READY".equals(r.readLine())) return;
            SwingUtilities.invokeLater(() -> { if(!cancelled) ready.run(); });
            if(listen) for(String line;!cancelled && (line=r.readLine())!=null;) {
                String text=decode(line);
                if(!text.isEmpty()) SwingUtilities.invokeLater(() -> { if(!cancelled) phrase.accept(text); });
            }
        } catch(IOException stopped) { }
    }
    private void terminate() {
        Process child=process;
        if(child!=null && child.isAlive()) child.destroyForcibly();
    }
    void stop() { cancelled=true; terminate(); }
}
