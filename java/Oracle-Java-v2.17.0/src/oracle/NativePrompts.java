package oracle;

import java.awt.*;
import javax.swing.*;
import static oracle.NativeTheme.*;

final class NativePrompts {
    static final String[][] starters={
        {"Explain a topic","Explain [topic] to a beginner. Use a concrete example, then give me one question to check my understanding."},
        {"Compare options","Compare [the options] for my needs. Include trade-offs, missing information and what would change the recommendation."},
        {"Troubleshoot","Help me diagnose [the problem]. Start with safe checks. Ask before suggesting changes that could lose data."},
        {"Plan a project","Break [the goal] into a short plan. Identify dependencies, what I need to decide and a practical first step."},
        {"Improve a draft","Edit [this draft] for clarity while keeping my meaning. Flag any assumptions and explain the biggest change."},
        {"Build a checklist","Create a checklist for [the task]. Include a simple way to check each result."}
    };
    private NativePrompts(){}
    static String pick(Component owner){
        String[] names=new String[starters.length];
        for(int i=0;i<names.length;i++)names[i]=starters[i][0];
        JComboBox<String> options=choice("Prompt starter",names);options.setPreferredSize(new Dimension(445,37));
        JTextArea preview=text("Example",5);
        preview.setBorder(inset(12,13));preview.setEditable(false);preview.setText(starters[0][1]);
        JScrollPane pane=scroll(preview,PANEL);pane.setPreferredSize(new Dimension(445,145));
        options.addActionListener(e->{preview.setText(starters[options.getSelectedIndex()][1]);preview.setCaretPosition(0);});
        JPanel body=stack(10,label("Prompt starters",17,FG,true),options,pane,
                note("Inserts editable text at the cursor. Nothing is sent."));
        int choice=JOptionPane.showOptionDialog(owner,body,"Prompt starters",JOptionPane.OK_CANCEL_OPTION,
                JOptionPane.PLAIN_MESSAGE,null,new Object[]{"Insert","Cancel"},"Insert");
        return choice==0?starters[options.getSelectedIndex()][1]:null;
    }
    static void insert(JTextArea area,String text){
        if(!area.isEditable())return;
        int cursor=area.getSelectionEnd();
        String prefix=cursor==0?"":"\n";
        area.insert(prefix+text,cursor);
        int offset=cursor+prefix.length(),a=text.indexOf('['),b=text.indexOf(']');
        if(a>=0 && b>a)area.select(offset+a,offset+b+1);
    }
}
