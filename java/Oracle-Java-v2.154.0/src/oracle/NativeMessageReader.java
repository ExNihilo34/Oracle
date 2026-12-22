package oracle;

import java.awt.*;
import java.util.ArrayList;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** A read-only view of one message snapshot with a small document on the event thread. */
final class NativeMessageReader extends JPanel {
    private final String source;
    private final ArrayList<Integer> boundaries=new ArrayList<>();
    private int page;
    final JTextArea body=text("Full message",0);
    final NativePageFind find=new NativePageFind(body);
    final JLabel counter=note("");
    final JTextField jump=new JTextField(3);
    final JButton previous=button("Previous",false,()->turn(-1));
    final JButton next=button("Next",false,()->turn(1));

    NativeMessageReader(String content,Font font,Runnable close){this(content,font,close,"Full message");}
    NativeMessageReader(String content,Font font,Runnable close,String caption){
        super(new BorderLayout(0,12));setBackground(BG);setBorder(inset(16,20));
        source=content;
        body.getAccessibleContext().setAccessibleName(caption);
        paginate(0,0);find.whole(source,this::revealMatch);
        body.setEditable(false);body.setBorder(inset(15,17));body.setFont(font);
        JLabel heading=label(caption,20,FG,true);
        heading.setFont(serif(20,true));
        JButton lookup=button("Find",false,find::open);
        lookup.setIcon(glyph("search",14,INK));lookup.setToolTipText("Search all pages  (Ctrl+F)");
        JPanel header=panel(new BorderLayout(0,8));
        header.add(line(heading,row(4,lookup,button("Close",false,close)),6),BorderLayout.NORTH);
        header.add(find);
        add(header,BorderLayout.NORTH);add(scroll(body,PANEL));
        jump.setBorder(inset(5,7));jump.setBackground(PANEL);jump.setForeground(FG);jump.setCaretColor(MINT);
        jump.setFont(font(14,true));jump.setHorizontalAlignment(JTextField.CENTER);
        jump.getAccessibleContext().setAccessibleName("Go to page");
        jump.setToolTipText("Type a page number and press Enter  (Ctrl+G)");
        jump.addActionListener(e->{
            try{
                int target=Integer.parseInt(jump.getText().trim());
                if(target>=1 && target<boundaries.size()){turn(target-1-page);body.requestFocusInWindow();return;}
            }catch(NumberFormatException invalid){/* Reset below. */}
            jump.setText(String.valueOf(page+1));jump.selectAll();counter.setForeground(WARN);
            jump.getAccessibleContext().setAccessibleDescription("Choose a page from 1 to "+(boundaries.size()-1));
        });
        add(line(row(4,note("Page"),jump,counter),row(5,previous,next),5),BorderLayout.SOUTH);
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control G"),"Go to page",()->{jump.requestFocusInWindow();jump.selectAll();});
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt HOME"),"First page",()->turn(-page));
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt END"),"Last page",()->turn(boundaries.size()-2-page));
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("F3"),"Next match",()->match(1));
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("shift F3"),"Previous match",()->match(-1));
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control F"),"Find",find::open);
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt LEFT"),"Previous page",()->turn(-1));
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt RIGHT"),"Next page",()->turn(1));
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("ESCAPE"),"Close",()->{
            if(find.isVisible())find.dismiss();else close.run();
        });
        turn(0);
    }
    private void match(int step){
        if(!find.isVisible() || find.input.getText().isEmpty())find.open();
        else find.step(step);
    }
    private void paginate(int anchor,int endOfMatch){
        boundaries.clear();boundaries.add(0);page=0;
        for(int at=0;at<source.length();){
            int end=Math.min(source.length(),at+8000);
            if(end<source.length()){
                for(int line=end-1;line>=at+6000;line--)if(source.charAt(line)=='\n'){end=line+1;break;}
                if(end>anchor && end<endOfMatch)end=anchor;
                if(Character.isHighSurrogate(source.charAt(end-1)))end--;
            }
            if(at<=anchor && anchor<end)page=boundaries.size()-1;
            boundaries.add(end);at=end;
        }
        if(boundaries.size()==1)boundaries.add(0);
    }
    void reveal(String phrase){
        if(phrase.isEmpty() || phrase.length()>200 || phrase.contains("\n") || phrase.contains("\r"))return;
        find.input.setText(phrase);find.open();find.input.selectAll();
    }
    private int revealMatch(int start,int end){
        if(start<boundaries.get(page) || end>boundaries.get(page+1)){
            paginate(start,end);showPage();
        }
        return boundaries.get(page);
    }
    void turn(int step){
        int index=page+step;
        if(index<0 || index>=boundaries.size()-1)return;
        page=index;showPage();find.pageChanged(boundaries.get(page));
    }
    private void showPage(){
        body.setText(source.substring(boundaries.get(page),boundaries.get(page+1)));
        body.setCaretPosition(0);
        previous.setEnabled(page>0);next.setEnabled(page+2<boundaries.size());
        jump.setText(String.valueOf(page+1));counter.setText("of "+(boundaries.size()-1));counter.setForeground(SOFT);
        String location="Page "+(page+1)+" "+counter.getText();
        body.getAccessibleContext().setAccessibleDescription(location);
        jump.getAccessibleContext().setAccessibleDescription(location);
    }
    static void open(JComponent owner,String content,int delta,String face,String phrase){
        open(owner,content,delta,face,phrase,"Full message","Full message");
    }
    static void open(JComponent owner,String content,int delta,String face,String phrase,String title,String caption){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(owner),title,Dialog.ModalityType.APPLICATION_MODAL);
        Font reading="sans".equals(face)?font(18+delta,false):"mono".equals(face)?
                new Font(Font.MONOSPACED,Font.PLAIN,18+delta):serif(18+delta,false);
        NativeMessageReader reader=new NativeMessageReader(content,reading,dialog::dispose,caption);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);dialog.setContentPane(reader);
        Rectangle bounds=owner.getGraphicsConfiguration().getBounds();
        dialog.setMinimumSize(new Dimension(435,315));
        dialog.setSize(Math.min(850,bounds.width-90),Math.min(800,bounds.height-100));
        dialog.setLocationRelativeTo(owner);
        reader.reveal(phrase);
        EventQueue.invokeLater(()->{
            if(reader.find.isVisible()){reader.find.input.requestFocusInWindow();reader.find.updateMatches();}
            else reader.body.requestFocusInWindow();
        });
        try{dialog.setVisible(true);}finally{dialog.dispose();owner.requestFocusInWindow();}
    }
}
