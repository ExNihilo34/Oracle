package oracle;
import java.awt.*;
import java.awt.geom.*;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** Stroke icons for native controls. All shapes use a 24 point square. */
final class NativeGlyph implements Icon {
    private final int size;
    private final String name;
    final Color color;
    NativeGlyph(String name,int size,Color color){this.name=name;this.size=size;this.color=color;}
    public int getIconWidth(){return size;}
    public int getIconHeight(){return size;}
    public void paintIcon(Component c,Graphics g,int x,int y){
        Graphics2D a=smooth(g);a.translate(x,y);a.scale(size/24.,size/24.);
        a.setColor(!c.isEnabled()?SOFT:color);
        a.setStroke(new BasicStroke(1.8f,BasicStroke.CAP_ROUND,BasicStroke.JOIN_ROUND));
        switch(name){
            case "council": a.drawOval(9,3,6,6);a.drawOval(2,15,6,6);a.drawOval(16,15,6,6);
                a.drawLine(12,9,12,13);a.drawLine(12,13,7,16);a.drawLine(12,13,17,16);break;
            case "mic": a.drawRoundRect(9,2,6,13,6,6);a.drawArc(5,5,14,13,180,180);
                a.drawLine(12,18,12,22);a.drawLine(9,22,15,22);break;
            case "devices": path(a,11,16,2,16,2,4,18,4,18,8);a.drawLine(5,20,11,20);
                a.drawRoundRect(14,9,8,13,3,3);a.drawLine(17,19,19,19);break;
            case "screen": path(a,18,17,22,17,22,4,2,4,2,17,8,17);path(a,10,10,18,15,14,16,12,21,10,10);break;
            case "thumbDown":a.rotate(Math.PI,12,12);
            case "thumbUp":
                a.drawRoundRect(2,10,4,11,1,1);
                path(a,7,11,11,6,12,2,14,2,15,4,14,9,20,9,22,11,20,19,18,21,11,21,7,20);break;
            case "help":a.drawOval(2,2,20,20);a.drawArc(9,6,6,6,0,180);path(a,15,9,15,10,12,13,12,14);a.fillOval(11,16,2,2);break;
            case "chevron":path(a,5,9,12,16,19,9);break;
            case "archive":a.drawRoundRect(2,4,20,5,2,2);path(a,4,9,4,20,20,20,20,9);a.drawLine(9,13,15,13);break;
            case "pin":path(a,8,3,16,3,15,10,19,15,5,15,9,10,8,3);a.drawLine(12,15,12,22);break;
            case "books":a.drawRoundRect(3,4,5,16,1,1);a.drawLine(11,4,11,20);path(a,14,5,18,4,22,19,18,20,14,5);break;
            case "star":path(a,12,2,15,9,22,9,16,14,18,22,12,18,6,22,8,14,2,9,9,9,12,2);break;
            case "search": a.drawOval(3,3,13,13);a.drawLine(14,14,21,21);break;
            case "close": a.drawLine(5,5,19,19);a.drawLine(5,19,19,5);break;
            case "expand":path(a,4,10,4,4,10,4);path(a,14,4,20,4,20,10);path(a,20,14,20,20,14,20);path(a,10,20,4,20,4,14);break;
            case "collapse":path(a,4,10,10,10,10,4);path(a,14,4,14,10,20,10);path(a,20,14,14,14,14,20);path(a,10,20,10,14,4,14);break;
            case "plus": a.drawLine(12,4,12,20);a.drawLine(4,12,20,12);break;
            case "panel": a.drawRoundRect(2,4,20,16,4,4);a.drawLine(9,4,9,20);break;
            case "chat": path(a,5,18,3,16,3,6,5,4,19,4,21,6,21,16,19,18,11,18,6,21,6,18);break;
            case "quote":
                for(int dx:new int[]{4,13}){a.drawRoundRect(dx,6,6,6,2,2);a.drawArc(dx-2,6,8,12,270,90);}break;
            case "edit": path(a,4,20,5,15,17,3,21,7,9,19,4,20);a.drawLine(14,6,18,10);break;
            case "new": path(a,11,4,5,4,3,6,3,19,5,21,18,21,20,19,20,13);path(a,9,15,10,11,19,2,22,5,13,14,9,15);break;
            case "code": path(a,7,6,2,12,7,18);path(a,17,6,22,12,17,18);path(a,14,4,10,20);break;
            case "copy": a.drawRoundRect(8,8,13,13,3,3);path(a,15,5,15,4,13,2,4,2,2,4,2,14,4,16,5,16);break;
            case "photo": a.drawRoundRect(2,3,20,18,4,4);a.drawOval(6,7,3,3);path(a,3,17,8,13,12,16,17,10,22,15);break;
            case "video": a.drawRoundRect(2,5,14,14,4,4);path(a,16,10,22,6,22,18,16,14);break;
            case "film": a.drawRoundRect(2,3,20,18,3,3);for(int k:new int[]{6,18}){a.drawLine(k,3,k,21);for(int i=7;i<=17;i+=5)a.drawLine(k<12?2:18,i,k<12?6:22,i);}a.drawLine(6,12,18,12);break;
            case "monitor": path(a,2,13,6,13,9,4,14,20,17,11,22,11);break;
            case "cpu": a.drawRoundRect(5,5,14,14,3,3);a.drawRect(9,9,6,6);for(int k=8;k<=16;k+=4){a.drawLine(k,2,k,4);a.drawLine(k,20,k,22);a.drawLine(2,k,4,k);a.drawLine(20,k,22,k);}break;
            case "arrow": case "send": path(a,5,11,12,4,19,11);a.drawLine(12,4,12,20);break;
            case "down": path(a,5,13,12,20,19,13);a.drawLine(12,20,12,4);break;
            case "previous":path(a,15,5,8,12,15,19);break;
            case "next":path(a,9,5,16,12,9,19);break;
            case "right": path(a,14,6,20,12,14,18);a.drawLine(4,12,20,12);break;
            case "check": path(a,4,12,10,18,20,6);break;
            case "stop": a.fillRoundRect(5,5,14,14,3,3);break;
            case "play": path(a,7,3,21,12,7,21,7,3);break;
            case "external": path(a,13,3,21,3,21,11);path(a,10,14,21,3);path(a,8,5,5,5,3,7,3,19,5,21,17,21,19,19,19,16);break;
            case "sliders": for(int i=0;i<3;i++){int k=5+i*7,t=i==1?15:9;a.drawLine(3,k,t-3,k);a.drawLine(t+3,k,21,k);a.drawOval(t-2,k-2,4,4);}break;
            case "folder":path(a,2,8,2,4,9,4,12,7,20,7,22,9,22,18,20,20,4,20,2,18,2,8);break;
            case "history": case "refresh": case "retry": a.drawArc(3,3,18,18,150,300);path(a,3,3,3,9,9,9);if(name.equals("history"))path(a,12,7,12,12,16,14);break;
            case "download":path(a,12,3,12,15);path(a,7,10,12,15,17,10);path(a,3,16,3,20,21,20,21,16);break;
            case "wand":path(a,3,18,14,7,17,10,6,21,3,18);a.drawLine(11,10,14,13);star(a,19,5,3);star(a,6,6,3);break;
            case "rain": for(int i=0;i<4;i++){int k=4+5*i,t=3+(i%2)*4;a.drawLine(k,t,k,t+8);a.drawLine(k,t+12,k,t+13);}break;
            case "spark":default:star(a,10,13,8);star(a,19,5,3);break;
        }
        a.dispose();
    }
    private static void star(Graphics2D g,int x,int y,int r){int b=Math.max(1,r/4);
        path(g,x,y-r,x+b,y-b,x+r,y,x+b,y+b,x,y+r,x-b,y+b,x-r,y,x-b,y-b,x,y-r);}
    private static void path(Graphics2D g,int...p){
        Path2D path=new Path2D.Float();path.moveTo(p[0],p[1]);
        for(int i=2;i<p.length;i+=2)path.lineTo(p[i],p[i+1]);g.draw(path);
    }
}
