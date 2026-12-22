package oracle;
import com.google.gson.*;
import java.awt.*;
import javax.swing.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;
final class NativeChatDetails {
    private NativeChatDetails(){}
    static JsonObject edit(Component parent,JsonObject previous){
        JTextArea title=text("Chat title",2),rules=text("Instructions for this chat",5);
        title.setText(value(previous,"title"));rules.setText(value(previous,"systemPrompt"));
        title.setCaretPosition(0);rules.setCaretPosition(0);
        for(JTextArea a:new JTextArea[]{title,rules})a.setBorder(inset(9,11));
        JCheckBox star=new JCheckBox("Star this chat",bool(previous,"starred",false));NativeWorkspace.toggle(star);
        JScrollPane top=scroll(title,PANEL),instructions=scroll(rules,PANEL);
        top.setPreferredSize(new Dimension(455,66));instructions.setPreferredSize(new Dimension(455,137));
        JLabel hint=note("These instructions apply to future replies in this chat.");
        JPanel fields=stack(10,label("Title",14,FG,true),top,star,label("Chat instructions",14,FG,true),instructions,hint);
        while(JOptionPane.showConfirmDialog(parent,fields,"Chat details",JOptionPane.OK_CANCEL_OPTION,JOptionPane.PLAIN_MESSAGE)==JOptionPane.OK_OPTION){
            String name=title.getText().trim(),instructionsText=rules.getText();
            if(name.length()>500 || instructionsText.length()>200000){hint.setForeground(WARN);hint.setText("Limit the title to 500 characters and instructions to 200,000.");continue;}
            if(Chats.CREDENTIAL.matcher(name+" "+instructionsText).find()){hint.setForeground(WARN);hint.setText("Remove credentials before saving.");continue;}
            return obj("title",name,"starred",star.isSelected(),"systemPrompt",instructionsText,"expected",value(previous,"updatedAt"));
        }
        return null;
    }
}
