package oracle;
import javax.swing.*;
public final class NativeActionsTest {
    public static void main(String[] args)throws Exception{
        SwingUtilities.invokeAndWait(()->{
            NativeDesktop d=new NativeDesktop("http://127.0.0.1:12345/");
            try{
                int expected=NativeActions.commands.length-(d.root.getActionMap().get("Open Trinity")==null?1:0);
                if(NativeActions.matches(d.root,"").size()!=expected || NativeActions.matches(d.root,"Ctrl+Shift+F").size()!=1 ||
                        NativeActions.matches(d.root,"PrOjEcT").size()!=1 || NativeActions.matches(d.root,"unknown").size()!=0)
                    throw new AssertionError();
            }finally{d.close();}
        });
        System.out.println("Action inventory, installed features, shortcut and case-insensitive filtering passed.");
    }
}
