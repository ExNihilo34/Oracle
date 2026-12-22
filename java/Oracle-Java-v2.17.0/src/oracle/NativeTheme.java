package oracle;

import java.awt.*;
import java.awt.geom.*;
import java.awt.image.BufferedImage;
import javax.swing.*;
import javax.swing.border.*;
import javax.swing.plaf.basic.*;

/** Small, dependency-free Swing theme shared by both workspaces. */
final class NativeTheme {
    static final Color BG = new Color(0x050d1a), SIDE = new Color(0x09162a), PANEL = new Color(0x10233b),
            EDGE = new Color(0x2b4663), FG = new Color(0xf0f8ff), SOFT = new Color(0xaac2db),
            MINT = new Color(0x82dcff), SEL = new Color(0x103657), WARN = new Color(0xffc38e);
    static Icon glyph(String name,int size,Color color) { return new NativeGlyph(name,size,color); }
    static void dialogs(){
        for(String key:new String[]{"Panel.background","OptionPane.background","PopupMenu.background"})UIManager.put(key,BG);
        for(String key:new String[]{"OptionPane.messageForeground","Button.foreground","Label.foreground","ToolTip.foreground"})UIManager.put(key,FG);
        for(String key:new String[]{"OptionPane.messageFont","Button.font","Label.font","ToolTip.font"})UIManager.put(key,font(14,false));
        UIManager.put("ToolTip.background",PANEL);
        UIManager.put("ToolTip.border",new CompoundBorder(new LineBorder(EDGE),inset(5,9)));
        UIManager.put("Button.background",PANEL);
        UIManager.put("Button.gradient",null);
        UIManager.put("Button.select",SEL);UIManager.put("Button.focus",MINT);
        UIManager.put("Button.border",new CompoundBorder(new LineBorder(EDGE),inset(7,13)));
    }
    private static final String FAMILY = System.getProperty("os.name","").startsWith("Windows") ? "Segoe UI" : "SansSerif";
    static Font font(int size, boolean bold) { return new Font(FAMILY,bold?Font.BOLD:Font.PLAIN,size); }
    static Border inset(int y,int x) { return BorderFactory.createEmptyBorder(y,x,y,x); }
    static JLabel label(String text,int size,Color color,boolean bold) {
        JLabel l = new JLabel();
        l.putClientProperty("html.disable",Boolean.TRUE);
        l.setText(text);
        l.setFont(font(size,bold));
        l.setForeground(color);
        return l;
    }
    static JLabel note(String text) { return label(text,13,SOFT,false); }
    static JPanel panel(LayoutManager layout) {
        JPanel p = new JPanel(layout);
        p.setOpaque(false);
        return p;
    }
    static JPanel row(int gap, Component... parts) {
        JPanel p=panel(new FlowLayout(FlowLayout.LEFT,gap,0));
        for(Component c:parts) p.add(c);
        return p;
    }
    static JPanel line(Component left, Component right, int gap) {
        JPanel p=panel(new BorderLayout(gap,0));
        p.add(left,BorderLayout.CENTER);
        p.add(right,BorderLayout.EAST);
        return p;
    }
    static JPanel stack(int gap, Component... parts) {
        JPanel p=panel(null);
        p.setLayout(new BoxLayout(p,BoxLayout.Y_AXIS));
        for(Component c:parts) {
            if(p.getComponentCount()>0) p.add(Box.createVerticalStrut(gap));
            c.setMaximumSize(new Dimension(Integer.MAX_VALUE,c.getPreferredSize().height));
            ((JComponent)c).setAlignmentX(Component.LEFT_ALIGNMENT);
            p.add(c);
        }
        return p;
    }
    static Graphics2D smooth(Graphics graphics) {
        Graphics2D g=(Graphics2D)graphics.create();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING,RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        return g;
    }
    static JPanel surface(LayoutManager layout, Color fill, int padding) {
        JPanel p=new JPanel(layout) {
            @Override protected void paintComponent(Graphics g) {
                Graphics2D a=smooth(g);
                a.setColor(fill); a.fillRoundRect(0,0,getWidth(),getHeight(),22,22);
                a.setColor(EDGE); a.drawRoundRect(0,0,getWidth()-1,getHeight()-1,22,22);
                a.dispose();
            }
        };
        p.setOpaque(false);
        p.setBorder(inset(padding,padding));
        return p;
    }
    static JButton button(String title,boolean primary,Runnable action) {
        JButton b=new JButton(title) {
            @Override protected void paintComponent(Graphics g) {
                Graphics2D a=smooth(g);
                ButtonModel m=getModel();
                boolean active=m.isSelected(), quiet=Boolean.TRUE.equals(getClientProperty("quiet"));
                int w=getWidth(),h=getHeight();
                Color fill=primary ? (isEnabled()?MINT:EDGE) : (active?SEL:PANEL);
                boolean over=isEnabled() && (m.isRollover() || m.isPressed());
                if(over) fill=m.isPressed()?fill.darker():primary ? new Color(0xb0eaff):new Color(0x1b3a58);
                if(!quiet || active || over) {
                    if(primary && isEnabled() && !over)
                        a.setPaint(new GradientPaint(0,0,new Color(0x8ceaff),w,h,new Color(0x61baff)));
                    else a.setColor(fill);
                    a.fillRoundRect(1,1,w-2,h-2,17,17);
                }
                if(hasFocus() || !quiet) {
                    a.setColor(hasFocus()?FG:active?MINT:primary?fill:over?SOFT:EDGE);
                    if(hasFocus()) a.setStroke(new BasicStroke(2));
                    a.drawRoundRect(1,1,w-3,h-3,17,17);
                }
                Color ink=!isEnabled()?SOFT:primary?SIDE:active?MINT:getForeground();
                a.setFont(getFont());
                FontMetrics f=a.getFontMetrics();
                String s=getText();
                Icon icon=getIcon();
                int gap=icon==null?0:icon.getIconWidth()+(s.isEmpty()?0:getIconTextGap());
                boolean left=getHorizontalAlignment()==SwingConstants.LEFT;
                int x=left?getInsets().left:Math.max(4,(w-gap-f.stringWidth(s))/2);
                if(icon!=null)icon.paintIcon(this,a,x,(h-icon.getIconHeight())/2);
                a.setColor(ink);
                a.drawString(s,x+gap,(h-f.getHeight())/2+f.getAscent());
                a.dispose();
            }
        };
        b.putClientProperty("html.disable", Boolean.TRUE);
        b.setIconTextGap(7);
        b.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
        b.setBorder(inset(9,14));
        b.setContentAreaFilled(false); b.setOpaque(false); b.setRolloverEnabled(true);
        b.setForeground(FG); b.setFont(font(14,true));
        b.addActionListener(event -> action.run());
        return b;
    }
    static <T> JComboBox<T> choice(String accessible, T[] options) {
        JComboBox<T> box = new JComboBox<>(options);
        box.getAccessibleContext().setAccessibleName(accessible);
        box.setUI(new BasicComboBoxUI(){
            @Override protected JButton createArrowButton(){
                JButton arrow=new JButton(){
                    @Override protected void paintComponent(Graphics graphics){
                        Graphics2D a=smooth(graphics);
                        int x=getWidth()/2, y=getHeight()/2;
                        a.setStroke(new BasicStroke(1.8f,BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND));
                        a.setColor(getModel().isRollover()?FG:MINT);
                        a.drawLine(x-5,y-2,x,y+3);a.drawLine(x,y+3,x+5,y-2);
                        a.dispose();
                    }
                };
                arrow.setOpaque(false);arrow.setBorder(null);arrow.setContentAreaFilled(false);
                return arrow;
            }
            @Override public void paint(Graphics graphics,JComponent c) {
                Graphics2D a=smooth(graphics);
                a.setColor(PANEL);a.fillRoundRect(0,0,c.getWidth(),c.getHeight(),17,17);
                a.setColor(c.hasFocus()?MINT:EDGE);a.drawRoundRect(0,0,c.getWidth()-1,c.getHeight()-1,17,17);
                a.dispose();super.paint(graphics,c);
            }
            @Override public void paintCurrentValueBackground(Graphics g,Rectangle r,boolean focused){
                // The outline and background are painted once for the whole rounded control.
            }
            @Override public void paintCurrentValue(Graphics g,Rectangle r,boolean focused){
                Graphics2D a=smooth(g);
                a.clipRect(r.x,r.y,r.width,r.height);
                a.setColor(comboBox.isEnabled()?FG:SOFT);a.setFont(comboBox.getFont());
                FontMetrics metrics=a.getFontMetrics();
                Object current=comboBox.getSelectedItem();
                if(current!=null){
                    String value=current.toString();
                    int max=Math.max(0,r.width-13);
                    if(metrics.stringWidth(value)>max){
                        int n=value.length();
                        while(n>0 && metrics.stringWidth(value.substring(0,n)+"…")>max)n--;
                        value=value.substring(0,n)+"…";
                    }
                    a.drawString(value,r.x+8,r.y+(r.height-metrics.getHeight())/2+metrics.getAscent());
                }
                a.dispose();
            }
        });
        box.setBackground(PANEL);box.setForeground(FG);box.setFont(font(14,false));
        box.setRenderer(new DefaultListCellRenderer(){
            @Override public Component getListCellRendererComponent(JList<?> l,Object v,int i,boolean selected,boolean focus){
                putClientProperty("html.disable",Boolean.TRUE);
                super.getListCellRendererComponent(l,v,i,selected,focus);
                setBackground(selected?SEL:PANEL);setForeground(selected?MINT:FG);
                setBorder(inset(5,8)); setFont(font(14,false));
                return this;
            }
        });
        box.setOpaque(false);box.setBorder(inset(2,3));box.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
        return box;
    }
    static JTextArea text(String name,int rows) {
        JTextArea a=new JTextArea(rows,1){
            @Override protected void paintComponent(Graphics g){
                super.paintComponent(g);
                if(isEditable() && getDocument().getLength()==0) {
                    Graphics2D brush=smooth(g);brush.setColor(SOFT);brush.setFont(getFont());
                    brush.drawString(name,getInsets().left+2,getInsets().top+brush.getFontMetrics().getAscent());
                    brush.dispose();
                }
            }
        };
        a.getAccessibleContext().setAccessibleName(name);
        a.setLineWrap(true); a.setWrapStyleWord(true);
        a.setBackground(PANEL);a.setForeground(FG);a.setCaretColor(MINT);
        a.setSelectionColor(SEL);a.setSelectedTextColor(FG);a.setFont(font(16,false));
        a.setFocusTraversalKeys(KeyboardFocusManager.FORWARD_TRAVERSAL_KEYS,
                KeyboardFocusManager.getCurrentKeyboardFocusManager().getDefaultFocusTraversalKeys(KeyboardFocusManager.FORWARD_TRAVERSAL_KEYS));
        a.setFocusTraversalKeys(KeyboardFocusManager.BACKWARD_TRAVERSAL_KEYS,
                KeyboardFocusManager.getCurrentKeyboardFocusManager().getDefaultFocusTraversalKeys(KeyboardFocusManager.BACKWARD_TRAVERSAL_KEYS));
        return a;
    }
    static JScrollPane scroll(JComponent view, Color background) {
        JScrollPane p = new JScrollPane(view,ScrollPaneConstants.VERTICAL_SCROLLBAR_AS_NEEDED,ScrollPaneConstants.HORIZONTAL_SCROLLBAR_NEVER);
        p.setBorder(null);p.getViewport().setBackground(background);
        JScrollBar bar=p.getVerticalScrollBar();
        bar.setUI(new BasicScrollBarUI() {
            @Override protected JButton createIncreaseButton(int i) { return empty(); }
            @Override protected JButton createDecreaseButton(int i) { return empty(); }
            private JButton empty() { JButton b = new JButton(); b.setPreferredSize(new Dimension()); return b; }
            @Override protected void configureScrollBarColors() { thumbColor=EDGE;trackColor=background; }
        });
        bar.setPreferredSize(new Dimension(9,10));
        bar.setUnitIncrement(18);
        return p;
    }
    static void key(JComponent c,int condition,KeyStroke key,String name,Runnable run) {
        c.getInputMap(condition).put(key,name);
        c.getActionMap().put(name,new AbstractAction(){
            public void actionPerformed(java.awt.event.ActionEvent e) { run.run(); }
        });
    }
    static BufferedImage mark(int size) {
        BufferedImage image=new BufferedImage(size,size,BufferedImage.TYPE_INT_ARGB);
        Graphics2D g=image.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
        g.scale(size/64.0,size/64.0);
        Ellipse2D ring=new Ellipse2D.Double(9,10,46,46);
        if(size>48) {
            g.setColor(new Color(70,174,255,15));
            for(int r=15;r>5;r-=3){g.setStroke(new BasicStroke(r));g.draw(ring);}
        }
        g.setPaint(new GradientPaint(20,10,new Color(0xc5f5ff),48,58,new Color(0x389dff)));
        g.setStroke(new BasicStroke(5.0f));g.draw(ring);
        g.setPaint(new GradientPaint(0,11,new Color(0xe4fcff),0,29,new Color(80,184,255,0)));
        g.setStroke(new BasicStroke(3.6f,BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND));
        g.drawLine(39,6,39,29);g.dispose();
        return image;
    }
    private NativeTheme() {}
}
