package oracle;

import java.awt.*;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** Public query preview. Runs the same text filter as the server, without issuing a request. */
final class NativeSearchNotice extends JTextArea {
    NativeSearchNotice(){
        setEditable(false);setFocusable(false);setOpaque(false);
        setForeground(SOFT);inputFont(this,font(13,false));setLineWrap(true);setWrapStyleWord(true);
        setBorder(BorderFactory.createEmptyBorder(0,5,0,5));
        getAccessibleContext().setAccessibleName("Search privacy");
    }
    static String notice(String input,boolean search,boolean hasImage,boolean project){
        if(project)return "Project chats skip web search.";
        if(hasImage)return "Image messages skip web search.";
        if(!search)return "Web search is off for this message.";
        if(input.trim().isEmpty())return "Public search terms appear here before you send.";
        String words=WebSearch.query(input);
        if(words.isEmpty())return "No public search for this message.";
        return "Public search  ·  "+words;
    }
    void update(String input,boolean search,boolean image,boolean project){
        String note=notice(input,search,image,project);
        if(!getText().equals(note)){
            setText(note);setCaretPosition(0);setForeground(note.startsWith("Public search  ·")?MINT:SOFT);
            revalidate();
        }
    }
    static String retryTerms(com.google.gson.JsonObject record){
        if(!NativeClient.value(record,"projectId").isEmpty())return "";
        com.google.gson.JsonArray messages=ChatsHistory.items(record,"messages");
        for(int i=messages.size()-1;i>=0;i--){
            com.google.gson.JsonObject m=messages.get(i).getAsJsonObject();
            if(!"user".equals(NativeClient.value(m,"role")))continue;
            if(!ChatsHistory.items(m,"images").isEmpty())return "";
            return WebSearch.query(NativeClient.value(m,"content"));
        }
        return "";
    }
    static int review(Component parent,String query){
        JTextArea text=NativeTheme.text("Public search terms",4);
        text.setText(query);text.setBorder(inset(10,12));text.setEditable(false);text.setCaretPosition(0);
        JScrollPane view=scroll(text,PANEL);view.setPreferredSize(new Dimension(450,118));
        JPanel panel=stack(10,label("Search again for this reply?",17,FG,true),
                note("Only Search and retry sends these terms to Bing or Wikipedia."),view);
        return JOptionPane.showOptionDialog(parent,panel,"Retry reply",JOptionPane.DEFAULT_OPTION,
                JOptionPane.PLAIN_MESSAGE,null,new Object[]{"Retry locally","Search and retry","Cancel"},"Retry locally");
    }
    int needed(int width){
        FontMetrics metrics=getFontMetrics(getFont());
        int usable=Math.max(50,width-12),count=1,x=0;
        for(String part:getText().split(" ",-1)){
            int word=metrics.stringWidth(part+" ");
            if(x>0 && x+word>usable){count++;x=0;}
            count+=word/usable;x+=word%usable;
        }
        return Math.min(9,count)*metrics.getHeight()+3;
    }
}
