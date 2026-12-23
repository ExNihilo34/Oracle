package oracle;
import java.awt.*;
import java.net.URI;
import java.util.function.Consumer;
import javax.swing.*;
import com.google.gson.JsonObject;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;

/** A saved excerpt only. No URL handlers or HTML renderers run in this panel. */
final class NativeCitation extends JPanel {
    static void show(Component owner,JsonObject item){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(owner),"Web source",Dialog.ModalityType.APPLICATION_MODAL);
        NativeCitation card=new NativeCitation(item,uri->{
            try{Desktop.getDesktop().browse(uri);dialog.dispose();}
            catch(Exception blocked){JOptionPane.showMessageDialog(dialog,"Select and copy the address to open it in your browser.");}
        },dialog::dispose);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);dialog.setContentPane(card);
        dialog.setMinimumSize(new Dimension(426,345));dialog.setSize(495,383);dialog.setLocationRelativeTo(owner);
        dialog.setVisible(true);
    }
    NativeCitation(JsonObject item,Consumer<URI> browse,Runnable close){
        super(new BorderLayout(0,12));
        String url=value(item,"url");
        if(!WebSearch.publicLink(url))throw new IllegalArgumentException("Choose a public web source.");
        URI uri=URI.create(url);
        setBackground(BG);setBorder(inset(20,22));
        JLabel site=label(uri.getHost(),15,MINT,true);site.setIcon(glyph("external",17,MINT));
        String headline=compact(value(item,"title"),180);
        JLabel title=label(headline,20,FG,true);title.setFont(display(20,true));
        String snippet=compact(value(item,"snippet"),420);
        JTextArea excerpt=plain("Saved excerpt",snippet.isEmpty()?"No saved excerpt.":snippet);
        JTextArea address=plain("Source address",url);address.setFont(font(13,false));
        add(stack(6,site,title,note("Saved search excerpt")),BorderLayout.NORTH);
        add(scroll(excerpt,PANEL));
        JScrollPane path=scroll(address,PANEL);path.setPreferredSize(new Dimension(355,55));
        JButton visit=button("Open in browser",true,()->browse.accept(uri));
        JButton back=button("Close",false,close);
        add(stack(10,path,line(panel(new BorderLayout()),row(6,back,visit),6)),BorderLayout.SOUTH);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Close source",close);
    }
    private static JTextArea plain(String name,String value){
        JTextArea text=NativeTheme.text(name,2);text.setText(value);text.setEditable(false);
        text.setCaretPosition(0);text.setBorder(inset(8,10));return text;
    }
}
