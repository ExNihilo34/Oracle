package oracle;

import java.awt.*;
import java.awt.image.BufferedImage;
import java.nio.file.*;
import java.io.IOException;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** Examine the validated in-memory attachment. No file, network or clipboard reads. */
final class NativePhotoView extends JPanel {
    final JLabel status=note("Opening preview…");
    final JButton close;
    final JButton save=button("Save image",false,this::saveOriginal);
    private String source;
    private String[] gallery;
    private int current;
    final JButton previous=button("",false,()->move(-1));
    final JButton next=button("",false,()->move(1));
    final JLabel counter=label("",14,FG,true);
    final JPanel headingArea=panel(new CardLayout());
    private boolean saving;
    final JButton smaller=button("−",false,()->zoom(-1));
    final JButton larger=button("+",false,()->zoom(1));
    final JButton reset=button("Fit",false,()->zoom(0));
    final Canvas image=new Canvas();
    private SwingWorker<BufferedImage,Void> worker;

    static final class Canvas extends JPanel {
        BufferedImage photo;
        int step,dx,dy;
        void pan(int x,int y){
            if(photo==null || step==0)return;
            dx+=x;dy+=y;fit();repaint();
        }
        private int clamp(int delta,int excess){
            int edge=Math.max(0,excess/2);
            return Math.max(-edge,Math.min(edge,delta));
        }
        Canvas(){
            setBackground(SIDE);
            java.awt.event.MouseAdapter drag=new java.awt.event.MouseAdapter(){
                Point origin;
                public void mousePressed(java.awt.event.MouseEvent e){if(SwingUtilities.isLeftMouseButton(e))origin=e.getPoint();}
                public void mouseReleased(java.awt.event.MouseEvent e){origin=null;}
                public void mouseDragged(java.awt.event.MouseEvent e){
                    if(origin!=null){pan(e.getX()-origin.x,e.getY()-origin.y);origin=e.getPoint();}
                }
            };
            addMouseListener(drag);addMouseMotionListener(drag);
            getAccessibleContext().setAccessibleName("Attached picture preview");
        }
        Rectangle fit(){
            if(photo==null)return new Rectangle();
            double ratio=Math.min(1,Math.min((getWidth()-16.)/photo.getWidth(),(getHeight()-16.)/photo.getHeight()));
            ratio*=Math.pow(2,step/2.);
            int w=Math.max(1,(int)Math.round(photo.getWidth()*ratio)), h=Math.max(1,(int)Math.round(photo.getHeight()*ratio));
            dx=clamp(dx,w-getWidth());dy=clamp(dy,h-getHeight());
            return new Rectangle((getWidth()-w)/2+dx,(getHeight()-h)/2+dy,w,h);
        }
        @Override protected void paintComponent(Graphics graphics){
            super.paintComponent(graphics);
            if(photo==null)return;
            Rectangle box=fit();
            Graphics2D g=smooth(graphics);
            try{
                g.translate(box.x,box.y);g.clipRect(0,0,box.width,box.height);
                g.setColor(PANEL);g.fillRect(0,0,box.width,box.height);
                g.setColor(SEL);
                Rectangle clip=g.getClipBounds();
                for(int y=clip.y/12*12;y<clip.y+clip.height;y+=12)
                    for(int x=clip.x/24*24+y%24;x<clip.x+clip.width;x+=24)g.fillRect(x,y,12,12);
                g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BILINEAR);
                g.drawImage(photo,0,0,box.width,box.height,null);
            }finally{g.dispose();}
        }
    }
    NativePhotoView(String description,Runnable dismiss){
        super(new BorderLayout(0,14));setBackground(BG);setBorder(inset(14,18));
        close=button("Close",false,dismiss);close.setToolTipText("Close preview  (Esc)");
        JLabel heading=label("Image preview",20,FG,true);heading.setFont(display(20,true));
        save.setEnabled(false);
        save.setBorder(inset(8,10));close.setBorder(inset(8,10));
        save.setToolTipText("Save the original with embedded metadata   (Ctrl+S)");
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control S"),"Save image",this::saveOriginal);
        headingArea.add(heading,"single");
        previous.setIcon(glyph("previous",17,INK));next.setIcon(glyph("next",17,INK));
        previous.setToolTipText("Previous image   (Page Up)");next.setToolTipText("Next image   (Page Down)");
        for(JButton b:new JButton[]{previous,next}){
            b.setBorder(inset(7,8));b.getAccessibleContext().setAccessibleName(b.getToolTipText());
        }
        headingArea.add(row(5,previous,counter,next),"gallery");
        add(line(headingArea,row(4,save,close),8),BorderLayout.NORTH);
        add(image);
        JPanel tools=row(3,smaller,reset,larger);
        smaller.getAccessibleContext().setAccessibleName("Zoom out");
        larger.getAccessibleContext().setAccessibleName("Zoom in");
        smaller.setToolTipText("Zoom out   (−)");larger.setToolTipText("Zoom in   (+)");
        reset.setToolTipText("Fit image to window   (0)");
        for(JButton b:new JButton[]{smaller,reset,larger})b.setBorder(inset(6,10));
        add(line(status,tools,5),BorderLayout.SOUTH);
        status.setToolTipText(description);
        image.addMouseWheelListener(e->zoom(-Integer.signum(e.getWheelRotation())));
        for(String plus:new String[]{"EQUALS","shift EQUALS","ADD"})bind(plus,()->zoom(1));
        for(String minus:new String[]{"MINUS","SUBTRACT"})bind(minus,()->zoom(-1));
        bind("0",()->zoom(0));
        bind("LEFT",()->{if(image.step==0)move(-1);else image.pan(56,0);});
        bind("RIGHT",()->{if(image.step==0)move(1);else image.pan(-56,0);});
        bind("PAGE_UP",()->move(-1));bind("PAGE_DOWN",()->move(1));
        bind("UP",()->image.pan(0,56));bind("DOWN",()->image.pan(0,-56));
        zoom(0);
        image.getAccessibleContext().setAccessibleDescription(description);
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("ESCAPE"),"Close preview",dismiss);
    }
    private void bind(String stroke,Runnable run){
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke(stroke),"Photo "+stroke,run);
    }
    void zoom(int amount){
        int current=image.step;
        int next=amount==0?0:Math.max(0,Math.min(6,current+amount));
        image.step=next;
        image.dx=next==0?0:(int)Math.round(image.dx*Math.pow(2,(next-current)/2.));
        image.dy=next==0?0:(int)Math.round(image.dy*Math.pow(2,(next-current)/2.));
        smaller.setEnabled(next>0);reset.setEnabled(next>0);
        larger.setEnabled(image.photo!=null && next<6);
        image.setCursor(Cursor.getPredefinedCursor(next>0?Cursor.MOVE_CURSOR:Cursor.DEFAULT_CURSOR));
        image.setToolTipText(next>0?"Drag or use the arrow keys to pan":"Scroll to zoom");
        if(image.photo!=null)status.setText(next==0?image.getAccessibleContext().getAccessibleDescription():
            String.format(java.util.Locale.ROOT,"%.1f× fit   ·   Drag to pan",Math.pow(2,next/2.)));
        image.repaint();
    }
    void gallery(String[] pictures,int start){
        if(pictures.length<2 || pictures.length>8 || start<0 || start>=pictures.length)throw new IllegalArgumentException();
        gallery=pictures.clone();
        ((CardLayout)headingArea.getLayout()).show(headingArea,"gallery");
        current=start;select();
    }
    private void move(int delta){
        if(gallery==null || worker!=null || saving || current+delta<0 || current+delta>=gallery.length)return;
        current+=delta;select();
    }
    private void navigation(){
        previous.setEnabled(gallery!=null && current>0 && worker==null && !saving);
        next.setEnabled(gallery!=null && current+1<gallery.length && worker==null && !saving);
    }
    private void select(){
        String data=gallery[current],format=NativeChatPhoto.format(data);
        counter.setText((current+1)+" / "+gallery.length);
        String label=format==null?"Unavailable":"Attached "+format.toUpperCase(java.util.Locale.ROOT)
                +("gif".equals(format)?"   ·   First frame":"");
        image.getAccessibleContext().setAccessibleName("Image "+(current+1)+" of "+gallery.length);
        image.getAccessibleContext().setAccessibleDescription(label);
        status.setToolTipText(label);load(data);
    }
    void load(String data){
        cancelPreview();
        status.setText("Opening preview…");
        worker=new SwingWorker<BufferedImage,Void>(){
            protected BufferedImage doInBackground()throws Exception{
                return NativeChatPhoto.decode(data,1800,1350,false);
            }
            protected void done(){
                if(worker!=this || isCancelled())return;
                worker=null;navigation();
                try{image.photo=get();}catch(Exception error){image.photo=null;}
                source=image.photo==null?null:data;
                save.setEnabled(source!=null && !saving);
                zoom(0);
                status.setText(image.photo==null?"Preview unavailable":image.getAccessibleContext().getAccessibleDescription());
                image.repaint();
            }
        };
        navigation();worker.execute();
    }
    void release(){gallery=null;cancelPreview();navigation();}
    private void cancelPreview(){
        if(worker!=null)worker.cancel(true);
        worker=null;source=null;image.photo=null;save.setEnabled(false);zoom(0);
    }
    private static boolean extension(String name,String format){
        name=name.toLowerCase(java.util.Locale.ROOT);
        return name.endsWith("."+format) || format.equals("jpeg") && name.endsWith(".jpg");
    }
    static void export(String data,Path target)throws IOException{
        NativeClient.local(target);
        String format=NativeChatPhoto.format(data);
        String name=target.getFileName().toString();
        if(format==null || name.contains(":") || !extension(name,format) || NativeChatPhoto.decode(data,120,120)==null)
            throw new IOException("Choose a valid picture and matching file type.");
        byte[] original=java.util.Base64.getDecoder().decode(data.substring(data.indexOf(',')+1));
        Path dir=target.toAbsolutePath().getParent();
        Path pending=Files.createTempFile(dir,".oracle-picture-",".part");
        try{
            Files.write(pending,original,StandardOpenOption.TRUNCATE_EXISTING,LinkOption.NOFOLLOW_LINKS);
            Files.move(pending,target);
        }finally{Files.deleteIfExists(pending);}
    }
    private void saveOriginal(){
        if(source==null || saving)return;
        String data=source,format=NativeChatPhoto.format(data);
        FileDialog dialog=new FileDialog((Dialog)SwingUtilities.getWindowAncestor(this),"Save original image with metadata",FileDialog.SAVE);
        dialog.setFile("Oracle-image."+format);
        try{dialog.setVisible(true);}finally{dialog.dispose();}
        String file=dialog.getFile();if(file==null)return;
        if(!extension(file,format))file+="."+format;
        final Path target;
        try{target=Paths.get(dialog.getDirectory(),file);}
        catch(InvalidPathException bad){status.setText("Choose a valid local name.");return;}
        saving=true;navigation();save.setEnabled(false);status.setText("Saving image…");
        new SwingWorker<Void,Void>(){
            protected Void doInBackground()throws Exception{export(data,target);return null;}
            protected void done(){
                saving=false;navigation();save.setEnabled(source!=null);
                if(source!=data)return;
                try{get();status.setText("Image saved.");}
                catch(Exception failed){
                    status.setText(failed.getCause() instanceof FileAlreadyExistsException?
                        "Name taken. Try another.":"Could not save locally.");
                }
            }
        }.execute();
    }
    static void open(JComponent owner,String data,String description){open(owner,new String[]{data},0,description);}
    static void open(JComponent owner,String[] pictures,int start,String description){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(owner),"Image preview",Dialog.ModalityType.APPLICATION_MODAL);
        NativePhotoView view=new NativePhotoView(description,dialog::dispose);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
        dialog.setContentPane(view);
        Rectangle bounds=owner.getGraphicsConfiguration().getBounds();
        dialog.setMinimumSize(new Dimension(390,265));
        dialog.setSize(Math.min(970,bounds.width-80),Math.min(735,bounds.height-112));
        dialog.setLocationRelativeTo(owner);
        if(pictures.length>1)view.gallery(pictures,start);else view.load(pictures[0]);
        try{dialog.setVisible(true);}finally{view.release();dialog.dispose();owner.requestFocusInWindow();}
    }
}
