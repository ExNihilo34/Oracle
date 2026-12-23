package oracle;
import java.awt.*;
import javax.swing.*;
public final class ComposerTest {
    private static void layout(Container c){
        c.doLayout();for(Component d:c.getComponents())if(d instanceof Container && d.isVisible())layout((Container)d);
    }
    private static String[] output;
    private static void test(){
        NativeDesktop desktop=new NativeDesktop("http://127.0.0.1:12345/");
        try{
            for(int[] size:new int[][]{{790,568},{1350,790},{3440,1440}}){
                JPanel root=desktop.root;root.setSize(size[0],size[1]);
                JTextArea draft=(JTextArea)find(root,"Message Oracle");
                draft.setText("");for(int i=0;i<4;i++)layout(root);
                root.getActionMap().get("Larger text").actionPerformed(null);
                if(draft.getFont().getSize()!=19)throw new AssertionError("Larger draft");
                root.getActionMap().get("Reset text").actionPerformed(null);
                if(draft.getFont().getSize()!=17)throw new AssertionError("Reset draft");
                int before=draft.getVisibleRect().height;
                draft.setText("From “Field notes”\n\n> Watch the tide pools\n\n");
                draft.setCaretPosition(draft.getText().length());
                for(int i=0;i<5;i++)layout(root);
                if(draft.getVisibleRect().height<draft.getPreferredSize().height)
                    throw new AssertionError("Clipped quotation at "+size[0]+" "+draft.getVisibleRect()+" "+draft.getPreferredSize());
                draft.setText(String.join("\n",java.util.Collections.nCopies(40,"A draft with several lines.")));
                for(int i=0;i<5;i++)layout(root);
                if(draft.getVisibleRect().height<=before)throw new AssertionError("Draft did not expand");
                int compact=draft.getVisibleRect().height;
                draft.select(10,24);String retained=draft.getSelectedText();
                root.getActionMap().get("Expand draft").actionPerformed(null);
                for(int i=0;i<4;i++)layout(root);
                if(draft.getVisibleRect().height<=compact || !retained.equals(draft.getSelectedText()))
                    throw new AssertionError("Expand did not preserve draft");
                if(output.length>0){
                    java.awt.image.BufferedImage shot=new java.awt.image.BufferedImage(size[0],size[1],java.awt.image.BufferedImage.TYPE_INT_RGB);
                    Graphics2D g=shot.createGraphics();root.printAll(g);g.dispose();
                    try{javax.imageio.ImageIO.write(shot,"png",new java.io.File(output[0],"expanded-"+size[0]+".png"));}catch(Exception ex){throw new AssertionError(ex);}
                }
                draft.getActionMap().get("Stop").actionPerformed(null);
                for(int i=0;i<4;i++)layout(root);
                if(draft.getVisibleRect().height!=compact || !retained.equals(draft.getSelectedText()))
                    throw new AssertionError("Collapse did not preserve draft");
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
        output=args;SwingUtilities.invokeAndWait(ComposerTest::test);
        System.out.println("Long draft growth and controls passed.");
    }
}
