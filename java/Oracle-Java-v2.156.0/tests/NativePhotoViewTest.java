package oracle;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.*;
import javax.imageio.ImageIO;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.Base64;

public final class NativePhotoViewTest {
    private static void arrange(Container parent){
        parent.doLayout();
        for(Component child:parent.getComponents())if(child instanceof Container)arrange((Container)child);
    }
    public static void main(String[] args)throws Exception{
        BufferedImage fixture=new BufferedImage(960,540,BufferedImage.TYPE_INT_ARGB);
        Graphics2D g=fixture.createGraphics();
        g.setPaint(new GradientPaint(10,80,new Color(0x536c99),90,550,new Color(0xffc68f)));
        g.fillRect(0,0,960,540);
        g.setColor(new Color(0xffe386));g.fillOval(590,120,142,142);
        g.setColor(new Color(0x354c75));g.fillPolygon(new int[]{0,200,435,560,960,960,0},new int[]{340,184,338,259,390,540,540},7);
        g.setColor(new Color(0x1e3353));g.fillPolygon(new int[]{0,215,379,747,960,960,0},new int[]{380,451,409,307,360,540,540},7);
        g.dispose();
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();ImageIO.write(fixture,"png",bytes);
        String data="data:image/png;base64,"+Base64.getEncoder().encodeToString(bytes.toByteArray());
        java.nio.file.Path dir=java.nio.file.Files.createTempDirectory("oracle-photo-");
        java.nio.file.Path target=dir.resolve("view.png");
        try{
            NativePhotoView.export(data,target);
            try{NativePhotoView.export(data,target);throw new AssertionError("Overwrite");}
            catch(java.nio.file.FileAlreadyExistsException expected){}
            if(!java.util.Arrays.equals(bytes.toByteArray(),java.nio.file.Files.readAllBytes(target)))throw new AssertionError("Original");
            try{NativePhotoView.export(data,dir.resolve("view.jpeg"));throw new AssertionError("Extension");}
            catch(IOException expected){}
        }finally{java.nio.file.Files.deleteIfExists(target);java.nio.file.Files.delete(dir);}
        NativePhotoView[] views=new NativePhotoView[1];boolean[] closed={false};
        EventQueue.invokeAndWait(()->{
            views[0]=new NativePhotoView("960 \u00d7 540 px   \u00b7   PNG",()->closed[0]=true);
            views[0].load("data:image/png;base64,AA");views[0].load(data);
        });
        AtomicBoolean ready=new AtomicBoolean();long end=System.nanoTime()+8000000000L;
        while(!ready.get() && System.nanoTime()<end){
            EventQueue.invokeAndWait(()->ready.set(views[0].image.photo!=null));Thread.sleep(15);
        }
        EventQueue.invokeAndWait(()->{
            NativePhotoView panel=views[0];
            if(!ready.get() || !panel.save.isEnabled() || panel.image.photo.getWidth()!=960)throw new AssertionError("Preview or stale delivery");
            for(int width:new int[]{390,970,1440}){
                panel.setSize(width,width==390?295:738);arrange(panel);arrange(panel);
                Rectangle fit=panel.image.fit();
                if(!new Rectangle(panel.image.getSize()).contains(fit)||Math.abs(fit.height*16-fit.width*9)>16)throw new AssertionError("Fit");
                if(args.length>0){
                    BufferedImage shot=new BufferedImage(width,panel.getHeight(),1);
                    Graphics2D draw=shot.createGraphics();panel.printAll(draw);draw.dispose();
                    try{ImageIO.write(shot,"png",new File(args[0],"photo-"+width+".png"));}catch(IOException error){throw new AssertionError(error);}
                }
            }
            for(int i=0;i<8;i++)panel.larger.doClick(0);
            if(panel.image.step!=6 || panel.larger.isEnabled())throw new AssertionError("Magnification limit");
            panel.getActionMap().get("Photo RIGHT").actionPerformed(null);
            if(panel.image.dx>=0)throw new AssertionError("Pan right");
            panel.image.pan(-50000,50000);
            if(!panel.image.fit().contains(new Rectangle(panel.image.getSize())))throw new AssertionError("Clamp pan");
            panel.reset.doClick(0);
            if(panel.image.step!=0 || panel.image.dx!=0 || panel.image.dy!=0)throw new AssertionError("Fit");
            panel.getActionMap().get("Close preview").actionPerformed(null);panel.release();
            if(!closed[0] || panel.image.photo!=null || panel.save.isEnabled())throw new AssertionError("Dismiss");
        });
        EventQueue.invokeAndWait(()->views[0].gallery(new String[]{"data:image/png;base64,AQID",data},1));
        ready.set(false);long deadline=System.nanoTime()+8000000000L;
        while(!ready.get() && System.nanoTime()<deadline){
            EventQueue.invokeAndWait(()->ready.set(views[0].previous.isEnabled()));Thread.sleep(15);
        }
        EventQueue.invokeAndWait(()->{
            NativePhotoView panel=views[0];
            if(!ready.get() || panel.next.isEnabled() || !panel.counter.getText().equals("2 / 2"))throw new AssertionError("Gallery end");
            panel.setSize(390,295);arrange(panel);arrange(panel);
            if(!new Rectangle(panel.next.getParent().getSize()).contains(panel.next.getBounds()))throw new AssertionError("Gallery controls");
            if(args.length>0){
                BufferedImage shot=new BufferedImage(390,295,1);
                Graphics2D draw=shot.createGraphics();panel.printAll(draw);draw.dispose();
                try{ImageIO.write(shot,"png",new File(args[0],"gallery-390.png"));}catch(IOException ex){throw new AssertionError(ex);}
            }
            panel.getActionMap().get("Photo PAGE_UP").actionPerformed(null);
            if(!panel.counter.getText().equals("1 / 2") || panel.save.isEnabled() || panel.image.photo!=null)
                throw new AssertionError("Stale preview or save");
            panel.release();
        });
        System.out.println("Async in-memory picture preview, bounded sizing and dismissal passed.");
    }
}
