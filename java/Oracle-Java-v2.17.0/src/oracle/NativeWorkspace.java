package oracle;

import javax.swing.*;
import java.awt.*;
import java.awt.event.*;
import static oracle.NativeTheme.*;

/** Responsive parts of the native chat window. The same controls stay live in compact mode. */
final class NativeWorkspace {
    private NativeWorkspace(){}
    static JPanel header(JButton drawer,JLabel title,JButton... items){
        JPanel bar=new JPanel(null){
            @Override public void doLayout(){
                int width=getWidth(),h=getHeight(),x=width-3;
                drawer.setBounds(0,0,40,h);
                boolean compact=width<696;
                for(int i=items.length-1;i>=0;i--){
                    JButton b=items[i];
                    if(!b.isVisible())continue;
                    String initial=(String)b.getClientProperty("label");
                    String text=compact && i<items.length-1?"":initial;
                    if(!b.getText().equals(text))b.setText(text);
                    int span=b.getPreferredSize().width;
                    x-=span;b.setBounds(x,0,span,h);x-=5;
                }
                title.setBounds(49,0,Math.max(0,x-56),h);
            }
        };
        bar.setOpaque(false);bar.add(drawer);bar.add(title);
        for(JButton b:items){
            b.putClientProperty("label",b.getText());
            if(!b.getText().isEmpty())b.getAccessibleContext().setAccessibleName(b.getText());
            bar.add(b);
        }
        return bar;
    }
    static JPanel toolbar(JButton attach,JComboBox<?> models,JCheckBox search,JButton thinking,JButton send,JButton stop){
        JPanel bar=new JPanel(null){
            @Override public Dimension getPreferredSize(){return new Dimension(1,39);}
            @Override public void doLayout(){
                int w=getWidth(),h=getHeight(),last=Math.max(send.getPreferredSize().width,stop.getPreferredSize().width);
                int first=37,searchWidth=search.getPreferredSize().width;
                String caption=w<620?"":(String)thinking.getClientProperty("caption");
                if(caption!=null && !caption.equals(thinking.getText()))thinking.setText(caption);
                int thinkingWidth=w<620?35:thinking.getPreferredSize().width;
                int modelWidth=Math.max(70,Math.min(326,w-last-first-searchWidth-thinkingWidth-42));
                attach.setBounds(0,0,first,h);
                models.setBounds(first+5,1,modelWidth,h-2);
                thinking.setBounds(first+modelWidth+10,1,thinkingWidth,h-2);
                search.setBounds(first+modelWidth+25+thinkingWidth,1,searchWidth,h-2);
                for(JButton b:new JButton[]{send,stop})b.setBounds(w-last,0,last,h);
            }
        };
        bar.setOpaque(false);
        for(Component c:new Component[]{attach,models,thinking,search,send,stop})bar.add(c);
        return bar;
    }
    static void toggle(JCheckBox check){
        check.setOpaque(false);check.setForeground(FG);check.setFont(font(13,true));
        check.setBorder(inset(2,0));check.setIconTextGap(8);
        check.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
        check.setIcon(new Icon(){
            public int getIconWidth(){return 34;}
            public int getIconHeight(){return 21;}
            public void paintIcon(Component c,Graphics g,int x,int y){
                boolean on=check.isSelected() && check.isEnabled();
                Graphics2D a=smooth(g);
                a.setColor(on?MINT:EDGE);a.fillRoundRect(x+1,y+2,32,17,17,17);
                a.setColor(on?BG:FG);a.fillOval(x+(on?18:3),y+4,13,13);
                if(c.hasFocus()){a.setColor(FG);a.drawRoundRect(x,y,33,20,20,20);}
                a.dispose();
            }
        });
    }
    static JPanel composer(JTextArea area){
        JPanel card=new JPanel(new BorderLayout(0,9)){
            @Override protected void paintComponent(Graphics graphics){
                Graphics2D g=smooth(graphics);
                int w=getWidth(),h=getHeight();
                g.setColor(PANEL);g.fillRoundRect(0,0,w,h,32,32);
                g.setColor(area.isFocusOwner()?MINT:new Color(0x355476));g.drawRoundRect(0,0,w-1,h-1,32,32);
                g.setColor(new Color(0x233e5e));g.drawLine(17,h-63,w-18,h-63);
                g.dispose();
            }
        };
        card.setBorder(inset(15,16));card.setOpaque(false);
        area.addFocusListener(new FocusAdapter(){
            public void focusGained(FocusEvent e){card.repaint();}
            public void focusLost(FocusEvent e){card.repaint();}
        });
        return card;
    }
}
