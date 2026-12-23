package oracle;

import java.awt.*;
import javax.swing.*;
import com.google.gson.*;
import static oracle.NativeTheme.*;
import static oracle.Util.*;

/** Preview with original sample text. Reading preferences do not change prompt or model settings. */
final class NativeReading extends JPanel {
    static final String DEFAULT="matrix";
    static final String[] KEYS={DEFAULT,"serif","sans","mono"};
    private static final String[] LABELS={"Matrix","Serif","Sans serif","Monospace"};
    final JComboBox<String> family=choice("Reply font",LABELS);
    final JComboBox<String> points=choice("Reply size",new String[]{"14 pt","16 pt","18 pt","20 pt","22 pt","24 pt","26 pt","28 pt","30 pt"});
    final JButton reset=button("Restore defaults",false,this::reset);
    final JTextArea preview=text("Reading preview",0);
    private final Runnable changed;
    private int original=18,version;
    private String face=DEFAULT;

    NativeReading(Runnable changed){
        super(new BorderLayout(0,13));getAccessibleContext().setAccessibleName("Reading preferences");this.changed=changed;setOpaque(false);
        JPanel top=surface(new BorderLayout(),SIDE,15);
        for(JComboBox<String> option:java.util.Arrays.asList(family,points)){
            option.setPreferredSize(new Dimension(206,36));
            option.addActionListener(e->updatePreview());
        }
        top.add(stack(10,line(label("Reply font",15,FG,false),family,8),line(label("Text size",15,FG,false),points,8),
                note("Text size also adjusts your draft. Code keeps its fixed-width font.")));
        add(top,BorderLayout.NORTH);
        JPanel sample=surface(new BorderLayout(0,12),PANEL,16);
        JLabel name=label("Oracle",14,MINT,true);name.setIcon(glyph("spark",17,MINT));
        sample.add(name,BorderLayout.NORTH);
        preview.setEditable(false);preview.setOpaque(false);preview.setBorder(inset(0,0));
        preview.setText("At low tide, look for anemones in shallow pools along the rocky shore.");
        sample.add(scroll(preview,PANEL));sample.setPreferredSize(new Dimension(460,178));
        add(sample);
        add(line(note("Preview   ·   Applies after you save"),reset,8),BorderLayout.SOUTH);
        points.setSelectedIndex(2);
    }
    void display(JsonObject data){
        version=num(data,"version",0);original=num(data,"size",18);face=str(data,"face",DEFAULT);
        points.setSelectedIndex((original-14)/2);family.setSelectedIndex(index(face));
        updatePreview();
    }
    private static int index(String face){
        for(int i=0;i<KEYS.length;i++)if(KEYS[i].equals(face))return i;
        return 0;
    }
    static String next(String face){return KEYS[(index(face)+1)%KEYS.length];}
    static String caption(String face){return LABELS[index(face)];}
    static Font forFace(String face,int size,boolean bold){
        if("serif".equals(face))return serif(size,bold);
        if("sans".equals(face))return sans(size,bold);
        if("mono".equals(face))return new Font(System.getProperty("os.name","").startsWith("Windows")?
                "Consolas":Font.MONOSPACED,bold?Font.BOLD:Font.PLAIN,size);
        return matrix(size,bold);
    }
    private int pointSize(){return 14+points.getSelectedIndex()*2;}
    private void updatePreview(){
        inputFont(preview,forFace(KEYS[family.getSelectedIndex()],pointSize(),false));
        preview.setCaretPosition(0);changed.run();
    }
    private void reset(){family.setSelectedIndex(0);points.setSelectedIndex(2);}
    boolean modified(){return original!=pointSize() || index(face)!=family.getSelectedIndex();}
    void controls(boolean ready){
        family.setEnabled(ready);points.setEnabled(ready);
        reset.setEnabled(ready && (family.getSelectedIndex()!=0 || pointSize()!=18));
    }
    JsonObject request(){return obj("size",pointSize(),"face",KEYS[family.getSelectedIndex()],"version",version);}
}
