package oracle;

import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.*;
import javax.imageio.ImageIO;

/** Regenerate the optional browser icons with the same path used by Swing. */
public final class ExportIcons {
    private static void tile(String file,int size,double scale) throws Exception {
        BufferedImage target=new BufferedImage(size,size,BufferedImage.TYPE_INT_ARGB);
        Graphics2D g=target.createGraphics();
        if(scale!=1){
            g.setPaint(new GradientPaint(0,0,NativeTheme.BG,size,size,NativeTheme.PANEL));
            g.fillRect(0,0,size,size);
        }
        int logo=(int)(size*scale),pad=(size-logo)/2;
        g.drawImage(NativeTheme.mark(logo),pad,pad,null);g.dispose();
        ImageIO.write(target,"png",new File("web/icons",file+".png"));
    }
    public static void main(String[] args) throws Exception {
        tile("apple-touch-icon",180,.8);tile("favicon-32",32,1);
        tile("icon-192",192,.8);tile("icon-512",512,.8);
        tile("icon-maskable-512",512,.73);tile("tray",64,1);tile("tray-light",64,1);
    }
}
