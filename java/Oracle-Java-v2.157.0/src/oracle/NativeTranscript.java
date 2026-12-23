package oracle;

import com.google.gson.*;
import java.awt.*;
import java.awt.datatransfer.StringSelection;
import java.util.HashMap;
import java.util.Map;
import java.util.function.Consumer;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import javax.swing.*;
import javax.swing.text.*;
import static oracle.NativeTheme.*;
import static oracle.Util.*;

/** Read-only, local styled text. No HTML parser, embedded objects or external resources. */
final class NativeTranscript extends JPanel {
    private final Consumer<String> retry;
    interface BranchAction { void choose(String id,int current,int total); }
    private BranchAction versions,steps;
    private java.util.function.BiConsumer<String,String> rate;
    void ratings(java.util.function.BiConsumer<String,String> action){rate=action;}
    private java.util.function.BiConsumer<String,JsonObject> explain;
    void feedback(java.util.function.BiConsumer<String,JsonObject> action){explain=action;}
    private Consumer<String> quote;
    void quotations(Consumer<String> action){quote=action;}
    void steps(BranchAction handler){steps=handler;}
    private java.util.function.BiConsumer<String,String> edit;
    void edits(java.util.function.BiConsumer<String,String> action){edit=action;}
    interface ReadArtifact { void open(String chat,String id,int revision); }
    private ReadArtifact reader;
    interface ReadDocument { void open(String project,String file,int start,int length); }
    private ReadDocument documents;
    void documents(ReadDocument action){documents=action;}
    void artifacts(ReadArtifact action){reader=action;}
    void branches(BranchAction handler){versions=handler;}
    private final Column column = new Column();
    private final JScrollPane pane = scroll(column, BG);
    private final JScrollBar bar = pane.getVerticalScrollBar();
    private final JButton latest = tool("Latest", "down", "Jump to the latest message");
    private final Timer glide = new Timer(16, e -> advance());
    private final Timer pulse = new Timer(240, e -> animate());
    private final Map<String,Turn> turns = new HashMap<>();
    private int readingDelta;
    private String readingFace=NativeReading.DEFAULT;
    void typeface(String name){
        if(name.equals(readingFace))return;
        readingFace=name;
        for(Turn turn:turns.values())turn.adjustText();
        column.revalidate();column.repaint();
    }
    int zoom(int increment) {
        int next=increment==0?0:Math.max(-4,Math.min(12,readingDelta+increment));
        if(next!=readingDelta){
            readingDelta=next;
            for(Turn turn:turns.values())turn.adjustText();
            column.revalidate();column.repaint();
        }
        return readingDelta;
    }
    private JLabel activity;
    private String chatId = "";
    private boolean follow = true, moving, initial = true;
    private int extent, maximum, tick;

    NativeTranscript(Consumer<String> retry) {
        super(null);
        this.retry = retry;
        setBackground(BG);
        getAccessibleContext().setAccessibleName("Conversation");
        add(latest);
        add(pane);
        latest.setVisible(false);
        latest.setForeground(MINT);
        latest.setBackground(SEL);
        latest.setOpaque(true);
        latest.addActionListener(e -> { follow = true; latest.setVisible(false); glide.start(); });
        bar.addAdjustmentListener(e -> {
            boolean resized = maximum != bar.getMaximum() || extent != bar.getVisibleAmount();
            maximum = bar.getMaximum();
            extent = bar.getVisibleAmount();
            if (moving) return;
            if (!resized || bar.getValueIsAdjusting()) {
                follow = distance() <= 12;
                if (!follow) glide.stop();
            } else if (follow && distance() > 0 && isShowing()) glide.start();
            latest.setVisible(!follow && distance() > 40);
        });
        addHierarchyListener(e -> {
            if (!isShowing()) { glide.stop(); pulse.stop(); }
            else {
                if (activity != null) pulse.start();
                if (follow) glide.start();
            }
        });
    }

    @Override public void doLayout() {
        pane.setBounds(0, 0, getWidth(), getHeight());
        latest.setBounds((getWidth()-98)/2, getHeight()-42, 98, 32);
    }

    private int distance() { return bar.getMaximum() - bar.getVisibleAmount() - bar.getValue(); }
    private void advance() {
        if (!follow || !isShowing() || distance() <= 0) { glide.stop(); return; }
        int delta = distance();
        moving = true;
        try {
            bar.setValue(bar.getValue() + (initial || delta > 1200 ? delta : (delta + 3) / 4));
            initial = false;
        } finally { moving = false; }
    }
    private void animate() {
        if (activity == null || !isShowing()) { pulse.stop(); return; }
        activity.setText(activity.getName() + "...".substring(0, ++tick % 4));
    }

    static final class Heading {
        private final JTextPane body;
        final int start,end,level;
        final String title;
        Heading(JTextPane body,int start,int end,int level,String title){
            this.body=body;this.start=start;this.end=end;this.level=level;this.title=title;
        }
        @Override public String toString(){return title;}
    }
    private Heading section;
    private Object sectionTag;
    java.util.List<Heading> headings(){
        java.util.List<Heading> result=new java.util.ArrayList<>();
        for(Component message:column.getComponents())if(message instanceof Turn)
            for(Component part:((Turn)message).getComponents())if(part instanceof Body)result.addAll(((Body)part).headings);
        return result;
    }
    private void clearSection(){
        if(section!=null && sectionTag!=null)section.body.getHighlighter().removeHighlight(sectionTag);
        sectionTag=null;section=null;
    }
    String moveSection(int step){
        java.util.List<Heading> all=headings();
        if(all.isEmpty())return "No formatted reply headings on this page.";
        int index=all.indexOf(section);
        if(index<0)index=step>0?0:all.size()-1;
        else index=Math.floorMod(index+step,all.size());
        return showSection(all.get(index));
    }
    String showSection(Heading target){
        java.util.List<Heading> all=headings();int index=all.indexOf(target);
        if(index<0)return "The reply changed. Choose a heading again.";
        clearSection();section=target;follow=false;glide.stop();
        try{
            sectionTag=target.body.getHighlighter().addHighlight(target.start,target.end,
                new DefaultHighlighter.DefaultHighlightPainter(MATCH));
        }catch(BadLocationException stale){clearSection();return "Choose a heading again.";}
        EventQueue.invokeLater(()->{
            if(section!=target || !SwingUtilities.isDescendingFrom(target.body,column))return;
            try{
                column.doLayout();
                Rectangle hit=target.body.modelToView(target.start);
                if(hit!=null)bar.setValue(Math.max(0,SwingUtilities.convertRectangle(target.body,hit,column).y-18));
                latest.setVisible(distance()>40);
            }catch(BadLocationException stale){clearSection();}
        });
        return (index+1)+" of "+all.size()+"    ·    "+target.title;
    }
    JsonArray questions(){
        JsonArray rows=new JsonArray();
        for(Component component:column.getComponents()){
            Turn t=(Turn)component;
            if(!t.user)continue;
            String title=NativeClient.compact(t.text,240);
            if(title.isEmpty())title=t.gallery==null?"Your message":"Picture";
            rows.add(obj("id",t.messageId,"title",title,"snippet","Question "+(rows.size()+1)));
        }
        return rows;
    }
    String stepQuestion(int direction){
        java.util.List<Turn> questions=new java.util.ArrayList<>();
        for(Component component:column.getComponents()){
            Turn t=(Turn)component;
            if(t.user)questions.add(t);
        }
        if(questions.isEmpty())return "No questions on this page.";
        int index=questions.indexOf(marked);
        if(index<0)index=direction<0?questions.size()-1:0;
        else index=Math.floorMod(index+direction,questions.size());
        Turn question=questions.get(index);
        if(!mark(question.messageId))return "The question changed. Please try again.";
        return "Question "+(index+1)+" of "+questions.size()+"   ·   Alt+↑ or Alt+↓ to move";
    }
    private Turn marked;
    private String markedPhrase="";
    private final java.util.List<Runnable> highlights=new java.util.ArrayList<>();
    private JTextComponent firstHit;
    private int firstOffset;
    private void highlight(Container parent,Pattern pattern){
        for(Component c:parent.getComponents()){
            if(!c.isVisible() || highlights.size()>=96)continue;
            if(c instanceof Code && firstHit==null && ((Code)c).reveal(pattern))highlights.add(((Code)c)::restore);
            if(c instanceof JTextComponent){
                JTextComponent field=(JTextComponent)c;
                try{
                    Document doc=field.getDocument();Matcher m=pattern.matcher(doc.getText(0,doc.getLength()));
                    while(highlights.size()<96 && m.find()){
                        if(firstHit==null){firstHit=field;firstOffset=m.start();}
                        Highlighter painter=field.getHighlighter();
                        Object tag=painter.addHighlight(m.start(),m.end(),
                            new DefaultHighlighter.DefaultHighlightPainter(CURRENT_MATCH));
                        highlights.add(()->painter.removeHighlight(tag));
                    }
                }catch(BadLocationException stale){return;}
            }else if(c instanceof Container)highlight((Container)c,pattern);
        }
    }
    void clearMark(){
        for(Runnable remove:highlights)remove.run();
        highlights.clear();firstHit=null;
        Turn old=marked;marked=null;markedPhrase="";if(old!=null)old.repaint();
    }
    boolean mark(String message){return mark(message,"");}
    boolean mark(String message,String phrase){return mark(message,phrase,false);}
    boolean mark(String message,String phrase,boolean related){
        if(!jumpTo(message))return false;
        clearMark();marked=turns.get(message);markedPhrase=phrase;
        if(!phrase.isEmpty() && phrase.length()<=200)
            highlight(marked,Pattern.compile(phrase,Pattern.LITERAL|Pattern.CASE_INSENSITIVE|Pattern.UNICODE_CASE));
        if(related && firstHit==null && !phrase.isEmpty() && phrase.length()<=200){
            ChatsHistory.Search query=new ChatsHistory.Search(phrase);
            java.util.List<String> words=new java.util.ArrayList<>();
            for(String word:query.terms){
                words.add(Pattern.quote(word)+(word.equals(query.partial)?"(?![\\p{M}])":"(?![\\p{L}\\p{N}])"));
            }
            if(!words.isEmpty()){
                Pattern pattern=Pattern.compile("(?<![\\p{L}\\p{N}])(?:"+String.join("|",words)+")",
                        Pattern.UNICODE_CASE|Pattern.CASE_INSENSITIVE);
                highlight(marked,pattern);
            }
        }
        marked.repaint();
        return true;
    }
    boolean jumpTo(String message){
        clearSection();
        Turn target=turns.get(message);
        if(target==null)return false;
        follow=false;glide.stop();
        EventQueue.invokeLater(()->{
            if(turns.get(message)!=target || target.getParent()!=column)return;
            column.doLayout();
            int y=target.getY()-8;
            if(target==marked && firstHit!=null && SwingUtilities.isDescendingFrom(firstHit,target)){
                try{
                    Rectangle hit=firstHit.modelToView(firstOffset);
                    if(hit!=null){
                        int baseline=SwingUtilities.convertRectangle(firstHit,hit,column).y;
                        if(baseline>y+Math.max(40,bar.getVisibleAmount()-30))y=baseline-40;
                    }
                }catch(BadLocationException ignored){}
            }
            bar.setValue(Math.max(0,y));
            latest.setVisible(distance()>40);
        });
        return true;
    }
    void reset() {
        clearSection();clearMark();
        for (Turn turn : turns.values()) turn.discard();
        turns.clear();
        column.removeAll();
        column.earlier = false;
        column.revalidate();
        column.repaint();
        chatId = "";
        pulse.stop();
        glide.stop();
        activity = null;
        follow = initial = true;
        latest.setVisible(false);
    }

    // Keep at most 32 MiB of encoded picture data for lazy loading and inspection. Prioritize
    // recent attachments. Keep one reference per original until the turn is discarded.
    private static int firstPreview(JsonArray messages,int start) {
        long budget = 32L << 20;
        for (int i = messages.size()-1; i>=start; i--) {
            JsonObject message = messages.get(i).getAsJsonObject();
            if (!message.has("images") || !message.get("images").isJsonArray()) continue;
            for (JsonElement image : message.getAsJsonArray("images")) {
                if (!image.isJsonPrimitive() || !image.getAsJsonPrimitive().isString()) continue;
                int length = image.getAsString().length();
                if (length <= (8 << 20)) budget -= length;
                if (budget < 0) return i+1;
            }
        }
        return start;
    }

    /** Keep the existing documents (and selections) on all unchanged messages during polling. */
    void display(JsonObject chat) {
        String id = str(chat,"id","");
        if (!id.equals(chatId)) { reset(); chatId = id; }
        JsonArray messages = chat.has("messages") ? chat.getAsJsonArray("messages") : new JsonArray();
        int start = Math.max(0, messages.size() - 150);
        int firstPreview = firstPreview(messages,start);
        boolean historical=num(chat,"page",0)>0;
        boolean earlier=start>0 && !chat.has("page");
        boolean changed=column.earlier!=earlier;
        column.earlier=earlier;
        Map<String,Turn> old = new HashMap<>(turns);
        turns.clear();
        activity = null;
        for (int i = start; i < messages.size(); i++) {
            JsonObject m = messages.get(i).getAsJsonObject();
            String key = str(m,"id",String.valueOf(i));
            boolean canRetry = !historical && retry != null && i == messages.size()-1 && !m.has("reminder")
                    && !bool(chat,"generating",false) && m.has("id");
            Turn turn = old.remove(key);
            String text = str(m,"content","");
            boolean user = "user".equals(str(m,"role",""));
            String state = !bool(m,"pending",false) ? "" : !text.isEmpty() ? "Writing"
                    : str(m,"reasoning","").isEmpty() ? "Preparing" : "Thinking";
            String error = str(m,"error",bool(m,"truncated",false) ? "Reply reached the model’s length limit." : "");
            JsonArray photos = m.has("images") && m.get("images").isJsonArray() ? m.getAsJsonArray("images") : null;
            int pictures = photos == null ? 0 : photos.size();
            boolean preview = pictures > 0 && pictures <= 8 && user && i >= firstPreview;
            String model = str(m,"modelName","");
            String web=str(m,"webStatus","");
            if(!web.isEmpty())model+="   ·   "+web;
            JsonObject stats = m.has("stats") && m.get("stats").isJsonObject() ? m.getAsJsonObject("stats") : null;
            int seconds = num(stats,"thinkingMs",0) / 1000;
            String meta = model + (seconds > 0 ? (model.isEmpty() ? "" : "   ·   ") + "Thought for " + seconds + "s" : "");
            int total=historical || versions==null || bool(chat,"generating",false)?0:num(m,"versionCount",0);
            int active=num(m,"version",0);
            boolean editable=!historical && user && edit!=null && total<10 && !bool(chat,"generating",false) && key.matches("[a-f0-9]{8,32}");
            String signature = editable+":"+active+"/"+total+":"+user + ":" + (canRetry && !user) + ":" + pictures + ":" + preview + ":" + state + ":" + meta + "\n" + error;
            boolean feedback=rate!=null && !historical && !user && !text.isEmpty() && !m.has("reminder") &&
                    "assistant".equals(str(m,"role","")) && !bool(chat,"generating",false) && !bool(m,"pending",false)
                    && key.matches("[a-f0-9]{8,32}");
            String vote=m.has("reaction") && m.get("reaction").isJsonObject()?str(m.getAsJsonObject("reaction"),"value",""):"";
            JsonObject reaction=vote.isEmpty()?null:m.getAsJsonObject("reaction");
            if(feedback)signature+="\nrating:"+reaction;
            JsonArray refs=!user && reader!=null?ChatsHistory.items(m,"artifacts"):null;
            if(refs!=null && !refs.isEmpty())signature+="\n"+refs;
            String project=str(chat,"projectId","");
            JsonArray sources=user?null:ChatsHistory.items(m,"sources");
            if(sources!=null && !sources.isEmpty())signature+="\n"+project+":"+sources;
            if (turn == null || !turn.text.equals(text) || !turn.signature.equals(signature) || preview && !turn.matches(photos)) {
                if (turn != null) { turn.discard(); column.remove(turn); }
                turn = new Turn(text,signature,user);
                if (preview) turn.attach(photos);
                turn.populate(key,state,meta,error,pictures,canRetry,active,total,editable);
                if(feedback)turn.ratings(key,vote,reaction);
                if(readingDelta!=0 || !NativeReading.DEFAULT.equals(readingFace))turn.adjustText();
                if(refs!=null)turn.artifacts(id,refs);
                if(sources!=null){
                    int sourceCount=0;
                    java.util.List<JButton> validLinks=new java.util.ArrayList<>();
                    for(JsonElement item:sources){
                        if(++sourceCount>50)break;
                        if(!item.isJsonObject())continue;
                        JsonObject source=item.getAsJsonObject();String url=str(source,"url","");
                        if(documents!=null && "file".equals(str(source,"kind","")) && project.matches("[a-f0-9]{8,32}")){
                            String file=str(source,"fileId","");
                            if(!file.matches("[a-f0-9]{8,32}"))continue;
                            int n=num(source,"n",1),offset=num(source,"offset",-1);
                            String title=NativeClient.compact(str(source,"title","Project file"),60);
                            JButton link=tool("["+n+"] "+title,"folder","Open project source "+n+" · "+title);
                            link.setHorizontalAlignment(SwingConstants.LEFT);
                            int length=num(source,"length",0);
                            link.addActionListener(evt->documents.open(project,file,offset,length));
                            validLinks.add(link);continue;
                        }
                        if(!"web".equals(str(source,"kind",""))||!WebSearch.publicLink(url))continue;
                        String title=str(source,"title","");
                        JButton link=tool("["+num(source,"n",1)+"] "+(title.length()>55?title.substring(0,53)+"…":title),"external",url);
                        link.putClientProperty("html.disable",true);
                        link.setHorizontalAlignment(SwingConstants.LEFT);
                        link.setToolTipText("Read saved source from "+java.net.URI.create(url).getHost());
                        link.addActionListener(evt->NativeCitation.show(link,source));
                        validLinks.add(link);
                    }
                    turn.sources(validLinks);
                }
                column.add(turn,i-start);
                changed = true;
            } else if (column.getComponent(i-start) != turn) {
                column.setComponentZOrder(turn,i-start);
                changed = true;
            }
            turns.put(key,turn);
            if (turn.status != null) activity = turn.status;
        }
        for (Turn gone : old.values()) { gone.discard(); column.remove(gone); changed = true; }
        if(marked!=null && marked.getParent()!=column)clearMark();
        if(section!=null && !SwingUtilities.isDescendingFrom(section.body,column))clearSection();
        if (activity != null && isShowing()) pulse.start(); else pulse.stop();
        if (!changed) return;
        column.revalidate();
        column.repaint();
    }

    /** Only recompute the wrapping of new or resized turns. */
    private static final class Column extends JPanel implements Scrollable {
        boolean earlier;
        Column() { super(null); setOpaque(false); }
        @Override public void paint(Graphics g) {
            Graphics2D brush=smooth(g);
            try { super.paint(brush); } finally { brush.dispose(); }
        }
        private int arrange(int width) {
            int w = Math.min(742, Math.max(60, width - (width < 600 ? 24 : 48)));
            int x = (width - w)/2, y = earlier ? 54 : 18;
            for (int i=0; i<getComponentCount(); i++) {
                Turn t = (Turn)getComponent(i);
                y += t.arrange(x, y, w) + 26;
            }
            return y;
        }
        @Override protected void paintComponent(Graphics g) {
            super.paintComponent(g);
            if (earlier) {
                g.setFont(font(13,false)); g.setColor(SOFT);
                String s = "Showing the latest 150 messages";
                g.drawString(s,(getWidth()-g.getFontMetrics().stringWidth(s))/2,25);
            }
        }
        @Override public Dimension getPreferredSize() {
            int w = getParent() == null || getParent().getWidth() <= 0 ? 800 : getParent().getWidth();
            return new Dimension(w,arrange(w));
        }
        @Override public void doLayout() { arrange(getWidth()); }
        public Dimension getPreferredScrollableViewportSize() { return new Dimension(800,420); }
        public int getScrollableUnitIncrement(Rectangle r,int axis,int dir) { return 24; }
        public int getScrollableBlockIncrement(Rectangle r,int axis,int dir) { return Math.max(24,r.height-36); }
        public boolean getScrollableTracksViewportWidth() { return true; }
        public boolean getScrollableTracksViewportHeight() { return false; }
    }

    String quoteTarget(){
        String latestText=null,selected=null;
        Component focus=KeyboardFocusManager.getCurrentKeyboardFocusManager().getFocusOwner();
        for(int i=column.getComponentCount()-1;i>=0;i--){
            Turn turn=(Turn)column.getComponent(i);
            if(turn.user || turn.status!=null || turn.text.isEmpty())continue;
            if(latestText==null)latestText=turn.text;
            String value=turn.selection();
            if(focus!=null && SwingUtilities.isDescendingFrom(focus,turn))return value==null?turn.text:value;
            if(value!=null && selected==null)selected=value;
        }
        return selected==null?latestText:selected;
    }
    private final class Turn extends JPanel {
        final String text, signature;
        String messageId;
        final boolean user;
        int natural, measured;
        JLabel status;
        JPanel controls;
        JPanel gallery;
        Turn(String text, String signature, boolean user) {
            super(null);
            this.text=text; this.signature=signature; this.user=user;
            setOpaque(false);
        }
        private String[] images;
        private String image(JsonElement item){
            if(!item.isJsonPrimitive() || !item.getAsJsonPrimitive().isString())return "";
            String data=item.getAsString();
            return data.length()>(8<<20) || NativeChatPhoto.format(data)==null ? "" : data;
        }
        boolean matches(JsonArray current){
            if(images==null || images.length!=current.size())return false;
            for(int i=0;i<images.length;i++)if(!images[i].equals(image(current.get(i))))return false;
            return true;
        }
        void attach(JsonArray pictures) {
            int count = pictures.size(), cols = count == 1 ? 1 : count == 2 || count == 4 ? 2 : 3;
            gallery = panel(new GridLayout(0,cols,6,6));
            images=new String[count];
            for(int n=0;n<count;n++) {
                String url=images[n]=image(pictures.get(n));
                gallery.add(new NativeChatPhoto(url,count==1));
            }
            add(gallery);
        }
        void artifacts(String owner,JsonArray refs){
            if(!owner.matches("[a-f0-9]{8,32}"))return;
            int count=0;
            for(JsonElement raw:refs){
                if(++count>12)break;
                if(!raw.isJsonObject())continue;
                JsonObject ref=raw.getAsJsonObject();
                String id=str(ref,"id","");
                int revision=num(ref,"version",0);
                if(!id.matches("[a-f0-9]{8,32}") || revision<1)continue;
                String title=NativeClient.compact(str(ref,"title","Saved artifact"),120);
                String description="Open "+title+" · Version "+revision;
                JButton card=button("",false,()->reader.open(owner,id,revision));
                card.setBorder(inset(10,14));card.setLayout(new BorderLayout(12,0));
                JLabel icon=note("");icon.setIcon(glyph("code",21,MINT));
                JLabel action=note("Version "+revision);action.setIcon(glyph("right",16,SOFT));
                action.setHorizontalTextPosition(SwingConstants.LEFT);
                card.add(icon,BorderLayout.WEST);card.add(label(title,15,FG,true));card.add(action,BorderLayout.EAST);
                card.setToolTipText(description);card.getAccessibleContext().setAccessibleName(description);
                card.setPreferredSize(new Dimension(250,48));
                if(controls==null)add(card);else add(card,getComponentZOrder(controls));
            }
        }
        void ratings(String id,String vote,JsonObject reaction){
            if(controls==null)return;
            for(String value:new String[]{"up","down"}){
                boolean selected=value.equals(vote),up="up".equals(value);
                String title=up?(selected?"Remove helpful rating":"Helpful"):(selected?"Remove unhelpful rating":"Not helpful");
                String symbol=up?"thumbUp":"thumbDown";
                JButton rating=tool("",symbol,title);
                rating.setSelected(selected);rating.setToolTipText(title+"  ·  Saved with this chat");
                if(selected)rating.setIcon(glyph(symbol,16,MINT));
                rating.addActionListener(e->rate.accept(id,selected?"":value));
                controls.add(rating,up?1:2);
            }
            if(reaction!=null && explain!=null){
                String hint=reaction.has("note")?"Edit feedback":"Explain your rating";
                JButton details=tool("","edit",hint);
                details.setToolTipText(hint+"  ·  Saved with this chat");
                details.addActionListener(e->explain.accept(id,reaction.deepCopy()));
                controls.add(details,3);
            }
        }
        void sources(java.util.List<JButton> links){
            if(links.size()<3){for(JButton link:links)add(link);return;}
            int count=links.size();
            JPanel box=panel(new BorderLayout(0,5)),items=panel(new GridLayout(0,1,0,2));
            items.getAccessibleContext().setAccessibleName("Reply sources");items.setVisible(false);
            for(JButton link:links){link.setHorizontalAlignment(SwingConstants.LEFT);items.add(link);}
            JButton toggle=tool(count+" sources","books","Show "+count+" sources");
            toggle.setHorizontalAlignment(SwingConstants.LEFT);
            toggle.addActionListener(e->{
                boolean expanded=!items.isVisible();
                items.setVisible(expanded);toggle.setSelected(expanded);
                String description=(expanded?"Hide ":"Show ")+count+" sources";
                toggle.setText(expanded?description:count+" sources");
                toggle.setToolTipText(description);toggle.getAccessibleContext().setAccessibleName(description);
                measured=0;column.revalidate();column.repaint();
            });
            box.add(toggle,BorderLayout.NORTH);box.add(items);add(box);
        }
        String selection(){
            for(Component c:getComponents()){
                Body body=c instanceof Body?(Body)c:c instanceof Code?((Code)c).body:null;
                String selected=c instanceof NativeTable?((NativeTable)c).selection():body==null?null:body.getSelectedText();
                if(selected!=null && !selected.trim().isEmpty())return selected;
            }
            return null;
        }
        void discard() {
            images=null;
            if (gallery != null) for (Component tile : gallery.getComponents()) ((NativeChatPhoto)tile).discard();
        }
        void populate(String id,String state,String meta,String error,int pictures,boolean canRetry,int active,int total,boolean editable) {
            messageId=id;
            String shown=text.length()>48000 ? ChatsHistory.clip(text,48000)+"…" : text;
            if (!user) {
                JLabel name = label("Oracle",14,MINT,true);
                name.setIcon(glyph("spark",19,MINT));
                name.setIconTextGap(7);
                JPanel header = panel(new BorderLayout());
                header.add(note(meta),BorderLayout.CENTER);
                add(header);
                header.add(name,BorderLayout.WEST);
                name.setBorder(BorderFactory.createEmptyBorder(0,0,0,12));
            }
            if (pictures > 0 && gallery == null) {
                JLabel info = note(pictures == 1 ? "1 attached image" : pictures + " attached images");
                info.setIcon(glyph("photo",16,SOFT));
                add(info);
            }
            if(text.length()>8000 && state.isEmpty()){
                JButton read=tool("Read full message","books","Read full message");
                read.setHorizontalAlignment(SwingConstants.LEFT);
                read.addActionListener(e->NativeMessageReader.open(read,text,readingDelta,readingFace,marked==this?markedPhrase:""));
                add(read);
            }
            if (!shown.isEmpty()) {
                if (user) add(new Body(shown, false, false, FG, "Your message"));
                else addReply(this,shown);
            }
            if (!shown.equals(text)) add(note("Long message shortened for display."));
            if (!error.isEmpty()) add(new Body(error,false,false,WARN,"Reply status"));
            if (!state.isEmpty()) {
                status = label(state + "…",14,MINT,false);
                status.setName(state);
                add(status);
            } else if (editable || (!user && (!text.isEmpty() || canRetry)) || total>1) {
                controls = row(2);
                if (!text.isEmpty()) {
                    controls.add(copy(text,"Copy",user?"Copy message":"Copy reply"));
                }
                if(!user && quote!=null && !text.isEmpty()){
                    JButton insert=tool("Quote","quote","Quote selection or reply");
                    insert.setToolTipText("Quote selection or reply  (Ctrl+Shift+Q)");
                    insert.addActionListener(e->{
                        String selected=selection();quote.accept(selected==null?text:selected);
                    });
                    controls.add(insert);
                }
                if(editable){
                    JButton change=tool("Edit","edit","Edit message");
                    change.addActionListener(e->edit.accept(id,text));controls.add(change);
                }
                if(total>1 && active>=0 && active<total){
                    if(steps!=null){
                        JButton previous=tool("","previous","Previous version");
                        previous.setEnabled(active>0);
                        previous.addActionListener(e->steps.choose(id,active-1,total));controls.add(previous);
                    }
                    JButton branch=tool((steps==null?"Version ":"")+(active+1)+"/"+total,"history","Choose another saved version");
                    if(steps!=null)branch.setIcon(null);
                    branch.addActionListener(e->versions.choose(id,active,total));
                    controls.add(branch);
                    if(steps!=null){
                        JButton next=tool("","next","Next version");
                        next.setEnabled(active+1<total);
                        next.addActionListener(e->steps.choose(id,active+1,total));controls.add(next);
                    }
                }
                if (canRetry && !user) {
                    JButton again = tool("Retry","retry","Retry the latest reply");
                    again.addActionListener(e -> retry.accept(id));
                    controls.add(again);
                }
                add(controls);
            }
            if (user) for (Component c : getComponents()) natural = Math.max(natural,c.getPreferredSize().width);
        }
        void adjustText(){
            measured=0;natural=0;
            for(Component child:getComponents()){
                if(child instanceof Body)((Body)child).zoom(readingDelta,readingFace);
                if(child instanceof NativeTable)((NativeTable)child).zoom(readingDelta);
                if(child instanceof Code)((Code)child).body.zoom(readingDelta);
                if(user)natural=Math.max(natural,child.getPreferredSize().width);
            }
        }
        int arrange(int x,int y,int w) {
            int pad = user ? 17 : 0;
            if (user) {
                int width = Math.min(w * 4/5,Math.max(54,natural + pad*2 + 3));
                x += w - width;
                w = width;
            }
            if (getWidth() != w || measured == 0) {
                int offset = user ? 11 : 0;
                for (Component c : getComponents()) {
                    int inner = Math.max(1,w-pad*2);
                    if (c == controls) {
                        for (Component child : controls.getComponents()) {
                            JButton button = (JButton)child;
                            boolean compact = inner < 410;
                            button.setBorder(inset(6,compact ? 3 : 7));
                        }
                    }
                    if (c instanceof Body) c.setSize(inner,Short.MAX_VALUE);
                    int h = c instanceof Code ? ((Code)c).measure(inner) :
                            c instanceof NativeTable?((NativeTable)c).measure(inner):c.getPreferredSize().height;
                    if(c==controls){
                        controls.setSize(inner,h);controls.doLayout();
                        for(Component item:controls.getComponents())h=Math.max(h,item.getY()+item.getHeight());
                    }
                    int width = c == gallery ? Math.min(inner,c.getPreferredSize().width) : inner;
                    c.setBounds(pad + inner - width,offset,width,h);
                    offset += h + 8;
                }
                measured = Math.max(20,offset - 8 + (user ? 13 : 0));
            }
            setBounds(x,y,w,measured);
            return measured;
        }
        @Override protected void paintComponent(Graphics g) {
            if(this==marked){
                Graphics2D marker=smooth(g);marker.setColor(user?MINT:SEL);
                marker.fillRoundRect(0,0,getWidth(),getHeight(),20,20);marker.dispose();
            }
            if (!user) return;
            Graphics2D brush = smooth(g);
            brush.setColor(SEL);
            int edge=this==marked?2:0;
            brush.fillRoundRect(edge,edge,getWidth()-2*edge,getHeight()-2*edge,28,28);
            brush.dispose();
        }
    }
    private static JButton tool(String title, String icon, String description) {
        JButton b = new JButton(title,glyph(icon,15,SOFT)) {
            @Override protected void paintComponent(Graphics g) {
                if (getModel().isRollover() || hasFocus() || isOpaque()) {
                    Graphics2D brush = smooth(g);
                    brush.setColor(isOpaque() ? getBackground() : PANEL);
                    brush.fillRoundRect(0,0,getWidth(),getHeight(),14,14);
                    brush.dispose();
                }
                super.paintComponent(g);
            }
        };
        b.setRolloverEnabled(true);
        b.setFocusPainted(false);
        b.setContentAreaFilled(false);
        b.setOpaque(false);
        b.setFont(font(13,false));
        b.setForeground(SOFT);
        b.setBorder(inset(6,7));
        b.setIconTextGap(6);
        b.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
        b.setToolTipText(description);
        b.getAccessibleContext().setAccessibleName(description);
        return b;
    }
    static boolean clipboard(String text){
        try {
            Toolkit.getDefaultToolkit().getSystemClipboard().setContents(new StringSelection(text),null);
            return true;
        }catch(IllegalStateException | HeadlessException | SecurityException unavailable){return false;}
    }
    private static JButton copy(String text,String title,String hint) {
        JButton b = tool(title,"copy",hint);
        if("Copy reply".equals(hint))b.setToolTipText("Copy the reply  ·  Ctrl+Shift+C copies selected text first");
        Icon original = b.getIcon();
        // Hold a stable slot while the copy result is displayed.
        Dimension slot=b.getPreferredSize();
        slot.width+=Math.max(0,b.getFontMetrics(b.getFont()).stringWidth("Try again")-b.getFontMetrics(b.getFont()).stringWidth(title));
        b.setPreferredSize(slot);
        Timer clear = new Timer(1500,e -> {
            b.setText(title); b.setIcon(original); b.setForeground(SOFT);
        });
        clear.setRepeats(false);
        b.addActionListener(e -> {
            if(clipboard(text)){
                b.setText("Copied"); b.setIcon(glyph("check",15,MINT)); b.setForeground(MINT);
            } else {
                b.setText("Try again"); b.setForeground(WARN);
            }
            clear.restart();
        });
        return b;
    }

    private static void addProse(Turn turn,String source){
        if(!source.contains("|") || source.length()>20000 || turn.getComponentCount()>24){
            turn.add(new Body(source,true,false,FG,"Oracle reply"));return;
        }
        String[] lines=source.split("\n",-1);
        int first=0,tables=0;
        for(int i=0;i+2<lines.length && tables<3 && turn.getComponentCount()<26;i++){
            NativeTable table=NativeTable.parse(lines,i);
            if(table==null)continue;
            String before=String.join("\n",java.util.Arrays.asList(lines).subList(first,i)).trim();
            if(!before.isEmpty())turn.add(new Body(before,true,false,FG,"Oracle reply"));
            turn.add(table);
            JButton copyTable=copy(table.tabbed(),"Copy table","Copy table as tab-separated text");
            turn.add(line(note(table.summary()),copyTable,10));
            tables++;first=table.after;i=first-1;
        }
        String rest=String.join("\n",java.util.Arrays.asList(lines).subList(first,lines.length)).trim();
        if(!rest.isEmpty())turn.add(new Body(rest,true,false,FG,"Oracle reply"));
    }

    /** Use the same delimiter rules as the artifact store, including nested Markdown examples. */
    private static void addReply(Turn turn,String source) {
        String text=source.replace("\r\n","\n").replace('\r','\n');
        if(!text.contains("~~~") && !text.contains("```")){
            addProse(turn,text.trim());return;
        }
        String[] lines=text.split("\n",-1);
        int first=0;
        for(int i=0;i<lines.length && turn.getComponentCount()<36;i++){
            Artifacts.Fence fence=Artifacts.Fence.open(lines[i]);if(fence==null)continue;
            String before=String.join("\n",java.util.Arrays.asList(lines).subList(first,i)).trim();
            if(!before.isEmpty())addProse(turn,before);
            int end=fence.end(lines,i);
            String code=String.join("\n",java.util.Arrays.asList(lines).subList(i+1,end));
            turn.add(new Code(fence.language,code,()->{
                turn.measured=0;
                if(turn.getParent()!=null){turn.getParent().revalidate();turn.getParent().repaint();}
            }));
            first=Math.min(lines.length,end+1);i=end;
        }
        String rest=String.join("\n",java.util.Arrays.asList(lines).subList(first,lines.length)).trim();
        if(!rest.isEmpty())addProse(turn,rest);
    }
    private static final class Code extends JPanel {
        private Body body;
        private final String original;
        private JButton more;
        private boolean temporary;
        boolean reveal(Pattern pattern){
            if(more==null || more.isSelected() || pattern.matcher(body.getText()).find() || !pattern.matcher(original).find())return false;
            more.doClick(0);temporary=true;return true;
        }
        void restore(){
            if(temporary && more.isSelected())more.doClick(0);
            temporary=false;
        }
        Code(String language,String text,Runnable remeasure) {
            super(new BorderLayout(0,6));original=text;
            setOpaque(false);
            setBorder(inset(10,16));
            JLabel name = label(language.isEmpty() ? "Code" : language,13,SOFT,true);
            add(line(name,copy(text,"Copy","Copy code"),10),BorderLayout.NORTH);
            int end=Math.min(text.length(),1200),lines=1;
            for(int i=0;i<end;i++)if(text.charAt(i)=='\n' && ++lines>12){end=i;break;}
            if(end>0 && Character.isHighSurrogate(text.charAt(end-1)))end--;
            final String small=end==text.length()?text:text.substring(0,end)+"\n…";
            body = new Body(small,false,true,FG,"Code");
            NativeCode.apply(body.document,language,small);
            add(body,BorderLayout.CENTER);
            if(end<text.length()){
                more=tool("Show more","down","Expand code block");
                more.addActionListener(e->{
                    temporary=false;
                    boolean expand=!more.isSelected();
                    more.setSelected(expand);more.setText(expand?"Show less":"Show more");
                    more.setIcon(glyph(expand?"arrow":"down",15,SOFT));
                    more.setToolTipText(expand?"Collapse code block":"Expand code block");
                    more.getAccessibleContext().setAccessibleName(more.getToolTipText());
                    int shift=body.document.delta;
                    remove(body);body=new Body(expand?text:small,false,true,FG,"Code");
                    NativeCode.apply(body.document,language,expand?text:small);
                    body.zoom(shift);
                    add(body,BorderLayout.CENTER);remeasure.run();
                });
                add(more,BorderLayout.SOUTH);
            }
        }
        int measure(int w) {
            body.setSize(Math.max(1,w-32),Short.MAX_VALUE);
            return getPreferredSize().height;
        }
        @Override protected void paintComponent(Graphics g) {
            Graphics2D brush = smooth(g);
            brush.setColor(SIDE);
            brush.fillRoundRect(0,0,getWidth(),getHeight(),18,18);
            brush.setColor(EDGE);
            brush.drawRoundRect(0,0,getWidth()-1,getHeight()-1,18,18);
            brush.dispose();
        }
    }

    // A small inert subset of Markdown. Treat unfinished delimiters as literal text.
    private static final Pattern INLINE = Pattern.compile(
            "`([^`]+)`|\\*\\*([^*]+)\\*\\*|(?<![\\p{L}\\p{N}_])__([^_]+)__(?![\\p{L}\\p{N}_])"
            +"|(?<![\\\\*])\\*(?![\\s*])([^*]{1,1000})(?<!\\s)\\*(?!\\*)"
            +"|(?<![\\\\\\p{L}\\p{N}_])_(?![\\s_])([^_]{1,1000})(?<!\\s)_(?![\\p{L}\\p{N}_])"
            +"|~~(?!\\s)([^~]{1,1000})(?<!\\s)~~|\\\\([*_`~])");
    private static final Pattern LIST_ITEM=Pattern.compile("^( {0,16})([-*+]|[0-9]{1,4}[.)])\\s+(?:\\[([xX ])\\]\\s+)?(?=\\S)");
    // Permit long paths, URLs and code to break inside a word without changing copied text.
    private static final class WrapKit extends StyledEditorKit {
        @Override public ViewFactory getViewFactory() {
            ViewFactory standard = super.getViewFactory();
            return element -> {
                if(AbstractDocument.ParagraphElementName.equals(element.getName())){
                    return new ParagraphView(element){
                        @Override public void paint(Graphics g,Shape allocation){
                            if(Boolean.TRUE.equals(getElement().getAttributes().getAttribute("oracle.quoted"))){
                                Rectangle box=allocation.getBounds();Graphics2D mark=smooth(g);
                                mark.setColor(MINT);mark.fillRoundRect(box.x+3,box.y,3,box.height,3,3);mark.dispose();
                            }
                            super.paint(g,allocation);
                        }
                    };
                }
                if (AbstractDocument.ContentElementName.equals(element.getName())) {
                    return new LabelView(element) {
                        @Override public float getMinimumSpan(int axis) {
                            return axis == View.X_AXIS ? 0 : super.getMinimumSpan(axis);
                        }
                    };
                }
                return standard.create(element);
            };
        }
    }
    // A single change notification preserves selections and semantic run attributes at every size.
    private static final class ReadingDocument extends DefaultStyledDocument {
        int delta;
        String face=NativeReading.DEFAULT;
        @Override public Font getFont(AttributeSet attrs){
            // Resolve the actual bundled font, even if it isn't installed on the computer.
            boolean code=Boolean.TRUE.equals(attrs.getAttribute("oracle.code"));
            String key=code?"terminal":Boolean.TRUE.equals(getProperty("prose"))?face:NativeReading.DEFAULT;
            int size=Math.max(6,StyleConstants.getFontSize(attrs)+delta);
            boolean bold=StyleConstants.isBold(attrs);
            Font f=(Font)attrs.getAttribute("oracle.fallback."+key);
            if(f==null)f=code?terminal(size,bold):NativeReading.forFace(key,size,bold);
            // Matrix already uses the separate semibold file for emphasis.
            int style=f.getStyle() | (StyleConstants.isItalic(attrs)?Font.ITALIC:0);
            return f.getStyle()==style && f.getSize()==size?f:f.deriveFont(style,(float)size);
        }
        void zoom(int value,String nextFace){
            if(value==delta && face.equals(nextFace))return;
            writeLock();
            try{
                delta=value;face=nextFace;
                DefaultDocumentEvent change=new DefaultDocumentEvent(0,getLength(),javax.swing.event.DocumentEvent.EventType.CHANGE);
                change.end();fireChangedUpdate(change);
            }finally{writeUnlock();}
        }
    }
    private static final class Body extends JTextPane {
        final java.util.List<Heading> headings=new java.util.ArrayList<>();
        final ReadingDocument document=new ReadingDocument();
        void zoom(int delta){zoom(delta,NativeReading.DEFAULT);}
        void zoom(int delta,String face){document.zoom(delta,face);revalidate();repaint();}
        @Override protected EditorKit createDefaultEditorKit() { return new WrapKit(); }
        Body(String text,boolean rich,boolean code,Color color,String description) {
            setEditable(false);
            setOpaque(false);
            setBorder(null);
            setForeground(color);
            setCaretColor(MINT);
            setSelectionColor(SELECTION);
            setSelectedTextColor(FG);
            setFont(code?terminal(15,false):matrix(rich?18:16,false));
            ((DefaultCaret)getCaret()).setUpdatePolicy(DefaultCaret.NEVER_UPDATE);
            getAccessibleContext().setAccessibleName(description);
            StyledDocument doc = document;
            doc.putProperty("prose",rich);
            SimpleAttributeSet paragraph = new SimpleAttributeSet();
            StyleConstants.setLineSpacing(paragraph,code ? .10f : .18f);
            boolean messageQuote=!rich && !code && "Your message".equals(description) && text.startsWith("> ");
            if ((!rich && !messageQuote) || text.length()>20000 || text.chars().filter(c -> c=='\n').limit(500).count()>=500) {
                insert(doc,text,color,code ? 15 : rich ? 18 : 16,false,code);
                doc.setParagraphAttributes(0,doc.getLength(),paragraph,false);
            } else {
                String[] lines = text.split("\n",-1);
                for (int i=0; i<lines.length; i++) {
                    String s = lines[i];
                    int start = doc.getLength();
                    SimpleAttributeSet p = new SimpleAttributeSet(paragraph);
                    boolean quote=s.startsWith("> ");
                    if(quote){
                        p.addAttribute("oracle.quoted",Boolean.TRUE);StyleConstants.setLeftIndent(p,18);
                        s=s.substring(2);
                    }
                    if(!rich){
                        insert(doc,s+(i+1<lines.length?"\n":""),quote?SOFT:color,16,false,false);
                        doc.setParagraphAttributes(start,doc.getLength()-start,p,true);continue;
                    }
                    int heading = 0;
                    while (!quote && heading<s.length() && s.charAt(heading)=='#' && heading<6) heading++;
                    if (heading>=s.length() || s.charAt(heading)!=' ') heading=0;
                    if (heading>0) {
                        s=s.substring(heading+1);
                        StyleConstants.setSpaceBelow(p,3);
                     }else if(!quote){
                        Matcher list=LIST_ITEM.matcher(s);
                        if(list.find()){
                            int depth=Math.min(4,(list.group(1).length()+1)/2);
                            String marker=list.group(2),check=list.group(3);
                            boolean ordered=Character.isDigit(marker.charAt(0));
                            if(check!=null)marker=check.equals(" ")?"☐":"☑";
                            else if(!ordered)marker=depth==0?"•":depth==1?"◦":"–";
                            int hanging=ordered && check==null?12+marker.length()*10:23;
                            StyleConstants.setLeftIndent(p,hanging+depth*20);
                            StyleConstants.setFirstLineIndent(p,-hanging);
                            StyleConstants.setSpaceBelow(p,3);
                            p.addAttribute("oracle.list.depth",depth);
                            if(check!=null)p.addAttribute("oracle.list.checked",!check.equals(" "));
                            insert(doc,marker+"  ",MINT,16,true,false);
                            s=s.substring(list.end());
                        }
                    }
                    int size = heading>0 ? Math.max(19,26-heading*2) : s.isEmpty() ? 8 : 18;
                    int at = 0;
                    Matcher spans = INLINE.matcher(s);
                    while (spans.find()) {
                        insert(doc,s.substring(at,spans.start()),color,size,heading>0,false);
                        boolean mono = spans.group(1)!=null;
                        int group=1;while(group<=7 && spans.group(group)==null)group++;
                        insert(doc,spans.group(group),mono ? MINT : color,mono ? 15 : size,
                            !mono && (group<=3 || heading>0),mono,group==4 || group==5,group==6);
                        at=spans.end();
                    }
                    insert(doc,s.substring(at)+(i+1<lines.length ? "\n" : ""),color,size,heading>0,false);
                    if(heading>0){
                        int end=doc.getLength()-(i+1<lines.length?1:0);
                        try{
                            String title=NativeClient.compact(doc.getText(start,end-start),130);
                            if(!title.isEmpty())headings.add(new Heading(this,start,end,heading,title));
                        }catch(BadLocationException impossible){throw new AssertionError(impossible);}
                    }
                    doc.setParagraphAttributes(start,doc.getLength()-start,p,true);
                }
            }
            setStyledDocument(doc);
        }
        static void insert(StyledDocument doc,String text,Color color,int size,boolean bold,boolean mono) {
            insert(doc,text,color,size,bold,mono,false,false);
        }
        static void insert(StyledDocument doc,String text,Color color,int size,boolean bold,boolean mono,boolean italic,boolean strike){
            if (text.isEmpty()) return;
            SimpleAttributeSet style = new SimpleAttributeSet();
            StyleConstants.setForeground(style,color);
            StyleConstants.setFontSize(style,size);
            Font base=mono?terminal(size,bold):matrix(size,bold);
            StyleConstants.setFontFamily(style,base.getFamily());
            if(mono)style.addAttribute("oracle.code",Boolean.TRUE);
            StyleConstants.setBold(style,bold);
            if(italic)StyleConstants.setItalic(style,true);
            if(strike)StyleConstants.setStrikeThrough(style,true);
            if (mono && color==MINT) StyleConstants.setBackground(style,PANEL);
            try {
                if(text.chars().allMatch(c->c<127)){
                    doc.insertString(doc.getLength(),text,style);
                    return;
                }
                // Keep graphemes intact, including surrogate pairs and combining accents.
                // Bound the number of Swing elements for adversarial alternating scripts.
                java.text.BreakIterator chars=java.text.BreakIterator.getCharacterInstance(java.util.Locale.ROOT);
                chars.setText(text);
                int start=0,parts=0;
                boolean unicode=false;
                for(int a=chars.first(),b=chars.next();b!=java.text.BreakIterator.DONE;a=b,b=chars.next()){
                    boolean wide=b-a>1 || text.charAt(a)>=127;
                    if(a>0 && wide!=unicode){
                        appendRun(doc,text.substring(start,a),style,mono,base,unicode);
                        start=a;
                        if(++parts>=96){unicode=true;break;}
                    }
                    unicode=wide;
                }
                appendRun(doc,text.substring(start),style,mono,base,unicode);
            }
            catch (BadLocationException impossible) { throw new AssertionError(impossible); }
        }
        private static void appendRun(StyledDocument doc,String text,SimpleAttributeSet style,
                                      boolean code,Font base,boolean unicode) throws BadLocationException {
            if(unicode){
                style=new SimpleAttributeSet(style);
                // Resolve coverage once, so Ctrl+Shift+T never rebuilds or reselects text.
                if(code)fallback(style,"terminal",base,text);
                else if(Boolean.TRUE.equals(doc.getProperty("prose"))){
                    for(String key:NativeReading.KEYS)
                        fallback(style,key,NativeReading.forFace(key,base.getSize(),StyleConstants.isBold(style)),text);
                }else fallback(style,NativeReading.DEFAULT,base,text);
            }
            doc.insertString(doc.getLength(),text,style);
        }
        private static void fallback(SimpleAttributeSet attrs,String key,Font preferred,String text){
            Font resolved=forText(preferred,text);
            if(!resolved.equals(preferred))attrs.addAttribute("oracle.fallback."+key,resolved);
        }
    }
}
