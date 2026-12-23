package oracle;

import java.awt.*;
import java.awt.image.BufferedImage;
import java.nio.file.*;
import java.util.Comparator;
import javax.imageio.ImageIO;
import javax.swing.*;

/** Optional previews of live Swing layouts with an empty, disposable local profile. */
public final class DesktopPreview {
    private static void arrange(Container parent){
        parent.doLayout();
        for(Component c:parent.getComponents())if(c instanceof Container && c.isVisible())arrange((Container)c);
    }
    private static void draw(JPanel panel,int width,int height,Path output){
        panel.setSize(width,height);
        arrange(panel);arrange(panel);
        BufferedImage canvas=new BufferedImage(width,height,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=canvas.createGraphics();
        try{
            panel.printAll(g);
            ImageIO.write(canvas,"png",output.toFile());
            if(width>3000){
                BufferedImage overview=new BufferedImage(1290,525,BufferedImage.TYPE_INT_RGB);
                Graphics2D image=overview.createGraphics();
                image.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BICUBIC);
                image.drawImage(canvas,0,0,1290,525,null);image.dispose();
                ImageIO.write(overview,"png",output.resolveSibling("wide-scaled.png").toFile());
            }
        }catch(Exception err){throw new RuntimeException(err);}
        finally{g.dispose();}
    }
    private static JTextArea findDraft(Container parent){
        for(Component c:parent.getComponents()){
            if(c instanceof JTextArea && "Message Oracle".equals(c.getAccessibleContext().getAccessibleName()))return (JTextArea)c;
            if(c instanceof Container){JTextArea draft=findDraft((Container)c);if(draft!=null)return draft;}
        }
        return null;
    }
    public static void main(String[] args) throws Exception{
        Path out=Paths.get(args[0]),temp=Files.createTempDirectory("oracle-desktop-layout-");
        NativeDesktop[] desktop=new NativeDesktop[1];
        try(Oracle server=new Oracle(temp,0)){
            server.start();
            EventQueue.invokeAndWait(() -> {
                NativeTheme.dialogs();
                NativeDesktop d=desktop[0]=new NativeDesktop(server.url());
                d.refresh();
            });
            Thread.sleep(1450);
            EventQueue.invokeAndWait(() -> {
                NativeDesktop d=desktop[0];
                draw(d.root,1274,816,out.resolve("desktop.png"));
                draw(d.root,790,568,out.resolve("compact.png"));
                draw(d.root,3440,1400,out.resolve("ultrawide.png"));
                JTextArea draft=findDraft(d.root);
                for(KeyStroke key:new KeyStroke[]{KeyStroke.getKeyStroke('/'),KeyStroke.getKeyStroke("DOWN"),KeyStroke.getKeyStroke("DOWN")})
                    draft.getActionMap().get(draft.getInputMap().get(key)).actionPerformed(new java.awt.event.ActionEvent(draft,0,""));
                draw(d.root,1274,816,out.resolve("tools.png"));
                draw(d.root,790,568,out.resolve("tools-compact.png"));
            });
        } finally {
            if(desktop[0]!=null)EventQueue.invokeAndWait(desktop[0]::close);
            try(java.util.stream.Stream<Path> paths=Files.walk(temp)){
                for(Path p:paths.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(p);
            }
        }
    }
}
