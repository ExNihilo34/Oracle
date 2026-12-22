package oracle;
import java.awt.*;
import javax.swing.*;
import javax.swing.event.*;
import javax.swing.text.*;
import java.util.regex.*;
import static oracle.NativeTheme.*;

/** Literal search within a library page or across the whole text of a reply. The source highlight is independent of the active match. */
final class NativePageFind extends JPanel {
    private final JTextArea page;
    final JTextField input=new JTextField();
    private final JLabel counter=note("Find on page");
    private final JButton next,previous;
    private final int[] starts=new int[20000],ends=new int[20000];
    private int count,index;
    private Object active;
    private String whole;
    private java.util.function.IntBinaryOperator locate;
    private boolean extra;
    private final Timer pause=new Timer(150,event->scanLargeMessage());
    private SwingWorker<Integer,Void> worker;
    private void cancelScan(){
        pause.stop();
        if(worker!=null){worker.cancel(true);worker=null;}
    }
    @Override public void removeNotify(){cancelScan();super.removeNotify();}
    private void scanLargeMessage(){
        final String query=input.getText(),source=whole;
        if(!isVisible() || query.isEmpty() || query.length()>200)return;
        worker=new SwingWorker<Integer,Void>(){
            private final int[] hits=new int[starts.length*2];
            private boolean more;
            protected Integer doInBackground(){
                Matcher m=Pattern.compile(query,Pattern.LITERAL|Pattern.CASE_INSENSITIVE|Pattern.UNICODE_CASE).matcher(source);
                int n=0;
                while(!isCancelled() && m.find()){
                    if(n==starts.length){more=true;break;}
                    hits[n*2]=m.start();hits[n*2+1]=m.end();n++;
                }
                return n;
            }
            protected void done(){
                if(this!=worker || !isVisible() || isCancelled())return;
                worker=null;
                try{count=get();}
                catch(Exception unavailable){counter.setText("Try again");return;}
                for(int i=0;i<count;i++){starts[i]=hits[i*2];ends[i]=hits[i*2+1];}
                extra=more;displayMatches(query);
            }
        };
        worker.execute();
    }
    void whole(String source,java.util.function.IntBinaryOperator reveal){
        whole=source;locate=reveal;
        input.getAccessibleContext().setAccessibleName("Find in "+page.getAccessibleContext().getAccessibleName().toLowerCase(java.util.Locale.ROOT));
        input.setToolTipText("Search all pages. Use Enter or Shift+Enter to move between matches.");
    }
    void pageChanged(int start){
        if(!isVisible() || whole==null || count==0)return;
        removeHighlight();index=0;
        while(index<count && starts[index]<start)index++;
        index--;
        previous.setEnabled(true);next.setEnabled(true);
        counter.setText(count+(extra?"+":"")+(count==1?" match":" matches"));
        input.getAccessibleContext().setAccessibleDescription(counter.getText());
    }

    NativePageFind(JTextArea text){
        super(new BorderLayout(6,0));
        pause.setRepeats(false);page=text;setOpaque(false);setVisible(false);
        input.getAccessibleContext().setAccessibleName("Find on page");
        input.setFont(font(14,false));input.setForeground(FG);input.setCaretColor(FG);
        input.setBackground(BG);input.setBorder(inset(6,8));input.setSelectionColor(SEL);input.setSelectedTextColor(FG);
        input.setToolTipText("Find text on this page. Use Enter or Shift+Enter to move between matches.");
        previous=option("arrow","Previous match",()->step(-1));
        next=option("down","Next match",()->step(1));
        JButton close=option("close","Close find",this::dismiss);
        add(input);add(row(2,counter,previous,next,close),BorderLayout.EAST);
        input.getDocument().addDocumentListener(new DocumentListener(){
            public void insertUpdate(DocumentEvent e){updateMatches();}
            public void removeUpdate(DocumentEvent e){updateMatches();}
            public void changedUpdate(DocumentEvent e){}
        });
        input.addActionListener(e->step(1));
        key(input,WHEN_FOCUSED,KeyStroke.getKeyStroke("shift ENTER"),"Previous match",()->step(-1));
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Close find",this::dismiss);
    }
    private static JButton option(String icon,String label,Runnable action){
        JButton b=button("",false,action);b.setToolTipText(label);b.setBorder(inset(7,7));
        b.getAccessibleContext().setAccessibleName(label);b.setIcon(glyph(icon,16,INK));b.putClientProperty("quiet",true);
        return b;
    }
    void open(){
        String selected=page.getSelectedText();
        if(selected!=null && !selected.contains("\n") && selected.length()<=200)input.setText(selected);
        setVisible(true);updateMatches();input.requestFocusInWindow();input.selectAll();
    }
    void clear(){
        cancelScan();setVisible(false);removeHighlight();count=0;index=0;input.setText("");
    }
    void dismiss(){clear();page.requestFocusInWindow();}
    private void removeHighlight(){
        if(active!=null)page.getHighlighter().removeHighlight(active);active=null;
    }
    void updateMatches(){
        if(!isVisible())return;
        cancelScan();removeHighlight();index=0;count=0;extra=false;
        String term=input.getText();
        if(!term.isEmpty() && term.length()<=200){
            if(whole!=null && whole.length()>100000){
                previous.setEnabled(false);next.setEnabled(false);
                counter.setText("Searching…");input.getAccessibleContext().setAccessibleDescription(counter.getText());
                pause.restart();return;
            }
            Matcher m=Pattern.compile(term,Pattern.LITERAL|Pattern.CASE_INSENSITIVE|Pattern.UNICODE_CASE).matcher(whole==null?page.getText():whole);
            while(count<starts.length && m.find()){starts[count]=m.start();ends[count]=m.end();count++;}
            extra=count==starts.length && m.find();
        }
        displayMatches(term);
    }
    private void displayMatches(String term){
        previous.setEnabled(count>1);next.setEnabled(count>1);
        if(count>0)step(0);
        else counter.setText(term.length()>200?"Too long":term.isEmpty()?(whole==null?"Find on page":"All pages"):"No matches");
        input.getAccessibleContext().setAccessibleDescription(counter.getText());
    }
    void step(int d){
        if(count==0)return;
        if(active==null && d<0 && whole!=null)d=0;
        index=Math.floorMod(index+d,count);removeHighlight();
        int base=locate==null?0:locate.applyAsInt(starts[index],ends[index]);
        try{
            active=page.getHighlighter().addHighlight(starts[index]-base,ends[index]-base,
                    new DefaultHighlighter.DefaultHighlightPainter(new Color(0xf5c28d)));
            page.setCaretPosition(starts[index]-base);
            Rectangle target=page.modelToView(starts[index]-base);if(target!=null)page.scrollRectToVisible(target);
            counter.setText((index+1)+" / "+count+(extra?"+":""));
            input.getAccessibleContext().setAccessibleDescription(counter.getText());
        }catch(BadLocationException stale){clear();}
    }
}
