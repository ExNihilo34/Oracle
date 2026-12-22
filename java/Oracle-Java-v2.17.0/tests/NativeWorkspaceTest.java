package oracle;
import java.awt.*;
import javax.swing.*;
public final class NativeWorkspaceTest {
    private static void layout(Container c){
        c.doLayout();for(Component b:c.getComponents())if(b instanceof Container && b.isVisible())layout((Container)b);
    }
    private static Component find(Container p,String caption){
        for(Component c:p.getComponents()){
            if(c instanceof AbstractButton && caption.equals(((AbstractButton)c).getText()))return c;
            if(c instanceof JComponent && caption.equals(c.getAccessibleContext().getAccessibleName()))return c;
            if(c instanceof Container){Component r=find((Container)c,caption);if(r!=null)return r;}
        }
        return null;
    }
    private static Rectangle visible(JComponent panel,String caption){
        Component c=find(panel,caption);if(c==null)throw new AssertionError(caption);
        Rectangle r=SwingUtilities.convertRectangle(c.getParent(),c.getBounds(),panel);
        if(!new Rectangle(panel.getSize()).contains(r) || r.width<=0 || r.height<=0)throw new AssertionError(caption+" "+r);
        return r;
    }
    private static void check(){
        NativeDesktop desktop=new NativeDesktop("http://127.0.0.1:12345/");
        JPanel panel=desktop.root;
        try{
            for(int[] rect:new int[][]{{790,568},{1280,740},{3440,1440}}){
                panel.setSize(rect[0],rect[1]);
                for(int i=0;i<2;i++){
                    ((JTextArea)find(panel,"Message Oracle")).setText(i==0?"":"Describe the variety of marine life around an island lighthouse at sunset.");
                    for(int j=0;j<4;j++)layout(panel);
                    Rectangle model=visible(panel,"Chat model"),web=visible(panel,"Web search"),send=visible(panel,"Send");
                    if(model.intersects(web)||web.intersects(send))throw new AssertionError("Toolbar overlap");
                    visible(panel,"Search privacy");visible(panel,"Ask about an image");visible(panel,"Browser");
                    panel.getActionMap().get("Toggle sidebar").actionPerformed(null);
                }
            }
        }finally{desktop.close();}
    }
    public static void main(String[] args)throws Exception{
        for(int mask=0;mask<16;mask++){
            boolean ready=NativeDesktop.canSend((mask&1)==0?"":"chosen",(mask&2)!=0,(mask&4)!=0,(mask&8)!=0);
            if(ready!=(mask==1))throw new AssertionError("Send state "+mask);
        }
        SwingUtilities.invokeAndWait(NativeWorkspaceTest::check);
        System.out.println("Responsive layout, collapsible sidebar, search preview and model toolbar passed.");
    }
}
