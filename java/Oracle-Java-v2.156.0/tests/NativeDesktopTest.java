package oracle;

import java.awt.*;
import java.awt.image.BufferedImage;
import java.nio.file.*;
import javax.imageio.ImageIO;
import javax.swing.*;

/** Exercises the desktop on 8u321 without opening a window or using any private data. */
public final class NativeDesktopTest {
    private static void check(boolean yes){if(!yes)throw new AssertionError();}
    private static void layout(Container c){
        c.doLayout();
        for(Component child:c.getComponents())if(child instanceof Container)layout((Container)child);
    }
    private static void paint(JPanel root,int width,int height){
        root.setSize(width,height);
        layout(root);
        BufferedImage buffer=new BufferedImage(width,height,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=buffer.createGraphics();
        try{root.printAll(g);}finally{g.dispose();}
        check(buffer.getRGB(10,10)!=buffer.getRGB(width-10,10));
    }
    private static void views(){
        com.google.gson.JsonObject model=Util.obj("sizeBytes",4L<<30,"contextSetting",8192,"contextSize",4096,
            "vision",true,"state","loaded","path","unused");
        String info=NativeDesktop.modelDetail(model);
        check(info.equals("4.0 GiB   ·   4,096 context   ·   Vision   ·   Loaded"));
        model.add("settings",Util.obj("vision",false));
        check(!NativeDesktop.modelDetail(model).contains("Vision"));
        JPanel row=NativeDesktop.modelRow("Local model",info,true,true);row.setSize(370,56);layout(row);
        check(row.getAccessibleContext().getAccessibleName().contains("selected") && row.getComponent(1).getWidth()>300);
        NativeDesktop d=new NativeDesktop("http://127.0.0.1:12345/");
        try{
            paint(d.root,990,670);
            paint(d.root,1290,855);
        }finally{d.close();}
    }
    private static void validation(){
        try{new NativeClient("http://example.invalid:80/");throw new AssertionError();}
        catch(IllegalArgumentException expected){}
        try{NativeClient.fileType(Paths.get("doc.txt"));throw new AssertionError();}
        catch(Problem expected){}
    }
    private static void roundtrip() throws Exception {
        final Path dir=Files.createTempDirectory("oracle-desktop-test");
        final Path source=dir.resolve("sample.png"),dest=dir.resolve("result.png");
        try{
            ImageIO.write(new BufferedImage(4,3,BufferedImage.TYPE_INT_RGB),"png",source.toFile());
            NativeClient.Picture image=NativeClient.picture(source);
            check(image.preview.getWidth()==4 && image.data.startsWith("data:image/png;base64,"));
            check(java.util.Arrays.equals(Files.readAllBytes(source),
                    java.util.Base64.getDecoder().decode(image.data.substring(image.data.indexOf(',')+1))));
            Files.write(dest,new byte[]{1,2,3,4});
            try{NativeClient.picture(dest);throw new AssertionError();}catch(Problem expected){}
            ImageIcon thumbnail = NativeChatPhoto.thumbnail(image.preview);
            check(thumbnail.getIconWidth()==42 && thumbnail.getIconHeight()==42);
            ImageIO.write(new BufferedImage(6,5,BufferedImage.TYPE_INT_RGB),"jpeg",dest.toFile());
            try{NativeClient.picture(dest);throw new AssertionError();}catch(Problem expected){}
            Path jpeg = dir.resolve("picture.jpg");
            try {
                Files.copy(dest,jpeg);
                check(NativeClient.picture(jpeg).data.startsWith("data:image/jpeg;base64,"));
            } finally { Files.deleteIfExists(jpeg); }
        }finally{
            Files.deleteIfExists(source);Files.deleteIfExists(dest);Files.deleteIfExists(dir);
        }
    }
    public static void main(String[] args) throws Exception {
        validation();roundtrip();EventQueue.invokeAndWait(NativeDesktopTest::views);
        System.out.println("Native desktop tests passed");
    }
}
