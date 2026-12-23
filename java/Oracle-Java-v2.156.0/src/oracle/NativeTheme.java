package oracle;

import java.awt.*;

import java.awt.image.BufferedImage;
import javax.swing.*;
import javax.swing.border.*;
import javax.swing.plaf.basic.*;

/** Small, dependency-free Swing theme shared by both workspaces. */
final class NativeTheme {
    static final Color BG = new Color(0x030705), SIDE = new Color(0x070f0b), PANEL = new Color(0x0b1710),
            EDGE = new Color(0x2a4b36), FG = new Color(0xe1f6e7), SOFT = new Color(0x99baa4),
            MINT = new Color(0x58e994), SEL = new Color(0x163b25), WARN = new Color(0xffb47e);
    static final Color ACCENT = new Color(0x56f58c), ON_ACCENT = new Color(0x03170c), INK = new Color(0xbde9cb);
    static final Color MATCH = new Color(0x264428), CURRENT_MATCH = new Color(0x155037), SELECTION = new Color(0x1d6047);
    private static final Color HOVER = new Color(0x87ffb3), PRESSED = new Color(0x38cc74);
    static Font serif(int size,boolean bold){
        String family=System.getProperty("os.name","").startsWith("Windows")?"Georgia":Font.SERIF;
        return new Font(family,bold?Font.BOLD:Font.PLAIN,size);
    }
    static Font matrix(int size,boolean bold){return NativeFonts.matrix(size,bold);}
    static Font display(int size,boolean bold){return matrix(size,bold);}
    static Font wordmark(int size){
        return display(size,true).deriveFont(java.util.Collections.singletonMap(
            java.awt.font.TextAttribute.TRACKING,.16f));
    }
    static Font terminal(int size,boolean bold){return NativeFonts.terminal(size,bold);}
    static Font forText(Font font,String text){return NativeFonts.forText(font,text);}
    static void inputFont(javax.swing.text.JTextComponent field,Font font){NativeFonts.input(field,font);}
    static Icon glyph(String name,int size,Color color) { return new NativeGlyph(name,size,color); }
    static void dialogs(){
        for(String key:new String[]{"Panel.background","OptionPane.background","PopupMenu.background",
                "FileChooser.background","ScrollPane.background","Viewport.background"})UIManager.put(key,BG);
        for(String key:new String[]{"OptionPane.messageForeground","Button.foreground","Label.foreground","ToolTip.foreground",
                "CheckBox.foreground","MenuItem.foreground","ToggleButton.foreground","Spinner.foreground"})UIManager.put(key,FG);
        for(String key:new String[]{"CheckBox.background","Button.background","MenuItem.background","ToggleButton.background",
                "ToolTip.background","Spinner.background","ScrollBar.track"})UIManager.put(key,PANEL);
        for(String key:new String[]{"CheckBox.focus","Button.focus","ToggleButton.focus","MenuItem.acceleratorSelectionForeground"})
            UIManager.put(key,MINT);
        for(String key:new String[]{"Button.disabledText","CheckBox.disabledText","Label.disabledForeground",
                "MenuItem.disabledForeground","MenuItem.acceleratorForeground","ToggleButton.disabledText"})UIManager.put(key,SOFT);
        for(String key:new String[]{"TextField","FormattedTextField","TextArea","TextPane","List","Table","ComboBox"}){
            UIManager.put(key+".background",PANEL);UIManager.put(key+".foreground",FG);
            UIManager.put(key+".selectionBackground",key.contains("Text")?SELECTION:SEL);UIManager.put(key+".selectionForeground",FG);
            if(key.contains("Text")){
                UIManager.put(key+".caretForeground",MINT);
                UIManager.put(key+".inactiveBackground",SIDE);UIManager.put(key+".inactiveForeground",SOFT);
            }
        }
        UIManager.put("MenuItem.selectionBackground",SEL);UIManager.put("MenuItem.selectionForeground",FG);
        UIManager.put("Separator.foreground",EDGE);UIManager.put("Separator.background",BG);
        UIManager.put("ScrollBar.thumb",EDGE);
        Font ui=font(14,false);
        for(String component:new String[]{"Button","Label","ToolTip","CheckBox","RadioButton","PopupMenu","Menu","MenuItem",
                "RadioButtonMenuItem","CheckBoxMenuItem","ToggleButton","TabbedPane","TitledBorder","Spinner",
                "TextArea","TextField","FormattedTextField","ComboBox","List","Table","TableHeader","Tree","ProgressBar"})
            UIManager.put(component+".font",ui);
        UIManager.put("OptionPane.messageFont",ui);
        UIManager.put("OptionPane.buttonFont",font(14,true));
        UIManager.put("MenuItem.acceleratorFont",terminal(13,false));
        UIManager.put("ToolTip.border",new CompoundBorder(new LineBorder(EDGE),inset(5,9)));
        UIManager.put("Button.select",SEL);UIManager.put("ToggleButton.select",SEL);
        UIManager.put("Button.border",new CompoundBorder(new LineBorder(EDGE),inset(7,13)));
        // Keep the standard checkboxes legible under Metal's light gradient defaults.
        UIManager.put("CheckBox.icon",new Icon(){
            public int getIconWidth(){return 14;}
            public int getIconHeight(){return 14;}
            public void paintIcon(Component c,Graphics graphics,int x,int y){
                Graphics2D g=smooth(graphics);
                ButtonModel model=((AbstractButton)c).getModel();
                boolean on=model.isSelected();
                g.setColor(on?(model.isEnabled()?ACCENT:EDGE):PANEL);
                g.fillRoundRect(x,y,14,14,5,5);
                g.setColor(c.hasFocus() || model.isRollover()?MINT:on?EDGE:SOFT);
                g.drawRoundRect(x,y,13,13,5,5);
                if(on)glyph("check",13,ON_ACCENT).paintIcon(c,g,x,y);
                g.dispose();
            }
        });
    }
    private static final String FAMILY = System.getProperty("os.name","").startsWith("Windows") ? "Segoe UI" : "SansSerif";
    static Font sans(int size, boolean bold) { return new Font(FAMILY,bold?Font.BOLD:Font.PLAIN,size); }
    static Font font(int size, boolean bold) { return matrix(size,bold); }
    static Border inset(int y,int x) { return BorderFactory.createEmptyBorder(y,x,y,x); }
    static JLabel label(String text,int size,Color color,boolean bold) {
        JLabel l = new JLabel(){
            private Font preferred;
            @Override public void setFont(Font value){
                preferred=value;
                super.setFont(forText(value,getText()));
            }
            @Override public void setText(String value){
                super.setText(value);
                if(preferred!=null)super.setFont(forText(preferred,value));
            }
        };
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
                Color fill=primary ? (isEnabled()?ACCENT:EDGE) : (active?SEL:PANEL);
                boolean over=isEnabled() && (m.isRollover() || m.isPressed());
                if(over) fill=primary?(m.isPressed()?PRESSED:HOVER):(m.isPressed()?EDGE:SEL);
                if(!quiet || active || over) {
                    a.setColor(fill);
                    a.fillRoundRect(1,1,w-2,h-2,17,17);
                }
                if(hasFocus() || !quiet) {
                    a.setColor(hasFocus()?FG:active?MINT:primary?fill:over?SOFT:EDGE);
                    if(hasFocus()) a.setStroke(new BasicStroke(2));
                    a.drawRoundRect(1,1,w-3,h-3,17,17);
                }
                Color ink=!isEnabled()?SOFT:primary?ON_ACCENT:active?MINT:getForeground();
                String s=getText();
                a.setFont(forText(getFont(),s));
                FontMetrics f=a.getFontMetrics();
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
            @Override protected ComboPopup createPopup(){
                return new BasicComboPopup(comboBox){
                    @Override protected Rectangle computePopupBounds(int x,int y,int w,int h){
                        if(Boolean.TRUE.equals(comboBox.getClientProperty("modelMenu"))){
                            int room=SwingUtilities.getRootPane(comboBox)==null?380:
                                    SwingUtilities.convertPoint(comboBox,0,0,SwingUtilities.getRootPane(comboBox)).x+w-12;
                            int target=Math.max(w,Math.min(room,386));
                            x-=target-w;w=target;
                        }
                        return super.computePopupBounds(x,y,w,h);
                    }
                };
            }
            @Override protected JButton createArrowButton(){
                JButton arrow=new JButton(){
                    @Override protected void paintComponent(Graphics graphics){
                        Graphics2D a=smooth(graphics);
                        int x=getWidth()/2, y=getHeight()/2;
                        a.setStroke(new BasicStroke(1.8f,BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND));
                        a.setColor(getModel().isRollover()?FG:SOFT);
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
                a.setColor(c.hasFocus()?MINT:Boolean.TRUE.equals(c.getClientProperty("quiet"))?PANEL:EDGE);a.drawRoundRect(0,0,c.getWidth()-1,c.getHeight()-1,17,17);
                a.dispose();super.paint(graphics,c);
            }
            @Override public void paintCurrentValueBackground(Graphics g,Rectangle r,boolean focused){
                // The outline and background are painted once for the whole rounded control.
            }
            @Override public void paintCurrentValue(Graphics g,Rectangle r,boolean focused){
                Graphics2D a=smooth(g);
                a.clipRect(r.x,r.y,r.width,r.height);
                a.setColor(comboBox.isEnabled()?FG:SOFT);
                Object current=comboBox.getSelectedItem();
                if(current!=null){
                    String value=current.toString();
                    a.setFont(forText(comboBox.getFont(),value));
                    FontMetrics metrics=a.getFontMetrics();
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
                setBorder(inset(5,8)); setFont(forText(font(14,false),getText()));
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
        a.setSelectionColor(SELECTION);a.setSelectedTextColor(FG);inputFont(a,font(16,false));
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
            @Override protected void configureScrollBarColors() {
                thumbColor=new Color(0x416e4f);trackColor=background;
                thumbDarkShadowColor=thumbLightShadowColor=thumbHighlightColor=thumbColor;
                trackHighlightColor=SEL;
            }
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
    // The browser, tray, native window and taskbar share the same vector master.
    // Decode the small set of bundled assets once per JVM.
    private static final class Artwork {
        static final BufferedImage SMALL=load("favicon-32"), WINDOW=load("tray"),
                LARGE=load("icon-192"), SYMBOL=load("mark-192");
        private static BufferedImage load(String asset) {
            String path="/web/icons/"+asset+".png";
            try(java.io.InputStream in=NativeTheme.class.getResourceAsStream(path)) {
                if(in==null)throw new java.io.IOException("Missing "+path);
                BufferedImage image=javax.imageio.ImageIO.read(in);
                if(image==null)throw new java.io.IOException("Unreadable "+path);
                return image;
            }catch(java.io.IOException failure){throw new IllegalStateException("Oracle artwork unavailable",failure);}
        }
    }
    static BufferedImage mark(int size) {return mark(size,true);}
    static BufferedImage mark(int size,boolean tile) {
        BufferedImage original=!tile?Artwork.SYMBOL:size<=32?Artwork.SMALL:size<=64?Artwork.WINDOW:Artwork.LARGE;
        if(size==original.getWidth())return original;
        BufferedImage image=new BufferedImage(size,size,BufferedImage.TYPE_INT_ARGB);
        Graphics2D g=image.createGraphics();
        try {
            g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BICUBIC);
            g.drawImage(original,0,0,size,size,null);
        }finally{g.dispose();}
        return image;
    }
    private NativeTheme() {}
}
