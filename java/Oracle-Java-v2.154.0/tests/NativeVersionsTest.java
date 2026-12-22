package oracle;
import javax.swing.*;
import java.awt.*;
import com.google.gson.*;
import static oracle.Util.*;
public final class NativeVersionsTest {
    private static JButton find(Container p,String caption){
        for(Component c:p.getComponents()){
            if(c instanceof JButton && caption.equals(((JButton)c).getText()))return (JButton)c;
            if(c instanceof Container){JButton found=find((Container)c,caption);if(found!=null)return found;}
        }
        return null;
    }
    private static void test(){
        NativeTranscript transcript=new NativeTranscript(null);int[] events={0};
        transcript.branches((id,now,total)->{
            if(!id.equals("abc") || now!=1 || total!=3)throw new AssertionError();
            events[0]++;
        });
        JsonObject sample=obj("id","test","messages",new Object[]{obj("id","abc","role","assistant","content","Response","version",1,"versionCount",3)});
        transcript.display(sample);
        find(transcript,"Version 2/3").doClick(0);
        if(events[0]!=1)throw new AssertionError();
        sample.addProperty("generating",true);transcript.display(sample);
        if(find(transcript,"Version 2/3")!=null)throw new AssertionError("Version action remains during generation");
        transcript.reset();
    }
    public static void main(String[] args)throws Exception{
        SwingUtilities.invokeAndWait(NativeVersionsTest::test);System.out.println("Version selection and active-render protection passed.");
    }
}
