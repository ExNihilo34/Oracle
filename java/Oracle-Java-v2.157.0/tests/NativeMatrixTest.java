package oracle;

import java.awt.Color;
import java.awt.image.BufferedImage;
import java.nio.file.Files;
import java.nio.file.Path;
import javax.imageio.ImageIO;
import javax.swing.SwingUtilities;
import javax.swing.UIManager;
import static oracle.NativeTheme.*;

public final class NativeMatrixTest {
    private static void check(boolean ok,String detail) {
        if(!ok)throw new AssertionError(detail);
    }
    private static double linear(int value) {
        double x=value/255.0;
        return x<=.04045 ? x/12.92 : Math.pow((x+.055)/1.055,2.4);
    }
    private static double lum(Color c) {
        return .2126*linear(c.getRed())+.7152*linear(c.getGreen())+.0722*linear(c.getBlue());
    }
    private static void readable(Color text,Color fill) {
        double a=lum(text),b=lum(fill);
        check((Math.max(a,b)+.05)/(Math.min(a,b)+.05)>=4.5,"Contrast "+text+" against "+fill);
    }
    private static void palette() {
        dialogs();
        check(BG.getRGB()==0xff030705 && ACCENT.getGreen()>ACCENT.getRed()*2,"Matrix palette");
        for(Color surface:new Color[]{BG,SIDE,PANEL,SEL}){
            for(Color text:new Color[]{FG,SOFT,MINT,INK,WARN})readable(text,surface);
        }
        for(Color surface:new Color[]{MATCH,CURRENT_MATCH,SELECTION})readable(FG,surface);
        readable(ON_ACCENT,ACCENT);
        for(String key:new String[]{"MenuItem","TextField","List","TextArea","ComboBox"}){
            readable(UIManager.getColor(key+".selectionForeground"),UIManager.getColor(key+".selectionBackground"));
        }
    }
    public static void main(String[] args)throws Exception {
        SwingUtilities.invokeAndWait(NativeMatrixTest::palette);
        Path folder=Files.createTempDirectory("matrix-settings-");
        try{
            check(Util.bool(new Preferences(folder).get(),"digitalRain",false),"Initial quiet rain");
            Util.save(folder.resolve("settings.json"),Util.obj("digitalRain",false));
            check(!Util.bool(new Preferences(folder).get(),"digitalRain",true),"Saved motion setting");
        }finally{
            Files.deleteIfExists(folder.resolve("settings.json"));
            Files.deleteIfExists(folder);
        }
        BufferedImage desktop=mark(192),browser=ImageIO.read(NativeMatrixTest.class.getResource("/web/icons/icon-192.png"));
        int different=0;
        check((desktop.getRGB(112,35)>>8 & 255)>220,"Green head near one o'clock");
        // A punched-out eye would show up in this interior patch.
        for(int y=32;y<=39;y++)for(int x=108;x<=120;x++)
            check((desktop.getRGB(x,y)>>8 & 255)>220,"Solid green head at "+x+","+y);
        BufferedImage coil=mark(192,false);
        int green=255;
        for(int[] point:new int[][]{{112,35},{33,97},{96,162},{159,97},{151,64},{141,53}}){
            int pixel=coil.getRGB(point[0],point[1]);
            int next=pixel>>8 & 255;
            check((pixel>>>24)>245 && next<green,"Continuous fade along the coil");
            green=next;
        }
        check(green<25,"Tail fades to black");
        for(int y=39;y<=46;y++)for(int x=130;x<=137;x++)
            check((coil.getRGB(x,y)>>>24)<16,"Clear gap between head and tail");
        int width=0;
        for(int x=0;x<96;x++)if((coil.getRGB(x,97)>>>24)>127)width++;
        check(width>=10 && width<=11,"Seven-unit stroke at 1.5x");
        for(int y=0;y<192;y++)for(int x=0;x<192;x++){
            if(((desktop.getRGB(x,y)>>8 & 255)>140)!=((browser.getRGB(x,y)>>8 & 255)>140))different++;
        }
        check(different<120,"Desktop and browser must share the same contour");
        for(int size:new int[]{16,20,24,32,40,48,64,96,128,256}){
            BufferedImage icon=mark(size);
            check((icon.getRGB(size/2,size/2)&0xff00)<0x2000,"Empty centre at "+size);
            // Sample the stroke centre at each resolution. At 24 px the old
            // relative position landed on the anti-aliased inner edge.
            int bottom=(int)(size*(65+(39+46)/2.0)/128);
            check((icon.getRGB(size/2,bottom)&0xff00)>0x8000,"Visible ring at "+size);
        }
        System.out.println("Black and green contrast, motion preferences and matching ouroboros artwork passed.");
    }
}
