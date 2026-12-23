package oracle;
import javax.swing.*;
import java.awt.*;
import java.awt.image.BufferedImage;
public final class NativeThinkingTest {
    static void layout(Container c){c.doLayout();for(Component child:c.getComponents())if(child instanceof Container)layout((Container)child);}
    public static void main(String[] args)throws Exception{
        for(String key:new String[]{"auto","off","low","medium","high"}){
            if(!NativeThinking.label(key).equalsIgnoreCase(key))throw new AssertionError();
        }
        if(!"Auto".equals(NativeThinking.label("not-supported")))throw new AssertionError();
        SwingUtilities.invokeAndWait(()->{
            String[] picked={null};JPopupMenu menu=NativeThinking.menu("medium",value->picked[0]=value);
            if(menu.getComponentCount()!=7 || picked[0]!=null)throw new AssertionError();
            menu.setSize(menu.getPreferredSize());layout(menu);layout(menu);
            if(menu.getWidth()>340)throw new AssertionError("Effort menu too wide");
            for(int i=1;i<=5;i++){
                JMenuItem item=(JMenuItem)menu.getComponent(i);
                if(item.getWidth()<295 || item.getHeight()<45 ||
                   item.getAccessibleContext().getAccessibleName().contains("selected")!=(i==4))throw new AssertionError(i);
                item.doClick(0);if(!item.getActionCommand().equals(picked[0]))throw new AssertionError();
            }
            if(args.length>0){
                BufferedImage image=new BufferedImage(menu.getWidth(),menu.getHeight(),BufferedImage.TYPE_INT_RGB);
                Graphics2D g=image.createGraphics();menu.printAll(g);g.dispose();
                try{javax.imageio.ImageIO.write(image,"PNG",new java.io.File(args[0],"effort.png"));}catch(Exception e){throw new AssertionError(e);}
            }
        });
        System.out.println("Thinking options and unknown choice fallback passed.");
    }
}
