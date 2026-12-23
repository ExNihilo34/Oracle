package oracle;

import java.awt.*;
import java.nio.file.*;
import java.util.concurrent.atomic.AtomicReference;
import javax.swing.*;
import static oracle.Util.*;
public final class NativeTableTest {
    private static void check(boolean b){if(!b)throw new AssertionError();}
    private static NativeTable find(Container parent){
        for(Component child:parent.getComponents())if(child instanceof NativeTable)return (NativeTable)child;
        else if(child instanceof Container){
            NativeTable hit=find((Container)child);if(hit!=null)return hit;
        }
        return null;
    }
    private static void measure(Container parent){
        parent.doLayout();
        for(Component c:parent.getComponents())if(c instanceof Container && c.isVisible())measure((Container)c);
    }
    private static void capture(String[] args,NativeTranscript t,int width){
        t.setSize(width,600);for(int i=0;i<4;i++)measure(t);
        NativeTable table=find(t);
        check(table!=null && table.getWidth()<=Math.min(742,width) && table.getWidth()>0);
        for(Component c:table.getComponents())if(c.isVisible()){
            check(c.getHeight()>=c.getPreferredSize().height);
            check(new Rectangle(table.getSize()).contains(c.getBounds()));
        }
        check(table.getComponent(0).isVisible()==(width>430));
        if(args.length==0)return;
        java.awt.image.BufferedImage image=new java.awt.image.BufferedImage(width,600,java.awt.image.BufferedImage.TYPE_INT_RGB);
        Graphics2D g=image.createGraphics();
        try{t.printAll(g);javax.imageio.ImageIO.write(image,"png",Paths.get(args[0],"table-"+width+".png").toFile());}
        catch(Exception err){throw new AssertionError(err);}finally{g.dispose();}
    }
    public static void main(String[] args)throws Exception{
        EventQueue.invokeAndWait(()->{
            String rows="| Month | Destination | Season | Notes |\n| --- | :--- | ---: | --- |\n"
                    +"| May | Port Angeles | Spring | Short shoreline walk |\n| June | North Bend | Summer | Picnic by the river |";
            check(NativeTable.parse(new String[]{"a|b","---|---","one"},0)==null);
            check(NativeTable.parse(new String[]{"a|b","---|---","one|two|three"},0)==null);
            check(NativeTable.split("| a\\|b | c |")[0].equals("a|b"));
            NativeTable ids=NativeTable.parse(new String[]{"No.|Label","---|---","-12.5|=2+2","@name|A\tB"},0);
            check(ids!=null && ids.tabbed().equals("No.\tLabel\n-12.5\t'=2+2\n'@name\tA B"));
            ids.measure(150);
            check(ids.tabbed().startsWith("No.\tLabel\n-12.5") && ids.summary().startsWith("2 rows"));
            NativeTranscript t=new NativeTranscript(null);
            AtomicReference<String> quote=new AtomicReference<>();t.quotations(quote::set);
            t.display(obj("id","example","messages",new Object[]{obj("role","assistant","content",
                    "### A pair of weekend trips\n\n"+rows+"\n\nBring a rain jacket for either trip.")}));
            for(int width:new int[]{430,790,1550}){
                capture(args,t,width);
                check(find(t).tabbed().contains("May\tPort Angeles\tSpring\tShort shoreline walk"));
            }
            JTextArea cell=(JTextArea)find(t).getComponent(5);
            check(!cell.isEditable() && cell.getText().equals("Port Angeles"));
            cell.select(0,4);check(find(t).selection().equals("Port"));
            t.zoom(4);measure(t);
            check(cell.getFont().getSize()==19);
            t.display(obj("id","code","messages",new Object[]{obj("role","assistant","content","~~~text\n"+rows+"\n~~~")}));
            check(find(t)==null);t.reset();
        });
        System.out.println("Markdown tables, escaped separators, reflow, zoom, selection, malformed input and code boundaries passed.");
    }
}
