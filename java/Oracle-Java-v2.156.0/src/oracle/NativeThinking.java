package oracle;
import java.awt.*;
import java.util.*;
import javax.swing.*;
import static oracle.NativeTheme.*;
final class NativeThinking {
    private NativeThinking(){}
    private static final String[] labels={"Auto","Off","Low","Medium","High"};
    static String label(String value){
        for(String level:labels)if(level.equalsIgnoreCase(value))return level;
        return labels[0];
    }
    static JPopupMenu menu(String selected,java.util.function.Consumer<String> onPick){
        String[] notes={"Use the model setting","Request a direct answer","Spend less time reasoning",
                "Use a moderate reasoning effort","Allow more time for complex questions"};
        JPopupMenu popup=new JPopupMenu("Thinking effort");
        popup.setBackground(PANEL);
        popup.setBorder(BorderFactory.createCompoundBorder(BorderFactory.createLineBorder(EDGE),inset(6,6)));
        JLabel heading=NativeTheme.label("Thinking effort",14,FG,true);
        heading.setAlignmentX(0);heading.setBorder(inset(6,10));popup.add(heading);
        for(int i=0;i<labels.length;i++){
            final String level=labels[i];
            boolean current=label(selected).equals(level);
            JMenuItem item=new JMenuItem(){
                @Override protected void paintComponent(Graphics graphics){
                    Graphics2D g=smooth(graphics);
                    g.setColor(getModel().isArmed()?SEL:PANEL);
                    g.fillRoundRect(0,0,getWidth(),getHeight(),12,12);g.dispose();
                }
            };
            item.setAlignmentX(0);item.setOpaque(false);item.setBorder(inset(6,11));item.setLayout(new BorderLayout(8,0));
            item.setPreferredSize(new Dimension(302,49));
            item.add(stack(1,NativeTheme.label(level,14,current?MINT:FG,current),note(notes[i])));
            if(current)item.add(new JLabel(glyph("check",16,MINT)),BorderLayout.EAST);
            item.setActionCommand(level.toLowerCase(Locale.ROOT));
            item.getAccessibleContext().setAccessibleName(level+(current?", selected":""));
            item.getAccessibleContext().setAccessibleDescription(notes[i]);
            item.addActionListener(e->onPick.accept(e.getActionCommand()));
            popup.add(item);
        }
        JLabel hint=note("Some local models ignore this setting.");
        hint.setAlignmentX(0);hint.setBorder(inset(6,10));popup.add(hint);
        return popup;
    }
    static void open(JButton owner,String selected,java.util.function.Consumer<String> onPick){
        if(!owner.isShowing() || !owner.isEnabled())return;
        JPopupMenu popup=menu(selected,onPick);
        Dimension size=popup.getPreferredSize();
        popup.show(owner,Math.min(0,owner.getWidth()-size.width),-size.height-7);
        for(Component item:popup.getComponents())if(item instanceof JMenuItem &&
                label(selected).equalsIgnoreCase(((JMenuItem)item).getActionCommand())){
            MenuSelectionManager.defaultManager().setSelectedPath(new MenuElement[]{popup,(JMenuItem)item});break;
        }
    }
}
