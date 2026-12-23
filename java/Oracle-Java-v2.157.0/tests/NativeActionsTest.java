package oracle;
import javax.swing.*;
public final class NativeActionsTest {
    public static void main(String[] args)throws Exception{
        SwingUtilities.invokeAndWait(()->{
            NativeDesktop d=new NativeDesktop("http://127.0.0.1:12345/");
            try{
                if(NativeActions.matches(d.root,"memory monitor").size()!=1 ||
                        !"Monitor".equals(d.root.getInputMap(JComponent.WHEN_IN_FOCUSED_WINDOW).get(KeyStroke.getKeyStroke("control 7"))))
                    throw new AssertionError("Monitor shortcut");
                if(NativeActions.matches(d.root,"borrow machines").size()!=1 ||
                        !"Machines".equals(d.root.getInputMap(JComponent.WHEN_IN_FOCUSED_WINDOW).get(KeyStroke.getKeyStroke("control 8"))))
                    throw new AssertionError("Machines shortcut");
                int expected=NativeActions.commands.length-(d.root.getActionMap().get("Open Trinity")==null?1:0);
                if(NativeActions.matches(d.root,"").size()!=expected || NativeActions.matches(d.root,"Ctrl+Shift+F").size()!=1 ||
                        NativeActions.matches(d.root,"Dócuments files").size()!=1 || NativeActions.matches(d.root,"Ctrl+O picture").size()!=1 ||
                        NativeActions.matches(d.root,"PrOjEcT").size()!=3 || NativeActions.matches(d.root,"unknown").size()!=0)
                    throw new AssertionError();
            }finally{d.close();}
        });
        System.out.println("Action inventory, installed features, shortcut and case-insensitive filtering passed.");
    }
}
