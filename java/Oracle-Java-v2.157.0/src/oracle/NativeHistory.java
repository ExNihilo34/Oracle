package oracle;

import java.awt.*;
import java.util.function.Consumer;
import javax.swing.*;
import com.google.gson.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.value;
import static oracle.Util.*;

/** Bounded desktop history. Keep live drafts and the server's active conversation separate from reading position. */
final class NativeHistory extends JPanel {
    final JLabel range=note("");
    final JButton older=button("Older",false,()->read(1));
    final JButton newer=button("Newer",false,()->read(-1));
    final JButton latest=button("Latest",false,()->read(0));
    private final JPanel nav=panel(new FlowLayout(FlowLayout.CENTER,8,2));
    private final NativeClient client;
    private final NativeTranscript transcript;
    private final Consumer<String> failure;
    private int page,offset,total,epoch;
    private String id="",revision="";
    private boolean loading,generating;
    final Find finder=new Find();

    NativeHistory(NativeClient client,NativeTranscript transcript,Consumer<String> failure){
        super(new BorderLayout(0,3));this.client=client;this.transcript=transcript;this.failure=failure;
        setOpaque(false);
        for(JButton button:new JButton[]{older,newer,latest}){
            button.putClientProperty("quiet",true);button.setFont(font(13,false));button.setBorder(inset(5,7));
            button.getAccessibleContext().setAccessibleName(button.getText()+" messages");
        }
        older.setToolTipText("Older messages  (Alt+Page Up)");
        newer.setToolTipText("Newer messages  (Alt+Page Down)");
        latest.setToolTipText("Latest messages  (Alt+End)");
        older.setIcon(glyph("previous",14,SOFT));newer.setIcon(glyph("next",14,SOFT));
        newer.setHorizontalTextPosition(SwingConstants.LEFT);
        nav.add(older);nav.add(range);nav.add(newer);nav.add(latest);
        JPanel bar=panel(new BorderLayout());bar.add(finder,BorderLayout.NORTH);bar.add(nav);
        nav.setVisible(false);add(bar,BorderLayout.NORTH);add(transcript);
    }
    void shortcuts(JComponent root,Consumer<String> note){
        key(root,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift H"),"Reply outline",()->{
            if(loading || generating || !isVisibleInConversation()){note.accept("Open a finished reply to browse headings.");return;}
            NativeFind.showOutline(root,transcript,note);
        });
        key(root,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift J"),"Questions",()->{
            if(loading || generating || !isVisibleInConversation()){note.accept("Open an idle chat to find your questions.");return;}
            JsonArray rows=transcript.questions();
            if(rows.isEmpty()){note.accept("No questions on this page.");return;}
            int stamp=epoch;
            JsonObject hit=NativeFind.pick(root,rows,"Your questions","Search the opening text of your questions on this page.",false,"Jump to question");
            if(hit==null)return;
            if(stamp!=epoch || generating || loading){note.accept("The conversation changed. Try again.");return;}
            finder.clear();note.accept(transcript.mark(value(hit,"id"))?value(hit,"snippet")+" of "+rows.size():"Choose the question again.");
        });
        for(int step:new int[]{-1,1}){
            String arrow=step>0?"DOWN":"UP",name=step>0?"Next heading":"Previous heading";
            key(root,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt "+arrow),step>0?"Next question":"Previous question",()->{
                if(loading || generating || !isVisibleInConversation()){note.accept("Open an idle chat to browse your questions.");return;}
                if(finder.isVisible())finder.clear();
                note.accept(transcript.stepQuestion(step));
            });
            key(root,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt shift "+arrow),name,()->{
                if(loading || generating || !isVisibleInConversation()){note.accept("Open a finished reply to browse headings.");return;}
                note.accept(transcript.moveSection(step));
            });
        }
        key(root,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt PAGE_UP"),"Older messages",()->navigate(1,note));
        key(root,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt PAGE_DOWN"),"Newer messages",()->navigate(-1,note));
        key(root,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt END"),"Latest messages",()->navigate(0,note));
    }
    void findNext(int direction,Runnable open){
        if(!finder.isVisible() || !isVisibleInConversation() || finder.input.getText().trim().isEmpty()){
            open.run();return;
        }
        finder.step(direction);
    }
    private void navigate(int direction,Consumer<String> note){
        if(loading)return;
        if(!nav.isVisible() || !isVisibleInConversation()){note.accept("Open a longer conversation after its reply finishes.");return;}
        if(direction>0 && offset<=0){note.accept("This is the beginning of the conversation.");return;}
        if(direction<=0 && page==0){note.accept("These are the latest messages.");return;}
        read(direction);
    }
    private boolean isVisibleInConversation(){
        for(Component p=this;p!=null && !(p instanceof Window);p=p.getParent())if(!p.isVisible())return false;
        return true;
    }
    final class Find extends JPanel {
        final JTextField input=new JTextField();
        final JLabel count=note("");
        private final JButton back=action("arrow","Newer match",()->step(-1));
        private final JButton next=action("down","Older match",()->step(1));
        private final Timer debounce=new Timer(280,e->search());
        private JsonArray matches=new JsonArray();
        private int version,index;
        private boolean more;
        private Runnable restore=()->{};
        Find(){
            super(new BorderLayout());setOpaque(false);setVisible(false);
            setBorder(inset(3,10));
            debounce.setRepeats(false);
            inputFont(input,font(14,false));input.setBackground(PANEL);input.setForeground(FG);
            input.setBorder(inset(6,9));input.setSelectionColor(SEL);input.setSelectedTextColor(FG);
            input.setToolTipText("Enter or F3 moves to an older match. Hold Shift to go to a newer match.");
            input.getAccessibleContext().setAccessibleName("Find in this chat");
            JPanel strip=surface(new BorderLayout(4,0),PANEL,5);
            JLabel glass=note("");glass.setIcon(glyph("search",16,SOFT));glass.setBorder(inset(0,6));
            strip.add(glass,BorderLayout.WEST);strip.add(input);
            strip.add(row(2,count,back,next,action("close","Close chat search",this::dismiss)),BorderLayout.EAST);
            add(strip);
            input.getDocument().addDocumentListener(new javax.swing.event.DocumentListener(){
                public void insertUpdate(javax.swing.event.DocumentEvent e){changed();}
                public void removeUpdate(javax.swing.event.DocumentEvent e){changed();}
                public void changedUpdate(javax.swing.event.DocumentEvent e){}
            });
            input.addActionListener(e->step(1));
            key(input,WHEN_FOCUSED,KeyStroke.getKeyStroke("shift ENTER"),"Newer match",()->step(-1));
            key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Close chat search",this::dismiss);
        }
        @Override public void doLayout(){
            int w=Math.max(1,Math.min(748,getWidth()-20));
            getComponent(0).setBounds((getWidth()-w)/2,3,w,Math.max(1,getHeight()-6));
        }
        private JButton action(String icon,String name,Runnable run){
            JButton b=button("",false,run);b.putClientProperty("quiet",true);b.setBorder(inset(6,6));
            b.setIcon(glyph(icon,16,INK));b.setToolTipText(name);b.getAccessibleContext().setAccessibleName(name);return b;
        }
        void open(Runnable focus){
            open(focus,KeyboardFocusManager.getCurrentKeyboardFocusManager().getFocusOwner());
        }
        void open(Runnable focus,Component origin){
            if(id.isEmpty() || generating || loading){failure.accept("Open an idle conversation to search.");return;}
            restore=focus;if(!isVisible()){setVisible(true);changed();}
            if(origin instanceof javax.swing.text.JTextComponent && SwingUtilities.isDescendingFrom(origin,transcript)){
                String selected=((javax.swing.text.JTextComponent)origin).getSelectedText();
                if(selected!=null && selected.length()<=200 && !selected.trim().isEmpty() &&
                    selected.indexOf('\n')<0 && selected.indexOf('\r')<0 && !Chats.CREDENTIAL.matcher(selected).find())
                    input.setText(selected.trim());
            }
            input.requestFocusInWindow();input.selectAll();
        }
        void clear(){
            if(!isVisible())return;
            setVisible(false);input.setText("");changed();restore=()->{};
        }
        void dismiss(){Runnable focus=restore;clear();focus.run();}
        private void status(String label){
            count.setText(label);input.getAccessibleContext().setAccessibleDescription(label);
            back.setEnabled(matches.size()>1);next.setEnabled(matches.size()>1);
        }
        private void changed(){
            version++;debounce.stop();matches=new JsonArray();index=0;more=false;
            if(loading){epoch++;loading=false;updateRange();}
            transcript.clearMark();
            String q=input.getText().trim();
            if(!isVisible() || q.isEmpty()){status("Find in chat");return;}
            if(q.length()>200 || Chats.CREDENTIAL.matcher(q).find()){status("Check phrase");return;}
            status("Searching…");debounce.restart();
        }
        private void search(){
            debounce.stop();int token=++version;
            String path="api/chats/"+id+"/find";JsonObject body=obj("q",input.getText().trim(),"expected",revision);
            client.async(()->client.post(path,body),data->{
                if(token!=version)return;
                matches=data.getAsJsonArray("matches");more=bool(data,"more",false);
                if(matches.isEmpty())status("No matches");else step(0);
            },error->{if(token==version){status("Try again");failure.accept(error);}});
        }
        void step(int delta){
            if(debounce.isRunning()){search();return;}
            if(matches.isEmpty() || loading)return;
            index=Math.floorMod(index+delta,matches.size());
            status((index+1)+" / "+matches.size()+(more?"+":""));
            NativeHistory.this.locate(matches.get(index).getAsString(),ignored->{});
        }
    }
    void reset(){
        finder.clear();
        epoch++;loading=false;page=offset=total=0;id="";revision="";
        nav.setVisible(false);transcript.reset();
    }
    void display(JsonObject chat){
        finder.clear();generating=bool(chat,"generating",false);
        epoch++;loading=false;int old=page;page=0;
        id=value(chat,"id");revision=value(chat,"updatedAt");
        total=num(chat,"total",ChatsHistory.items(chat,"messages").size());
        offset=Math.max(0,total-ChatsHistory.PAGE);
        if(old!=0)transcript.reset();
        nav.setVisible(offset>0 && !bool(chat,"generating",false));updateRange();
        transcript.display(chat);
    }
    private void updateRange(){
        int end=total-page*ChatsHistory.PAGE;
        range.setText(loading?"Loading…":(offset+1)+"–"+end+" of "+total);
        range.getAccessibleContext().setAccessibleDescription("Conversation messages "+range.getText());
        older.setEnabled(!loading && offset>0);newer.setEnabled(!loading && page>0);
        latest.setVisible(page>1);latest.setEnabled(!loading);
    }
    void locate(String anchor,Consumer<String> update){
        locate(anchor,finder.isVisible()?finder.input.getText().trim():"",update);
    }
    void locate(String anchor,String phrase,Consumer<String> update){
        if(anchor.isEmpty())return;
        if(loading){update.accept("Wait for this page to open, then search again.");return;}
        if(transcript.mark(anchor,phrase,!finder.isVisible())){update.accept("Jumped to the matching message.");return;}
        if(!nav.isVisible() || id.isEmpty()){update.accept("Search again after this conversation refreshes.");return;}
        update.accept("Opening the matching message…");
        request(0,anchor,phrase,update);
    }
    private void read(int direction){finder.clear();request(direction,"","",failure);}
    private void request(int direction,String anchor,String phrase,Consumer<String> update){
        if(loading || id.isEmpty() || !nav.isVisible())return;
        int next=direction==0?0:page+direction;
        if(next<0 || next*ChatsHistory.PAGE>=total)return;
        int token=++epoch;loading=true;updateRange();
        String path="api/chats/"+id+"/history";
        JsonObject request=obj("page",next,"expected",revision,"anchor",anchor);
        client.async(()->client.post(path,request),result->{
            if(token!=epoch)return;
            loading=false;
            if(!id.equals(value(result,"id")) || !revision.equals(value(result,"updatedAt")) ||
                    (anchor.isEmpty()?num(result,"page",-1)!=next:num(result,"page",-1)<0)){updateRange();failure.accept("The conversation changed. Try again.");return;}
            page=num(result,"page",0);offset=num(result,"offset",0);updateRange();
            transcript.reset();transcript.display(result);
            if(!anchor.isEmpty()){
                update.accept(transcript.mark(anchor,phrase,!finder.isVisible())?"Jumped to the matching message.":"That message is no longer available.");
            }else if(direction<0){
                JsonArray rows=ChatsHistory.items(result,"messages");
                if(!rows.isEmpty())transcript.jumpTo(value(rows.get(0).getAsJsonObject(),"id"));
            }
        },error->{if(token==epoch){loading=false;updateRange();failure.accept(error);}});
    }
}
