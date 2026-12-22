package oracle;

import javax.swing.*;
import java.awt.*;
import java.awt.event.*;
import static oracle.NativeTheme.*;

/** Responsive parts of the native chat window. The same controls stay live in compact mode. */
final class NativeWorkspace {
    private NativeWorkspace(){}
    static JPanel header(JButton drawer,JLabel title,JButton options,JButton... items){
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
                int slot=options.isVisible()?30:0;
                int available=Math.max(0,x-56-slot);
                int used=Math.min(available,title.getPreferredSize().width);
                title.setBounds(49,0,used,h);
                options.setBounds(51+used,0,slot,h);
            }
        };
        bar.setOpaque(false);bar.add(drawer);bar.add(title);bar.add(options);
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
                int w=getWidth(),h=getHeight(),last=37;
                int first=35,searchWidth=search.getPreferredSize().width;
                String caption=(String)thinking.getClientProperty("caption");
                if(caption==null)caption="";
                String shortName=caption.substring(caption.lastIndexOf(' ')+1);
                int desired=Math.max(120,Math.min(246,models.getFontMetrics(models.getFont())
                        .stringWidth(String.valueOf(models.getSelectedItem()))+63));
                int available=w-last-first-searchWidth-48;
                int effortRoom=available-Math.min(142,desired);
                FontMetrics metrics=thinking.getFontMetrics(thinking.getFont());
                int fixed=thinking.getInsets().left+thinking.getInsets().right+thinking.getIconTextGap()+
                        (thinking.getIcon()==null?0:thinking.getIcon().getIconWidth())+3;
                String display=w>=610 && metrics.stringWidth(caption)+fixed<=effortRoom?caption:
                        metrics.stringWidth(shortName)+fixed<=effortRoom?shortName:"";
                if(!display.equals(thinking.getText()))thinking.setText(display);
                int thinkingWidth=display.isEmpty()?35:thinking.getPreferredSize().width;
                int room=Math.max(70,available-thinkingWidth);
                int modelWidth=Math.min(room,desired);
                attach.setBounds(0,0,first,h);
                search.setBounds(first+10,1,searchWidth,h-2);
                thinking.setBounds(w-last-thinkingWidth-modelWidth-18,1,thinkingWidth,h-2);
                models.setBounds(w-last-8-modelWidth,1,modelWidth,h-2);
                for(JButton b:new JButton[]{send,stop})b.setBounds(w-last,0,last,h);
            }
        };
        bar.setOpaque(false);
        for(Component c:new Component[]{attach,search,thinking,models,send,stop})bar.add(c);
        return bar;
    }
    static void toggle(JCheckBox check){
        check.setOpaque(false);check.setForeground(FG);check.setFont(font(13,false));
        check.setBorder(inset(2,0));check.setIconTextGap(8);
        check.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
        check.setIcon(new Icon(){
            public int getIconWidth(){return 34;}
            public int getIconHeight(){return 21;}
            public void paintIcon(Component c,Graphics g,int x,int y){
                boolean on=check.isSelected() && check.isEnabled();
                Graphics2D a=smooth(g);
                a.setColor(on?INK:new Color(0xb4b2ac));a.fillRoundRect(x+1,y+2,32,17,17,17);
                a.setColor(Color.WHITE);a.fillOval(x+(on?18:3),y+4,13,13);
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
                for(int d=5;d>0;d--){
                    g.setColor(new Color(57,43,20,d<3?8:4));
                    g.fillRoundRect(5-d,6-d/2,w-11+2*d,h-12+d,39+d,39+d);
                }
                g.setColor(PANEL);g.fillRoundRect(4,3,w-8,h-10,39,39);
                g.setColor(area.isFocusOwner()?new Color(0xb8b3a7):EDGE);
                g.drawRoundRect(4,3,w-9,h-11,39,39);
                g.dispose();
            }
        };
        card.setBorder(BorderFactory.createEmptyBorder(19,18,18,18));card.setOpaque(false);
        area.addFocusListener(new FocusAdapter(){
            public void focusGained(FocusEvent e){card.repaint();}
            public void focusLost(FocusEvent e){card.repaint();}
        });
        return card;
    }
}
