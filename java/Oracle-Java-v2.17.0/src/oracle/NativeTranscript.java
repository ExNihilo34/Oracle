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
    private BranchAction versions;
    void branches(BranchAction handler){versions=handler;}
    private final Column column = new Column();
    private final JScrollPane pane = scroll(column, BG);
    private final JScrollBar bar = pane.getVerticalScrollBar();
    private final JButton latest = tool("Latest", "down", "Jump to the latest message");
    private final Timer glide = new Timer(16, e -> advance());
    private final Timer pulse = new Timer(240, e -> animate());
    private final Map<String,Turn> turns = new HashMap<>();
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

    boolean jumpTo(String message){
        Turn target=turns.get(message);
        if(target==null)return false;
        follow=false;glide.stop();
        EventQueue.invokeLater(()->{
            if(turns.get(message)!=target || target.getParent()!=column)return;
            bar.setValue(Math.max(0,target.getY()-8));
            latest.setVisible(distance()>40);
        });
        return true;
    }
    void reset() {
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

    // Keep at most 32 MiB of encoded picture data pending for lazy loading. Prioritize
    // recent attachments and retain only small rendered tiles after the decoder finishes.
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
        boolean changed = column.earlier != (start > 0);
        column.earlier = start > 0;
        Map<String,Turn> old = new HashMap<>(turns);
        turns.clear();
        activity = null;
        for (int i = start; i < messages.size(); i++) {
            JsonObject m = messages.get(i).getAsJsonObject();
            String key = str(m,"id",String.valueOf(i));
            boolean canRetry = retry != null && i == messages.size()-1 && !m.has("reminder")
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
            int total=versions==null || bool(chat,"generating",false)?0:num(m,"versionCount",0);
            int active=num(m,"version",0);
            String signature = active+"/"+total+":"+user + ":" + (canRetry && !user) + ":" + pictures + ":" + preview + ":" + state + ":" + meta + "\n" + error;
            if (turn == null || !turn.text.equals(text) || !turn.signature.equals(signature)) {
                if (turn != null) { turn.discard(); column.remove(turn); }
                turn = new Turn(text,signature,user);
                if (preview) turn.attach(photos);
                turn.populate(key,state,meta,error,pictures,canRetry,active,total);
                if(!user && m.has("sources")&&m.get("sources").isJsonArray()){
                    for(JsonElement item:m.getAsJsonArray("sources")){
                        JsonObject source=item.getAsJsonObject();String url=str(source,"url","");
                        if(!"web".equals(str(source,"kind",""))||!WebSearch.publicLink(url))continue;
                        String title=str(source,"title","");
                        JButton link=tool("["+num(source,"n",1)+"] "+(title.length()>55?title.substring(0,53)+"…":title),"external",url);
                        link.putClientProperty("html.disable",true);
                        link.addActionListener(evt->{
                            try{ Desktop.getDesktop().browse(java.net.URI.create(url)); }
                            catch(Exception problem){JOptionPane.showMessageDialog(link,"Open the source in the browser companion.");}
                        });
                        turn.add(link);
                    }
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
            int w = Math.min(800, Math.max(60, width - (width < 600 ? 24 : 48)));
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

    private final class Turn extends JPanel {
        final String text, signature;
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
        void attach(JsonArray pictures) {
            int count = pictures.size(), cols = count == 1 ? 1 : count == 2 || count == 4 ? 2 : 3;
            gallery = panel(new GridLayout(0,cols,6,6));
            for (JsonElement picture : pictures) {
                String url = picture.isJsonPrimitive() && picture.getAsJsonPrimitive().isString() ? picture.getAsString() : "";
                gallery.add(new NativeChatPhoto(url,count==1));
            }
            add(gallery);
        }
        void discard() {
            if (gallery != null) for (Component tile : gallery.getComponents()) ((NativeChatPhoto)tile).discard();
        }
        void populate(String id,String state,String meta,String error,int pictures,boolean canRetry,int active,int total) {
            String shown = text.length()>48000 ? text.substring(0,48000) + "…" : text;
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
            } else if ((!user && (!text.isEmpty() || canRetry)) || total>1) {
                controls = row(2);
                if (!text.isEmpty()) {
                    controls.add(copy(text,"Copy",user?"Copy message":"Copy reply"));
                }
                if(total>1 && active>=0 && active<total){
                    JButton branch=tool("Version "+(active+1)+"/"+total,"history","Choose another saved version");
                    branch.addActionListener(e->versions.choose(id,active,total));
                    controls.add(branch);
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
                            boolean compact = inner < 330;
                            button.setBorder(inset(6,compact ? 3 : 7));
                        }
                    }
                    if (c instanceof Body) c.setSize(inner,Short.MAX_VALUE);
                    int h = c instanceof Code ? ((Code)c).measure(inner) : c.getPreferredSize().height;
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
            if (!user) return;
            Graphics2D brush = smooth(g);
            brush.setColor(SEL);
            brush.fillRoundRect(0,0,getWidth(),getHeight(),28,28);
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
    private static JButton copy(String text,String title,String hint) {
        JButton b = tool(title,"copy",hint);
        Icon original = b.getIcon();
        Timer clear = new Timer(1500,e -> {
            b.setText(title); b.setIcon(original); b.setForeground(SOFT);
        });
        clear.setRepeats(false);
        b.addActionListener(e -> {
            try {
                Toolkit.getDefaultToolkit().getSystemClipboard().setContents(new StringSelection(text),null);
                b.setText("Copied"); b.setIcon(glyph("check",15,MINT)); b.setForeground(MINT);
            } catch (IllegalStateException | HeadlessException | SecurityException unavailable) {
                b.setText("Try again"); b.setForeground(WARN);
            }
            clear.restart();
        });
        return b;
    }

    private static final Pattern FENCE = Pattern.compile("(?m)^ {0,3}```([^\\n]*)$");
    private static void addReply(JPanel turn,String source) {
        String text = source.replace("\r\n","\n");
        Matcher fence = FENCE.matcher(text);
        int at = 0;
        while (turn.getComponentCount() < 36 && fence.find()) {
            String before = text.substring(at,fence.start()).trim();
            if (!before.isEmpty()) turn.add(new Body(before,true,false,FG,"Oracle reply"));
            String language = fence.group(1).trim();
            int start = Math.min(text.length(),fence.end()+1);
            boolean closed = fence.find();
            int end = closed ? fence.start() : text.length();
            if (end > start && text.charAt(end-1)=='\n') end--;
            turn.add(new Code(language,text.substring(start,end)));
            at = closed ? fence.end() : text.length();
            if (!closed) return;
        }
        String rest = text.substring(at).trim();
        if (!rest.isEmpty()) turn.add(new Body(rest,true,false,FG,"Oracle reply"));
    }
    private static final class Code extends JPanel {
        private final Body body;
        Code(String language,String text) {
            super(new BorderLayout(0,6));
            setOpaque(false);
            setBorder(inset(10,16));
            JLabel name = label(language.isEmpty() ? "Code" : language,13,SOFT,true);
            add(line(name,copy(text,"Copy","Copy code"),10),BorderLayout.NORTH);
            body = new Body(text,false,true,FG,"Code");
            add(body,BorderLayout.CENTER);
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
    private static final Pattern INLINE = Pattern.compile("`([^`]+)`|\\*\\*([^*]+)\\*\\*|__([^_]+)__");
    // Permit long paths, URLs and code to break inside a word without changing copied text.
    private static final class WrapKit extends StyledEditorKit {
        @Override public ViewFactory getViewFactory() {
            ViewFactory standard = super.getViewFactory();
            return element -> {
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
    private static final class Body extends JTextPane {
        private static final String CODE_FONT = System.getProperty("os.name","").startsWith("Windows")
                ? "Consolas" : Font.MONOSPACED;
        @Override protected EditorKit createDefaultEditorKit() { return new WrapKit(); }
        Body(String text,boolean rich,boolean code,Color color,String description) {
            setEditable(false);
            setOpaque(false);
            setBorder(null);
            setForeground(color);
            setCaretColor(MINT);
            setSelectionColor(EDGE.brighter());
            setSelectedTextColor(FG);
            setFont(font(16,false));
            ((DefaultCaret)getCaret()).setUpdatePolicy(DefaultCaret.NEVER_UPDATE);
            getAccessibleContext().setAccessibleName(description);
            StyledDocument doc = new DefaultStyledDocument();
            SimpleAttributeSet paragraph = new SimpleAttributeSet();
            StyleConstants.setLineSpacing(paragraph,code ? .10f : .18f);
            if (!rich || text.length()>20000 || text.chars().filter(c -> c=='\n').limit(500).count()>=500) {
                insert(doc,text,color,code ? 15 : 16,false,code);
                doc.setParagraphAttributes(0,doc.getLength(),paragraph,false);
            } else {
                String[] lines = text.split("\n",-1);
                for (int i=0; i<lines.length; i++) {
                    String s = lines[i];
                    int start = doc.getLength();
                    SimpleAttributeSet p = new SimpleAttributeSet(paragraph);
                    int heading = 0;
                    while (heading<s.length() && s.charAt(heading)=='#' && heading<6) heading++;
                    if (heading>=s.length() || s.charAt(heading)!=' ') heading=0;
                    if (heading>0) {
                        s=s.substring(heading+1);
                        StyleConstants.setSpaceBelow(p,3);
                    } else if (s.startsWith("- ") || s.startsWith("* ") || s.startsWith("+ ")) {
                        s=s.substring(2);
                        StyleConstants.setLeftIndent(p,21);
                        StyleConstants.setFirstLineIndent(p,-21);
                        insert(doc,"•   ",MINT,16,true,false);
                    }
                    int size = heading>0 ? Math.max(17,24-heading*2) : s.isEmpty() ? 7 : 16;
                    int at = 0;
                    Matcher spans = INLINE.matcher(s);
                    while (spans.find()) {
                        insert(doc,s.substring(at,spans.start()),color,size,heading>0,false);
                        boolean mono = spans.group(1)!=null;
                        String value = mono ? spans.group(1) : spans.group(2)!=null ? spans.group(2) : spans.group(3);
                        insert(doc,value,mono ? MINT : color,mono ? 15 : size,!mono,mono);
                        at=spans.end();
                    }
                    insert(doc,s.substring(at)+(i+1<lines.length ? "\n" : ""),color,size,heading>0,false);
                    doc.setParagraphAttributes(start,doc.getLength()-start,p,false);
                }
            }
            setStyledDocument(doc);
        }
        static void insert(StyledDocument doc,String text,Color color,int size,boolean bold,boolean mono) {
            if (text.isEmpty()) return;
            SimpleAttributeSet style = new SimpleAttributeSet();
            StyleConstants.setForeground(style,color);
            StyleConstants.setFontSize(style,size);
            StyleConstants.setFontFamily(style,mono ? CODE_FONT : font(size,bold).getFamily());
            StyleConstants.setBold(style,bold);
            if (mono && color==MINT) StyleConstants.setBackground(style,PANEL);
            try { doc.insertString(doc.getLength(),text,style); }
            catch (BadLocationException impossible) { throw new AssertionError(impossible); }
        }
    }
}
