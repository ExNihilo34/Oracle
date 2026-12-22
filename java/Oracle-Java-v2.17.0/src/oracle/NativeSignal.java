package oracle;
import java.awt.*;
import java.awt.geom.*;
import java.awt.image.BufferedImage;
import static oracle.NativeTheme.*;

/** Small static glass-and-light dial behind the original Oracle symbol. */
final class NativeSignal {
    private NativeSignal(){}
    static BufferedImage draw(int size){
        BufferedImage icon=new BufferedImage(size,size,BufferedImage.TYPE_INT_ARGB);
        Graphics2D g=icon.createGraphics();
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
        g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BICUBIC);
        g.scale(size/140.,size/140.);g.translate(70,70);
        g.setPaint(new RadialGradientPaint(0,0,67,new float[]{0,.74f,1},
                new Color[]{new Color(0x06142b),new Color(0x082954),new Color(13,78,147,0)}));
        g.fillOval(-67,-67,134,134);
        for(int ring:new int[]{47,54,65}){
            g.setColor(new Color(107,194,255,ring==47?147:61));
            g.drawOval(-ring,-ring,2*ring,2*ring);
        }
        for(int i=0;i<90;i++){
            double t=i*Math.PI/45,c=Math.cos(t),s=Math.sin(t),r=i%5==0?63:60;
            g.setColor(new Color(134,215,255,i%5==0?200:87));
            g.draw(new Line2D.Double(c*57,s*57,c*r,s*r));
        }
        g.setPaint(new GradientPaint(0,-46,new Color(0x061830),0,46,new Color(0x104783)));
        g.fillOval(-46,-46,92,92);
        g.setStroke(new BasicStroke(2f,BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND));
        for(int angle:new int[]{20,200}){
            g.setColor(new Color(0x65ccff));g.drawArc(-65,-65,130,130,angle,36);
            g.setColor(new Color(0xbbf1ff));g.drawArc(-65,-65,130,130,angle+32,4);
        }
        g.drawImage(mark(168),-42,-42,84,84,null);
        g.dispose();return icon;
    }
}
