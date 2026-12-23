package oracle;
import java.awt.*;
import javax.swing.*;
public final class NativeWorkspaceTest {
    private static void layout(Container c){
        c.doLayout();for(Component b:c.getComponents())if(b instanceof Container && b.isVisible())layout((Container)b);
    }
    private static Component find(Container p,String caption){
        for(Component c:p.getComponents()){
            if(!c.isVisible())continue;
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
        NativeDesktop.Recent<Integer> rows=new NativeDesktop.Recent<>();
        int[] events={0};
        rows.addListDataListener(new javax.swing.event.ListDataListener(){
            public void intervalAdded(javax.swing.event.ListDataEvent e){events[0]++;}
            public void intervalRemoved(javax.swing.event.ListDataEvent e){events[0]++;}
            public void contentsChanged(javax.swing.event.ListDataEvent e){events[0]++;}
        });
        java.util.List<Integer> many=new java.util.ArrayList<>();
        for(int i=0;i<5000;i++)many.add(i);
        rows.replace(many);rows.replace(many);
        if(events[0]!=1 || rows.getElementAt(4999)!=4999)throw new AssertionError("Batch chats");
        rows.replace(java.util.Arrays.asList(12,31));
        if(events[0]!=3 || rows.size()!=2 || rows.getElementAt(0)!=12)throw new AssertionError("Filter chats");
        NativeDesktop desktop=new NativeDesktop("http://127.0.0.1:12345/");
        JPanel panel=desktop.root;desktop.chooseEffort("high");
        try{
            for(int[] rect:new int[][]{{790,568},{1280,740},{3440,1440}}){
                panel.setSize(rect[0],rect[1]);
                for(int i=0;i<2;i++){
                    ((JTextArea)find(panel,"Message Oracle")).setText(i==0?"":"Describe the variety of marine life around an island lighthouse at sunset.");
                    for(int j=0;j<4;j++)layout(panel);
                    Rectangle model=visible(panel,"Chat model"),web=visible(panel,"Web search"),send=visible(panel,"Send");
                    Rectangle effort=visible(panel,"Thinking effort · High");
                    if(web.getMaxX()>effort.x || effort.getMaxX()>model.x || model.getMaxX()>send.x)
                        throw new AssertionError("Toolbar order");
                    JButton level=(JButton)find(panel,"Thinking effort · High");
                    if(!level.getText().endsWith("High"))throw new AssertionError("Active effort hidden at "+rect[0]);
                    if(i==0){
                        Rectangle fresh=visible(panel,"New chat"),pins=visible(panel,"Pinned");
                        Rectangle projects=visible(panel,"Projects"),add=visible(panel,"Create a project");
                        if(projects.getMaxX()>add.x || add.width<30 || projects.y!=add.y)throw new AssertionError("Project shortcut");
                        Rectangle library=visible(panel,"Your library"),search=visible(panel,"Search chat titles and previews");
                        Rectangle machines=visible(panel,"Machines"),monitor=visible(panel,"Monitor");
                        checkUtilityWidth(panel,"Machines",machines);checkUtilityWidth(panel,"Monitor",monitor);
                        if(machines.getMaxX()>monitor.x)throw new AssertionError("Machines and monitor overlap");
                        if(fresh.y>=pins.y || pins.y>=library.y || search.y<panel.getHeight()/2)
                            throw new AssertionError("Sidebar order");
                        if(visible(panel,"Message Oracle").width>756)throw new AssertionError("Composer width");
                    }
                    visible(panel,"Search privacy");visible(panel,"Ask about an image");visible(panel,"Browser");
                    panel.getActionMap().get("Toggle sidebar").actionPerformed(null);
                }
            }
        }finally{desktop.close();}
    }
    private static void checkUtilityWidth(JPanel panel,String name,Rectangle bounds){
        if(bounds.width<find(panel,name).getPreferredSize().width)throw new AssertionError(name+" clipped");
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
