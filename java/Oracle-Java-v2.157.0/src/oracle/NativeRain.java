package oracle;

import java.awt.*;
import java.awt.event.HierarchyEvent;
import java.awt.image.BufferedImage;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** New chat and reading layouts share a single editor. Only the side margins animate. */
final class NativeRain extends JPanel {
    private final JComponent header,editor,thread,actions,tools,status;
    private final NativeSearchNotice notice;
    private final JTextArea draft;
    private final JLabel greeting=label("How can I help?",34,FG,false);
    private final Timer motion=new Timer(140,e -> advance());
    private boolean enabled=false,home=true,expanded;
    void expand(boolean active){expanded=active;revalidate();repaint();}
    private int step;
    private final BufferedImage[] strips=new BufferedImage[24];
    private static final int CELL=16;
    NativeRain(JComponent header,JComponent editor,JComponent thread,JComponent actions,NativeSearchNotice notice,JTextArea draft,JComponent tools,JComponent status){
        super(null);
        setBackground(BG);
        this.status=status;this.tools=tools;this.draft=draft;this.notice=notice;this.header=header;this.editor=editor;this.thread=thread;this.actions=actions;
        greeting.setIcon(new ImageIcon(mark(54,false)));greeting.setIconTextGap(14);
        greeting.setHorizontalAlignment(SwingConstants.CENTER);
        for(JComponent c:new JComponent[]{tools,header,greeting,thread,editor,actions})add(c);
        thread.setVisible(false);
        addHierarchyListener(e -> {
            if((e.getChangeFlags()&HierarchyEvent.SHOWING_CHANGED)!=0) sync();
        });
    }
    void home(boolean active){
        if(home==active)return;
        home=active;
        actions.setVisible(home);greeting.setVisible(home);thread.setVisible(!home);
        sync();revalidate();repaint();
    }
    boolean toggle(){
        enabled=!enabled;sync();repaint();return enabled;
    }
    private void sync(){
        if(enabled && home && isShowing())motion.start();else motion.stop();
    }
    void stop(){motion.stop();}
    @Override public boolean isOptimizedDrawingEnabled(){return tools==null || !tools.isVisible();}
    @Override public void doLayout(){
        int w=getWidth(),h=getHeight(),width=Math.max(260,Math.min(756,w-(w<700?28:72)));
        int extra=notice.needed(width-36)+15;
        // The empty composer leaves about two lines above the tools. Reserve a
        // small inset for the caret before allowing the editor to scroll.
        int baseline=Math.max(30,59-status.getPreferredSize().height);
        int grow=Math.max(0,Math.min(Math.min(h/5,160),draft.getPreferredSize().height-baseline));
        int body=155+extra+grow;
        if(expanded)body=Math.max(body,h-(home?96:180));
        header.setBounds(15,12,w-30,38);
        if(home) {
            int y=expanded?76:Math.max(145,(h-body)/2-4);
            int size=w<600?30:39;
            if(greeting.getFont().getSize()!=size)greeting.setFont(display(size,false));
            greeting.setBounds(0,y-90,w,64);
            editor.setBounds((w-width)/2,y,width,body);
            actions.setBounds(0,y+body+15,w,52);
        } else {
            thread.setBounds(16,65,w-32,Math.max(60,h-body-91));
            editor.setBounds((w-width)/2,h-body-14,width,body);
        }
        status.setVisible(!tools.isVisible());
        int menuHeight=tools.getComponentCount()*31+11;
        if(tools.isVisible()){
            int full=editor.getHeight()-status.getPreferredSize().height-9;
            int available=Math.max(142,h-menuHeight-82);
            int height=Math.min(full,available);
            int top=home?Math.min(editor.getY(),h-menuHeight-height-10):h-height-14;
            editor.setBounds(editor.getX(),Math.max(55,top),editor.getWidth(),height);
        }
        int below=editor.getY()+editor.getHeight()+4;
        boolean under=home && below+menuHeight<=h-6;
        greeting.setBounds(0,editor.getY()-90,w,64);
        greeting.setVisible(home && !expanded && (!tools.isVisible() || editor.getY()>143));
        actions.setVisible(home && !expanded && !tools.isVisible());
        if(tools.isVisible())tools.setBounds(editor.getX()+5,under?below:Math.max(4,editor.getY()-menuHeight-4),
                Math.min(304,width-10),menuHeight);
    }
    private int edge(){
        return Math.min(416,Math.max(110,(getWidth()-530)/2));
    }
    private void advance(){
        Window owner=SwingUtilities.getWindowAncestor(this);
        if(owner instanceof Frame && (((Frame)owner).getExtendedState()&Frame.ICONIFIED)!=0)return;
        step=(step+1)%1000000;
        int span=edge();
        repaint(0,64,span,getHeight());repaint(getWidth()-span,64,span,getHeight());
    }
    // Prepaint each trail once so scrolling a column doesn't lay out dozens of glyphs per tick.
    private BufferedImage strip(int i){
        if(strips[i]!=null)return strips[i];
        java.util.Random r=new java.util.Random(i+7637);
        int lines=10+r.nextInt(17);
        BufferedImage image=new BufferedImage(CELL,CELL*lines,BufferedImage.TYPE_INT_ARGB);
        Graphics2D g=image.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_TEXT_ANTIALIASING,RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
        Font face=new Font(Font.DIALOG,Font.PLAIN,13),digits=terminal(14,false);
        String pool="0123456789<>+=:ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜｦﾝ";
        if(!face.canDisplay('ｱ'))pool="01<>345679XZ01+:/";
        g.setFont(face);
        for(int line=0;line<lines;line++){
            if(line<lines-3 && r.nextInt(8)==0)continue;
            int fade=(int)(210*Math.pow((line+1.)/lines,1.5));
            g.setColor(line==lines-1?new Color(0xb8ffcf):new Color(41,244,107,fade));
            String c=String.valueOf(pool.charAt(r.nextInt(pool.length())));
            g.setFont(c.charAt(0)<128?digits:face);
            g.drawString(c,(CELL-g.getFontMetrics().stringWidth(c))/2,line*CELL+13);
        }
        g.dispose();strips[i]=image;return image;
    }
    @Override protected void paintComponent(Graphics graphics){
        super.paintComponent(graphics);
        if(!home)return;
        Graphics2D g=smooth(graphics);
        int w=getWidth(),h=getHeight();
        if(enabled){
            int span=edge();
            for(int side=0;side<2;side++) {
                g.setClip(graphics.getClip());
                g.clipRect(side==0?0:w-span,64,span,h-64);
                if(g.getClipBounds().isEmpty())continue;
                for(int k=0;k*CELL<span;k++){
                    int n=side*103+k+1, x=side==0?2+k*CELL:w-18-k*CELL;
                    BufferedImage img=strip(n*17%strips.length);
                    int interval=h+img.getHeight()+60;
                    int y=(n*283+n*n*137+step*(2+n%4))%interval-img.getHeight();
                    float intensity=(float)(.35*Math.pow(1.-(double)k*CELL/span,.68)*(.62+.38*(n*13%11)/10.));
                    g.setComposite(AlphaComposite.SrcOver.derive(intensity));
                    g.drawImage(img,x,y,null);
                    if(h>900 || k%3!=1) {
                        BufferedImage second=strip((n*11+3)%strips.length);
                        g.setComposite(AlphaComposite.SrcOver.derive(intensity*.78f));
                        g.drawImage(second,x,(y+img.getHeight()+interval/2)%interval-img.getHeight(),null);
                    }
                }
            }
        }
        g.dispose();
    }
}
