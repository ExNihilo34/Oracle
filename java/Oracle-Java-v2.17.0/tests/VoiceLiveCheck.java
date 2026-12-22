package oracle;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.concurrent.TimeUnit;

/**
 * Optional Windows integration check with a synthetic phrase. All wave audio stays in
 * a MemoryStream. Input and output devices, user documents and the network are unused.
 */
public final class VoiceLiveCheck {
    private static final String PHRASE="blue mountain";
    private static final String SCRIPT=
            "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; " +
            "$step='library'; $v=$null; $r=$null; $mem=$null; try { " +
            "Add-Type -AssemblyName System.Speech; " +
            "$step='installed-recognizers'; " +
            "$installed=[System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers(); " +
            "[Console]::WriteLine('Recognizers '+$installed.Count); " +
            "if($installed.Count -lt 1){throw 'missing'}; " +
            "$step='default-recognizer'; $r=New-Object System.Speech.Recognition.SpeechRecognitionEngine; " +
            "[Console]::WriteLine('Language '+$r.RecognizerInfo.Culture.Name); " +
            "$step='synthesizer'; $v=New-Object System.Speech.Synthesis.SpeechSynthesizer; " +
            "[Console]::WriteLine('Voices '+$v.GetInstalledVoices().Count); " +
            "$step='in-memory-synthesis'; $mem=New-Object System.IO.MemoryStream; $v.SetOutputToWaveStream($mem); " +
            "$v.Rate=[int][Console]::ReadLine(); " +
            "$text=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::ReadLine())); " +
            "$v.Speak($text); $v.SetOutputToNull(); " +
            "[Console]::WriteLine('WaveBytes '+$mem.Length); if($mem.Length -lt 1024){throw 'silence'}; " +
            "$step='grammar'; $choices=New-Object System.Speech.Recognition.Choices; " +
            "$choices.Add('silver river'); $choices.Add('blue mountain'); $choices.Add('orange garden'); " +
            "$builder=New-Object System.Speech.Recognition.GrammarBuilder; $builder.Culture=$r.RecognizerInfo.Culture; " +
            "$builder.Append($choices); $grammar=New-Object System.Speech.Recognition.Grammar($builder); " +
            "$r.LoadGrammar($grammar); " +
            "$step='recognition'; $mem.Position=0; $r.SetInputToWaveStream($mem); " +
            "$p=$r.Recognize([TimeSpan]::FromSeconds(5)); if($null -eq $p){throw 'unrecognized'}; " +
            "[Console]::WriteLine('ConfidencePct '+[int]($p.Confidence*100)); " +
            "if($p.Confidence -lt 0.35){throw 'low-confidence'}; " +
            "[Console]::WriteLine('Result '+[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($p.Text))); " +
            "$step='dictation'; $r.SetInputToNull(); $r.UnloadAllGrammars(); " +
            "$r.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar)); " +
            "$mem.Position=0; $r.SetInputToWaveStream($mem); $d=$r.Recognize([TimeSpan]::FromSeconds(5)); " +
            "if($null -eq $d){[Console]::WriteLine('Dictation unrecognized')} else {" +
            "[Console]::WriteLine('DictationConfidencePct '+[int]($d.Confidence*100)); " +
            "if($d.Text.TrimEnd([char[]]'.!?, ') -eq $text){[Console]::WriteLine('Dictation matched')} " +
            "else {[Console]::WriteLine('Dictation differs')} } " +
            "} catch { [Console]::WriteLine('Failed '+$step+' '+$_.Exception.GetType().Name); exit 1 } " +
            "finally {if($null -ne $r){$r.Dispose()};if($null -ne $v){$v.Dispose()};if($null -ne $mem){$mem.Dispose()}}";

    public static void main(String[] args) throws Exception {
        Path shell=VoiceSession.executable();
        if(shell==null)throw new AssertionError("Windows desktop PowerShell required.");
        Process speech=new ProcessBuilder(shell.toString(),"-NoLogo","-NoProfile","-NonInteractive",
                "-WindowStyle","Hidden","-Command",SCRIPT).redirectError(ProcessBuilder.Redirect.to(new File("NUL"))).start();
        try {
            try(OutputStream out=speech.getOutputStream()) {
                out.write(("0\n"+VoiceSession.encode(PHRASE)+"\n").getBytes(StandardCharsets.US_ASCII));
            }
            if(!speech.waitFor(40,TimeUnit.SECONDS))throw new AssertionError("Local speech check timed out.");
            boolean recognized=false;
            try(BufferedReader lines=new BufferedReader(new InputStreamReader(speech.getInputStream(),StandardCharsets.US_ASCII))) {
                for(String line;(line=lines.readLine())!=null;) {
                    if(line.startsWith("Result ")) recognized=PHRASE.equalsIgnoreCase(VoiceSession.decode(line.substring(7)));
                    else if(line.matches("(Recognizers|Voices|WaveBytes|ConfidencePct|DictationConfidencePct) [0-9]+|Language [a-zA-Z-]+|Dictation (matched|differs|unrecognized)|Failed [a-z-]+ [a-zA-Z]+"))
                        System.out.println(line);
                }
            }
            if(!recognized || speech.exitValue()!=0)throw new AssertionError("Windows speech round trip did not complete.");
            System.out.println("Windows speech round trip passed using an in-memory wave and three phrase choices.");
        } finally {
            if(speech.isAlive())speech.destroyForcibly().waitFor(3,TimeUnit.SECONDS);
        }
    }
}
