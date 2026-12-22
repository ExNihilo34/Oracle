package oracle;

import java.awt.*;
import java.awt.event.*;
import java.awt.image.BufferedImage;
import java.util.function.Consumer;
import javax.swing.*;
import static oracle.NativeTheme.*;
import static oracle.ScreenControl.Action;

/** A manually selected region, a reviewable target, and a separate one-action confirmation. */
final class ScreenWindow {
    private static JDialog window;
    private final JPanel root=new JPanel(new BorderLayout(0,14));
    private final JLabel status=note("Nothing is shared.");
    private final Preview preview=new Preview(this::pick);
    private final JTextArea goal=text("What would you like to find in this area?",2);
    private final JButton select=button("Select area",true,this::select);
    private final JButton clear=button("Discard",false,this::clear);
    private final JButton ask=button("Share with Oracle",false,this::ask);
    private final JButton review=button("Review action",true,this::review);
    private final JComboBox<Action> action=choice("Pointer action",Action.values());
    private final JLabel target=note("No point selected");
    private final JLabel suggestion=label("",14,FG,false);
    private final String url;
    private Window owner;
    private JDialog dialog;
    private GraphicsDevice display;
    private ScreenControl capture;
    private boolean waiting;
    private boolean active=true;

    static void open(Component parent,String url) {
        if(!EventQueue.isDispatchThread()) { EventQueue.invokeLater(() -> open(parent,url)); return; }
        if(window!=null && window.isDisplayable()) {window.toFront(); return;}
        ScreenWindow screen=new ScreenWindow(url);
        screen.owner=SwingUtilities.getWindowAncestor(parent);
        JDialog dialog=new JDialog(screen.owner,"Oracle  ·  Screen control",Dialog.ModalityType.MODELESS);
        window=screen.dialog=dialog;
        dialog.setContentPane(screen.root);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
        dialog.addWindowListener(new WindowAdapter(){
            @Override public void windowClosed(WindowEvent e) {
                screen.active=false;
                screen.clear();
                if(window==dialog) window=null;
            }
        });
        dialog.setMinimumSize(new Dimension(650,510));
        Rectangle space=GraphicsEnvironment.getLocalGraphicsEnvironment().getMaximumWindowBounds();
        dialog.setSize(Math.min(940,space.width),Math.min(695,space.height));
        dialog.setLocationRelativeTo(parent);
        dialog.setVisible(true);
    }

    ScreenWindow(String url) {
        this.url=url;
        root.setBackground(BG); root.setBorder(inset(18,21));
        JLabel title=label("Screen control",23,FG,true);
        title.setIcon(glyph("monitor",25,MINT)); title.setIconTextGap(9);
        root.add(line(title,row(5,clear,select),10),BorderLayout.NORTH);
        JPanel image=surface(new BorderLayout(0,10),SIDE,13);
        image.add(preview,BorderLayout.CENTER);
        image.add(status,BorderLayout.SOUTH);
        root.add(image,BorderLayout.CENTER);
        JPanel controls=panel(new BorderLayout(0,10));
        JPanel card=surface(new BorderLayout(0,8),PANEL,12);
        card.add(line(scroll(goal,PANEL),ask,12),BorderLayout.CENTER);
        card.add(note("Optional   ·   Only share a reviewed area without private information."),BorderLayout.SOUTH);
        controls.add(card,BorderLayout.NORTH);
        controls.add(suggestion,BorderLayout.CENTER);
        action.setPreferredSize(new Dimension(155,36));
        controls.add(line(target,row(7,action,review),8),BorderLayout.SOUTH);
        root.add(controls,BorderLayout.SOUTH);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("ESCAPE"),"Discard",() -> {
            if(capture!=null) clear(); else if(dialog!=null) dialog.dispose();
        });
        state();
    }
    private void state() {
        boolean loaded=capture!=null, picked=loaded && preview.point!=null;
        clear.setEnabled(loaded); ask.setEnabled(loaded && !waiting);
        action.setEnabled(picked && !waiting); review.setEnabled(picked && !waiting);
        goal.setEditable(!waiting);
        target.setText(picked ? "Screen point   "+(capture.area.x+preview.point.x)+" × "+(capture.area.y+preview.point.y) :
                loaded ? "Pick a point in the image" : "No point selected");
        suggestion.setVisible(!suggestion.getText().isEmpty());
    }
    private void report(String text,boolean warn) { status.setForeground(warn?WARN:SOFT); status.setText(text); }
    private void clear() {
        if(capture!=null)capture.discard();
        capture=null; waiting=false;
        action.setSelectedItem(Action.POINT);
        preview.reset(null); suggestion.setText(""); goal.setText("");
        report("Nothing is shared.",false);
        state();
    }
    private void pick(Point point) {
        if(waiting || capture==null) return;
        preview.point=point; preview.repaint();
        suggestion.setText(""); action.setSelectedItem(Action.POINT); state();
    }

    // While the selector is up there is no screenshot. Capture begins only on drag release.
    private void select() {
        clear();
        try {
            display=GraphicsEnvironment.getLocalGraphicsEnvironment().getDefaultScreenDevice();
            if(!display.isWindowTranslucencySupported(GraphicsDevice.WindowTranslucency.PERPIXEL_TRANSLUCENT))
                throw new AWTException("Overlay unavailable");
            Rectangle frame=display.getDefaultConfiguration().getBounds();
            dialog.setVisible(false);
            owner.setVisible(false);
            Selector.show(display,region -> {
                if(region==null || !ScreenControl.valid(frame,region)) {
                    restore();
                    if(region!=null) report("Select an area from 48 × 48 pixels to 12 megapixels.",true);
                    return;
                }
                afterHide(() -> {
                    try {
                        BufferedImage image=ScreenControl.desktop(display).capture(region);
                        capture=new ScreenControl(region,image);
                        preview.reset(image);
                        report("Local preview   ·   "+region.width+" × "+region.height+"    Pick a point or ask your vision model.",false);
                    } catch(Exception failure) { report("Unable to capture this area. Check screen permissions.",true); }
                    finally { restore(); }
                });
            });
        } catch(Exception failure) { restore(); report("Area selection needs a desktop with transparent windows.",true); }
    }
    private void restore() {
        if(!active || !owner.isDisplayable()) return;
        owner.setVisible(true);
        dialog.setVisible(true);
        dialog.toFront();
        state();
    }
    private void afterHide(Runnable task) {
        Timer delay=new Timer(240,e -> { if(active && owner.isDisplayable()) task.run(); });
        delay.setRepeats(false); delay.start();
    }
    private void ask() {
        if(capture==null || waiting) return;
        String request=goal.getText().trim();
        if(request.isEmpty() || request.length()>500 || !VoiceSession.safe(request)) {
            report("Enter a question of up to 500 characters without private details.",true); return;
        }
        Object[] options={"Cancel","Share this area"};
        int result=JOptionPane.showOptionDialog(dialog,
                "Share this image and question with Oracle’s local vision model?\nCheck for private information first. The model can only suggest a point.",
                "Review screen sharing",JOptionPane.DEFAULT_OPTION,JOptionPane.QUESTION_MESSAGE,null,options,options[0]);
        if(result!=1) return;
        ScreenControl current=capture;
        waiting=true; preview.point=null; preview.repaint();
        report("Asking the local vision model…   ·   Discard to clear this view.",false);
        suggestion.setText(""); state();
        new SwingWorker<ScreenControl.Proposal,Void>() {
            @Override protected ScreenControl.Proposal doInBackground() throws Exception { return current.suggest(url,request); }
            @Override protected void done() {
                if(!active || capture!=current)return;
                waiting=false;
                try {
                    ScreenControl.Proposal proposal=get();
                    suggestion.setText(proposal.note.isEmpty()?"":"Oracle suggests   ·   "+proposal.note);
                    if(proposal.action==null) report("No action suggested. You can still pick a point.",false);
                    else {
                        preview.point=proposal.point; preview.repaint();
                        action.setSelectedItem(proposal.action);
                        report("Verify this point yourself. You can change the target or discard it.",false);
                    }
                } catch(Exception error) {
                    report("No usable suggestion. Check your local vision model or pick a point yourself.",true);
                }
                state();
            }
        }.execute();
    }

    private void review() {
        if(capture==null || preview.point==null || waiting) return;
        Point point=new Point(preview.point);
        Action choice=(Action)action.getSelectedItem();
        JPanel confirm=panel(new BorderLayout(0,12));
        JLabel details=label(choice.label+" at "+(capture.area.x+point.x)+", "+(capture.area.y+point.y),17,FG,true);
        confirm.add(details,BorderLayout.NORTH);
        confirm.add(new JLabel(new ImageIcon(detail(capture.image,point))),BorderLayout.CENTER);
        confirm.add(note("Keep the pointer still. Oracle checks this area again before acting."),BorderLayout.SOUTH);
        Object[] options={"Cancel","Approve once"};
        if(JOptionPane.showOptionDialog(dialog,confirm,"Review one action",JOptionPane.DEFAULT_OPTION,
                JOptionPane.PLAIN_MESSAGE,null,options,options[0])!=1) return;
        Point pointer=MouseInfo.getPointerInfo().getLocation();
        ScreenControl current=capture;
        dialog.setVisible(false); owner.setVisible(false);
        afterHide(() -> {
            String result="Completed one action. Select a new area to continue.";
            boolean warn=false;
            try {
                if(!display.getDefaultConfiguration().getBounds().contains(current.area))
                    throw new Problem(409,"Display layout changed. Select the area again.");
                current.applyOnce(ScreenControl.desktop(display),choice,point,pointer);
            } catch(Problem changed) {result=changed.getMessage();warn=true;}
            catch(Exception failure) {result="Unable to finish the action. Check the target yourself.";warn=true;}
            finally {clear();restore();}
            report(result,warn);
        });
    }

    static BufferedImage detail(BufferedImage source,Point point) {
        BufferedImage image=new BufferedImage(380,172,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=image.createGraphics();
        try {
            g.setColor(SIDE); g.fillRect(0,0,380,172);
            g.drawImage(source,190-2*point.x,86-2*point.y,source.getWidth()*2,source.getHeight()*2,null);
            marker(g,190,86);
        } finally {g.dispose();}
        return image;
    }
    private static void marker(Graphics2D g,int x,int y) {
        for(int n=0;n<2;n++) {
            g.setColor(n==0?Color.BLACK:MINT); g.setStroke(new BasicStroke(n==0?5:2));
            g.drawOval(x-12,y-12,24,24);
            g.drawLine(x-20,y,x-8,y);g.drawLine(x+8,y,x+20,y);
            g.drawLine(x,y-20,x,y-8);g.drawLine(x,y+8,x,y+20);
        }
    }
    static final class Preview extends JPanel {
        BufferedImage image;
        Point point;
        Preview(Consumer<Point> pick) {
            setOpaque(false);
            getAccessibleContext().setAccessibleName("Reviewed screen selection");
            addMouseListener(new MouseAdapter(){
                @Override public void mousePressed(MouseEvent e) {
                    if(image==null || !SwingUtilities.isLeftMouseButton(e)) return;
                    Rectangle r=boundsForImage();
                    if(r.contains(e.getPoint())) pick.accept(new Point((e.getX()-r.x)*image.getWidth()/r.width,
                            (e.getY()-r.y)*image.getHeight()/r.height));
                }
            });
        }
        void reset(BufferedImage value) {
            image=value; point=null;
            setCursor(Cursor.getPredefinedCursor(image==null?Cursor.DEFAULT_CURSOR:Cursor.CROSSHAIR_CURSOR));
            repaint();
        }
        Rectangle boundsForImage() {
            double scale=Math.min((double)getWidth()/image.getWidth(),(double)getHeight()/image.getHeight());
            int w=Math.max(1,(int)Math.round(image.getWidth()*scale)), h=Math.max(1,(int)Math.round(image.getHeight()*scale));
            return new Rectangle((getWidth()-w)/2,(getHeight()-h)/2,w,h);
        }
        @Override protected void paintComponent(Graphics graphics) {
            Graphics2D g=smooth(graphics);
            try {
                if(image==null) {
                    int cx=getWidth()/2,cy=getHeight()/2;
                    glyph("monitor",52,MINT).paintIcon(this,g,cx-26,cy-64);
                    center(g,"Select an area to get started",cy+14,18,FG);
                    center(g,"Drag a box on the main display. Press Esc to cancel.",cy+42,14,SOFT);
                } else {
                    Rectangle r=boundsForImage();
                    g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BILINEAR);
                    g.drawImage(image,r.x,r.y,r.width,r.height,null);
                    if(point!=null) marker(g,r.x+point.x*r.width/image.getWidth(),r.y+point.y*r.height/image.getHeight());
                }
            } finally {g.dispose();}
        }
        void center(Graphics2D g,String text,int y,int size,Color color) {
            g.setFont(font(size,size>16));g.setColor(color);g.drawString(text,(getWidth()-g.getFontMetrics().stringWidth(text))/2,y);
        }
    }

    private static final class Selector extends JPanel {
        Point start,end;
        static void show(GraphicsDevice display,Consumer<Rectangle> answer) {
            GraphicsConfiguration config=display.getDefaultConfiguration();
            Rectangle bounds=config.getBounds();
            JDialog overlay=new JDialog((Window)null,"Select screen area",Dialog.ModalityType.MODELESS,config);
            Selector view=new Selector();
            view.setOpaque(false);
            overlay.setUndecorated(true); overlay.setAlwaysOnTop(true);
            overlay.setBackground(new Color(0,0,0,0));
            overlay.setContentPane(view); overlay.setBounds(bounds);
            view.setCursor(Cursor.getPredefinedCursor(Cursor.CROSSHAIR_CURSOR));
            Timer limit=new Timer(45000,null);
            Consumer<Rectangle> finish=region -> {
                if(!overlay.isDisplayable())return;
                limit.stop();overlay.dispose();answer.accept(region);
            };
            limit.addActionListener(e -> finish.accept(null));limit.setRepeats(false);
            MouseAdapter drag=new MouseAdapter() {
                @Override public void mousePressed(MouseEvent e) {
                    if(!SwingUtilities.isLeftMouseButton(e)) {finish.accept(null);return;}
                    view.start=view.end=e.getPoint(); view.repaint();
                }
                @Override public void mouseDragged(MouseEvent e) { view.end=e.getPoint(); view.repaint(); }
                @Override public void mouseReleased(MouseEvent e) {
                    if(view.start==null)return;
                    Rectangle box=region(view.start,e.getPoint());
                    box.translate(bounds.x,bounds.y);
                    finish.accept(box.intersection(bounds));
                }
            };
            view.addMouseListener(drag); view.addMouseMotionListener(drag);
            overlay.addWindowListener(new WindowAdapter(){
                @Override public void windowClosing(WindowEvent e){finish.accept(null);}
            });
            key(view,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("ESCAPE"),"Cancel",() -> finish.accept(null));
            overlay.setVisible(true); overlay.requestFocus(); limit.start();
        }
        static Rectangle region(Point a,Point b) {
            return new Rectangle(Math.min(a.x,b.x),Math.min(a.y,b.y),Math.abs(a.x-b.x),Math.abs(a.y-b.y));
        }
        @Override protected void paintComponent(Graphics graphics) {
            Graphics2D g=smooth(graphics);
            try {
                g.setColor(new Color(1,8,19,112));g.fillRect(0,0,getWidth(),getHeight());
                if(start==null) {
                    g.setFont(font(16,true)); String s="Drag to select an area    ·    Esc cancels";
                    int w=g.getFontMetrics().stringWidth(s);
                    g.setColor(PANEL); g.fillRoundRect((getWidth()-w)/2-16,26,w+32,46,16,16);
                    g.setColor(FG); g.drawString(s,(getWidth()-w)/2,55);
                } else {
                    Rectangle r=region(start,end);
                    g.setComposite(AlphaComposite.Src);g.setColor(new Color(0,0,0,2));g.fill(r);
                    g.setColor(MINT);g.setStroke(new BasicStroke(2));g.draw(r);
                }
            } finally {g.dispose();}
        }
    }
}
