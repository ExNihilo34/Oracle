package oracle;

import java.awt.*;
import java.awt.event.HierarchyEvent;
import java.awt.image.BufferedImage;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** New chat and reading layouts share a single editor. Only the side margins animate. */
final class NativeRain extends JPanel {
    private final JComponent header,editor,thread,actions;
    private final NativeSearchNotice notice;
    private final JTextArea draft;
    private final JLabel greeting=label("What can I help with?",34,FG,true);
    private final JLabel logo=label("",14,MINT,false);
    private final ImageIcon symbol=new ImageIcon(NativeSignal.draw(140)),smallSymbol=new ImageIcon(NativeSignal.draw(94));
    private final Timer motion=new Timer(140,e -> advance());
    private boolean enabled=true,home=true;
    private int step;
    private final BufferedImage[] strips=new BufferedImage[24];
    private static final int CELL=16;
    NativeRain(JComponent header,JComponent editor,JComponent thread,JComponent actions,NativeSearchNotice notice,JTextArea draft){
        super(null);
        setBackground(BG);
        this.draft=draft;this.notice=notice;this.header=header;this.editor=editor;this.thread=thread;this.actions=actions;
        logo.setIcon(symbol);
        for(JLabel l:new JLabel[]{logo,greeting})l.setHorizontalAlignment(SwingConstants.CENTER);
        for(JComponent c:new JComponent[]{header,logo,greeting,thread,editor,actions})add(c);
        thread.setVisible(false);
        addHierarchyListener(e -> {
            if((e.getChangeFlags()&HierarchyEvent.SHOWING_CHANGED)!=0) sync();
        });
    }
    void home(boolean active){
        if(home==active)return;
        home=active;
        actions.setVisible(home);greeting.setVisible(home);logo.setVisible(home);thread.setVisible(!home);
        sync();revalidate();repaint();
    }
    boolean toggle(){
        enabled=!enabled;sync();repaint();return enabled;
    }
    private void sync(){
        if(enabled && home && isShowing())motion.start();else motion.stop();
    }
    void stop(){motion.stop();}
    @Override public void doLayout(){
        int w=getWidth(),h=getHeight(),width=Math.max(260,Math.min(916,w-(w<700?28:72)));
        int extra=notice.needed(width-36)+15;
        int grow=Math.max(0,Math.min(Math.min(h/5,160),draft.getPreferredSize().height-63));
        int body=170+extra+grow;
        header.setBounds(15,12,w-30,38);
        if(home) {
            boolean compact=h-body<365;
            int y=Math.max(127,Math.min(h-body-76,(h-body)/2+(compact?45:80)));
            int icon=compact?94:140;
            logo.setIcon(compact?smallSymbol:symbol);
            logo.setBounds(0,y-icon-(compact?65:88),w,icon);
            logo.setVisible(logo.getY()>=53);
            int size=compact||w<700?26:34;
            if(greeting.getFont().getSize()!=size)greeting.setFont(font(size,true));
            greeting.setBounds(0,y-(compact?62:76),w,52);
            editor.setBounds((w-width)/2,y,width,body);
            actions.setBounds(0,y+body+15,w,52);
        } else {
            thread.setBounds(16,65,w-32,Math.max(60,h-body-91));
            editor.setBounds((w-width)/2,h-body-14,width,body);
        }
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
        Font face=new Font("Dialog",Font.PLAIN,13);
        String pool="0123456789<>+=:ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄﾅﾆﾇﾈﾉﾊﾋﾌﾍﾎﾏﾐﾑﾒﾓﾔﾕﾖﾗﾘﾙﾚﾛﾜｦﾝ";
        if(!face.canDisplay('ｱ'))pool="01<>345679XZ01+:/";
        g.setFont(face);
        for(int line=0;line<lines;line++){
            if(line<lines-3 && r.nextInt(8)==0)continue;
            int fade=(int)(180*Math.pow((line+1.)/lines,1.5));
            g.setColor(line==lines-1?new Color(174,236,255):new Color(69,178,255,fade));
            String c=String.valueOf(pool.charAt(r.nextInt(pool.length())));
            g.drawString(c,(CELL-g.getFontMetrics().stringWidth(c))/2,line*CELL+13);
        }
        g.dispose();strips[i]=image;return image;
    }
    @Override protected void paintComponent(Graphics graphics){
        super.paintComponent(graphics);
        if(!home)return;
        Graphics2D g=smooth(graphics);
        int w=getWidth(),h=getHeight();
        int cy=logo.getY()+logo.getHeight()/2;
        Rectangle clip=g.getClipBounds();
        if(logo.isVisible() && (clip==null || clip.intersects(w/2-410,cy-240,820,480))){
            Graphics2D light=(Graphics2D)g.create();
            light.translate(w/2,cy);light.scale(1,.58);
            light.setPaint(new RadialGradientPaint(0,0,410,new float[]{0,.28f,1},
                    new Color[]{new Color(0x144980),new Color(0x0c2b54),BG}));
            light.fillRect(-410,-410,820,820);light.dispose();
        }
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
                    float intensity=(float)(.65*Math.pow(1.-(double)k*CELL/span,.68)*(.62+.38*(n*13%11)/10.));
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
