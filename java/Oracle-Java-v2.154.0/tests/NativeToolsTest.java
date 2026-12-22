package oracle;

import java.awt.*;
import java.awt.event.*;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** Exercise the real keyboard maps on the EDT without opening a file picker or starting a model. */
public final class NativeToolsTest {
    private static void check(boolean ok,String name){if(!ok)throw new AssertionError(name);}
    private static void press(JTextArea draft,String stroke){
        KeyStroke key=stroke.length()==1?KeyStroke.getKeyStroke(stroke.charAt(0)):KeyStroke.getKeyStroke(stroke);
        Action action=draft.getActionMap().get(draft.getInputMap().get(key));
        check(action!=null,"Missing key "+stroke);
        action.actionPerformed(new ActionEvent(draft,ActionEvent.ACTION_PERFORMED,stroke));
    }
    private static void run(){
        JTextArea draft=text("Message Oracle",1);
        JButton plus=new JButton("+"),think=new JButton("Think");
        JCheckBox web=new JCheckBox("Web",true);
        int[] calls=new int[7];
        think.addActionListener(e->calls[1]++);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Send",()->calls[3]++);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ESCAPE"),"Stop",()->calls[4]++);
        NativeTools tools=new NativeTools(draft,plus,web,think,()->calls[0]++,()->calls[2]++,()->calls[5]++,()->calls[6]++);
        InputMap defaults=draft.getInputMap();
        press(draft,"/");
        check(tools.menu.isVisible() && draft.getText().equals("/"),"Initial slash");
        draft.replaceSelection("home");
        press(draft,"/");draft.replaceSelection("example");
        check(!tools.menu.isVisible() && draft.getText().equals("/home/example"),"Literal path");
        check(draft.getInputMap()==defaults,"Normal bindings restored");
        draft.setText("/");
        check(!tools.menu.isVisible(),"Paste must not launch tools");
        draft.setText("");
        press(draft,"/");press(draft,"ESCAPE");
        check(!tools.menu.isVisible() && draft.getText().isEmpty() && calls[4]==0,"Escape closes tools before stop");
        press(draft,"/");press(draft,"DOWN");press(draft,"ENTER");
        check(calls[0]==1 && draft.getText().isEmpty(),"Attach without trigger in draft");
        press(draft,"/");press(draft,"DOWN");press(draft,"DOWN");press(draft,"ENTER");
        check(!web.isSelected() && draft.getText().isEmpty(),"Search switch");
        press(draft,"/");draft.replaceSelection("We");draft.replaceSelection("B");press(draft,"ENTER");
        check(web.isSelected() && calls[3]==0 && draft.getText().isEmpty(),"Typed web shortcut");
        press(draft,"/");draft.replaceSelection("web");press(draft,"ESCAPE");
        check(!tools.menu.isVisible() && draft.getText().equals("/web"),"Keep literal text on Escape");
        draft.setText("");press(draft,"/");draft.replaceSelection("think");draft.replaceSelection("/notes");
        check(!tools.menu.isVisible() && draft.getText().equals("/think/notes"),"Typed path");
        draft.setText("");web.setSelected(false);web.setEnabled(false);
        press(draft,"/");draft.replaceSelection("web");press(draft,"ENTER");
        check(!web.isSelected() && calls[3]==0 && tools.menu.isVisible(),"Disabled tool must not submit");
        press(draft,"ESCAPE");draft.setText("");
        press(draft,"/");press(draft,"DOWN");press(draft,"DOWN");press(draft,"ENTER");
        check(calls[1]==1 && !web.isSelected(),"Skip unavailable options");
        for(String command:new String[]{"files","model"}){press(draft,"/");draft.replaceSelection(command);press(draft,"ENTER");}
        check(calls[5]==1 && calls[6]==1 && calls[3]==0 && draft.getText().isEmpty(),"Pick a file or model without sending");
        draft.setText("Keep this draft");draft.select(2,6);
        plus.doClick(0);press(draft,"UP");press(draft,"ENTER");
        check(calls[2]==1 && draft.getText().equals("Keep this draft") && draft.getSelectionEnd()==6,"Prompt tool retains draft");
        plus.doClick(0);plus.doClick(0);
        check(!tools.menu.isVisible(),"Plus toggles");
        plus.doClick(0);press(draft,"control ENTER");
        check(!tools.menu.isVisible() && calls[3]==0,"No automatic send");
        press(draft,"ENTER");press(draft,"ESCAPE");
        check(calls[3]==1 && calls[4]==1,"Normal send and stop still present");
        draft.setText("");draft.setEditable(false);press(draft,"/");
        check(!tools.menu.isVisible() && draft.getText().isEmpty(),"Read only");
    }
    private static <T extends JComponent> T find(Container parent,Class<T> kind,String label){
        for(Component c:parent.getComponents()){
            if(kind.isInstance(c) && label.equals(c.getAccessibleContext().getAccessibleName()))return kind.cast(c);
            if(c instanceof Container){T result=find((Container)c,kind,label);if(result!=null)return result;}
        }
        return null;
    }
    private static void layout(Container c){
        c.doLayout();
        for(Component child:c.getComponents())if(child.isVisible() && child instanceof Container)layout((Container)child);
    }
    private static void integrated(){
        NativeDesktop desktop=new NativeDesktop("http://127.0.0.1:12345/");
        try{
            JPanel root=desktop.root;
            JTextArea draft=find(root,JTextArea.class,"Message Oracle");
            JPanel menu=find(root,JPanel.class,"Message tools");
            check("Actions".equals(draft.getInputMap().get(KeyStroke.getKeyStroke("control SLASH"))),"Shortcut finder");
            JCheckBox web=find(root,JCheckBox.class,"Web search");
            boolean before=web.isSelected();
            press(draft,"/");
            for(int[] size:new int[][]{{790,568},{1274,816},{3440,1400}}){
                root.setSize(size[0],size[1]);layout(root);layout(root);
                Rectangle box=SwingUtilities.convertRectangle(menu.getParent(),menu.getBounds(),root);
                Rectangle input=SwingUtilities.convertRectangle(draft.getParent(),draft.getBounds(),root);
                check(new Rectangle(root.getSize()).contains(box) && !box.intersects(input),"Message tools layout");
            }
            press(draft,"DOWN");press(draft,"DOWN");press(draft,"ENTER");
            check(web.isSelected()!=before && !menu.isVisible(),"Desktop web toggle");
            root.getActionMap().get("Expand draft").actionPerformed(null);
            press(draft,"/");draft.replaceSelection("thi");
            for(int[] size:new int[][]{{790,568},{1274,816},{3440,1400}}){
                root.setSize(size[0],size[1]);layout(root);layout(root);
                Rectangle box=SwingUtilities.convertRectangle(menu.getParent(),menu.getBounds(),root);
                Rectangle input=SwingUtilities.convertRectangle(draft,draft.getVisibleRect(),root);
                check(menu.isVisible() && new Rectangle(root.getSize()).contains(box) && !box.intersects(input),
                    "Tools must leave space for an expanded draft");
            }
            press(draft,"ESCAPE");
            check(draft.getText().equals("/thi"),"Keep command text on dismissal");
        }finally{desktop.close();}
    }
    public static void main(String[] args)throws Exception{
        SwingUtilities.invokeAndWait(()->{run();integrated();});
        System.out.println("Typed slash, literal paths, plus, tool actions, draft retention and desktop keyboard navigation passed.");
    }
}
