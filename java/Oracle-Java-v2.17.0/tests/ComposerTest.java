package oracle;
import java.awt.*;
import javax.swing.*;
public final class ComposerTest {
    private static void layout(Container c){
        c.doLayout();for(Component d:c.getComponents())if(d instanceof Container && d.isVisible())layout((Container)d);
    }
    private static void test(){
        NativeDesktop desktop=new NativeDesktop("http://127.0.0.1:12345/");
        try{
            for(int[] size:new int[][]{{790,568},{1350,790},{3440,1440}}){
                JPanel root=desktop.root;root.setSize(size[0],size[1]);
                JTextArea draft=(JTextArea)find(root,"Message Oracle");
                draft.setText("");for(int i=0;i<4;i++)layout(root);
                int before=draft.getVisibleRect().height;
                draft.setText(String.join("\n",java.util.Collections.nCopies(40,"A draft with several lines.")));
                for(int i=0;i<5;i++)layout(root);
                if(draft.getVisibleRect().height<=before)throw new AssertionError("Draft did not expand");
                Component send=find(root,"Send");
                if(!new Rectangle(root.getSize()).contains(SwingUtilities.convertRectangle(send.getParent(),send.getBounds(),root)))
                    throw new AssertionError("Send outside window");
            }
        }finally{desktop.close();}
    }
    private static Component find(Container p,String name){
        for(Component c:p.getComponents()){
            if(c instanceof JComponent && name.equals(c.getAccessibleContext().getAccessibleName()))return c;
            if(c instanceof Container){Component match=find((Container)c,name);if(match!=null)return match;}
        }
        return null;
    }
    public static void main(String[] args)throws Exception{
        SwingUtilities.invokeAndWait(ComposerTest::test);
        System.out.println("Long draft growth and controls passed.");
    }
}
