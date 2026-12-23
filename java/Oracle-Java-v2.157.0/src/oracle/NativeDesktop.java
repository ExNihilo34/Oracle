package oracle;

import com.google.gson.*;
import java.awt.*;
import java.awt.event.*;
import java.util.HashMap;
import java.util.Map;
import javax.swing.*;

import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;

/** Standalone Swing client. All changes to visible state happen on the event thread. */
final class NativeDesktop {
    private static JFrame window;
    static void open(Oracle app) {
        if (!EventQueue.isDispatchThread()) { EventQueue.invokeLater(() -> open(app)); return; }
        if (window != null && window.isDisplayable()) {
            window.setExtendedState(window.getExtendedState() & ~Frame.ICONIFIED);
            window.setVisible(true); window.toFront(); window.requestFocus();
            return;
        }
        NativeTheme.dialogs();
        NativeDesktop desktop = new NativeDesktop(app.url(),app.remote);
        JFrame f = new JFrame("Oracle Java  " + Oracle.VERSION);
        window = f;
        f.setIconImage(mark(64)); f.setContentPane(desktop.root);
        f.setDefaultCloseOperation(WindowConstants.DO_NOTHING_ON_CLOSE);
        f.addWindowListener(new WindowAdapter() {
            @Override public void windowClosing(WindowEvent e) {
                if ((desktop.busy || desktop.posting) && JOptionPane.showConfirmDialog(f,
                        "Oracle is working. Quit now and stop the current work?", "Quit Oracle",
                        JOptionPane.YES_NO_OPTION)!=JOptionPane.YES_OPTION) return;
                desktop.close(); f.dispose();
                new Thread(() -> System.exit(0),"Oracle desktop shutdown").start();
            }
        });
        Rectangle bounds=GraphicsEnvironment.getLocalGraphicsEnvironment().getMaximumWindowBounds();
        f.setMinimumSize(new Dimension(Math.min(806,bounds.width),Math.min(612,bounds.height)));
        f.setSize(Math.min(1780,(int)Math.min(bounds.width,Math.max(1140,bounds.width*.8))),
                Math.min(1130,(int)Math.min(bounds.height,Math.max(738,bounds.height*.89))));
        f.setLocationRelativeTo(null); f.setVisible(true);
        desktop.start();
    }

    private static final class Item {
        final String id, name, preview,search,projectName;
        boolean starred,project,archived,writing,vision;
        double bytes;
        int context;
        String revision="",projectId="";
        Item(String id,String name,String preview){this(id,name,preview,"");}
        Item(String id,String name,String preview,String project){
            this.id=id;this.name=name;this.preview=preview;this.projectName=project;
            search=NativeFind.normalized(name+" "+preview+" "+project);
        }
        @Override public String toString() { return name; }
    }
    final JPanel root = new JPanel(new BorderLayout()){
        @Override public void paint(Graphics graphics){
            Graphics2D g=smooth(graphics);
            try{super.paint(g);}finally{g.dispose();}
        }
    };
    final NativeClient client;
    private final RemoteAccess sharing;
    private final String endpoint;
    private String lastAnswer="",searchTarget="",searchPhrase="",retryWords="";
    private int searchEpoch;
    private boolean allMessages;
    private String candidate="";
    private JButton devices;
    private final NativeRain conversation;
    private final NativeLibrary shelf;
    private final JPanel rail;
    private final JLabel connection=label("Connecting…",13,SOFT,true);
    private JButton rainControl,chatOptions,pin;
    private boolean pinning,archived;
    private String pinRevision="";
    private boolean starsOnly,draftsOnly,wasDraft;
    private final JButton draftsFilter=button("",false,this::toggleDrafts);
    private void toggleDrafts(){
        draftsOnly=!draftsOnly;draftsFilter.setSelected(draftsOnly);
        if(!rail.isVisible())toggleSidebar();
        filter();
    }
    private boolean hasDraft(String id){
        return !id.isEmpty() && (editor.has(id) || current.equals(id) && (picture!=null || draft.getDocument().getLength()>0));
    }
    private String projectFilter="";
    private final JLabel caption=label("Recents",13,SOFT,true);
    private final JButton clearProject=button("",false,()->filterProject(""));
    private final java.util.List<Item> historyItems = new java.util.ArrayList<>();
    /** Coalesce an entire search result into at most two Swing list events. */
    static final class Recent<T> extends AbstractListModel<T> {
        private java.util.List<T> rows=java.util.Collections.emptyList();
        public int getSize(){return rows.size();}
        int size(){return rows.size();}
        boolean isEmpty(){return rows.isEmpty();}
        T get(int i){return rows.get(i);}
        public T getElementAt(int i){return get(i);}
        void replace(java.util.List<T> values){
            int old=rows.size(),n=values.size(),shared=Math.min(old,n);
            if(rows.equals(values))return;
            rows=values;
            if(shared>0)fireContentsChanged(this,0,shared-1);
            if(old<n)fireIntervalAdded(this,old,n-1);
            else if(old>n)fireIntervalRemoved(this,n,old-1);
        }
    }
    private final Recent<Item> recent = new Recent<>();
    private int hoverRow=-1;
    static boolean rowAction(Rectangle cell,Point point){
        return cell!=null && cell.contains(point) && point.x>=cell.x+cell.width-34;
    }
    private final JList<Item> chats = new JList<Item>(recent){
        private boolean menuPress;
        @Override protected void processMouseEvent(MouseEvent event){
            if(event.getID()==MouseEvent.MOUSE_EXITED){hoverRow=-1;repaint();}
            if(SwingUtilities.isLeftMouseButton(event)){
                if(event.getID()==MouseEvent.MOUSE_PRESSED){
                    int index=locationToIndex(event.getPoint());
                    menuPress=index>=0 && rowAction(getCellBounds(index,index),event.getPoint());
                    if(menuPress && isShowing())recentMenu(index).show(this,event.getX(),event.getY()+3);
                }
                if(menuPress){event.consume();return;}
            }
            super.processMouseEvent(event);
        }
        @Override protected void processMouseMotionEvent(MouseEvent event){
            if(event.getID()==MouseEvent.MOUSE_MOVED){
                int i=locationToIndex(event.getPoint());
                if(i>=0 && !getCellBounds(i,i).contains(event.getPoint()))i=-1;
                if(i!=hoverRow){hoverRow=i;repaint();}
                boolean over=i>=0 && rowAction(getCellBounds(i,i),event.getPoint());
                setCursor(Cursor.getPredefinedCursor(over?Cursor.HAND_CURSOR:Cursor.DEFAULT_CURSOR));
            }else if(menuPress)return;
            super.processMouseMotionEvent(event);
        }
    };
    private final JLabel empty=note("No chats yet"), shortcut=note("Ctrl+K");
    private final JTextField query=new JTextField(){
        @Override protected void paintComponent(Graphics g){
            super.paintComponent(g);
            if(getDocument().getLength()==0 && !hasFocus()){
                Graphics2D p=smooth(g);p.setFont(getFont());p.setColor(SOFT);
                p.drawString("Search chats",1,(getHeight()-p.getFontMetrics().getHeight())/2+p.getFontMetrics().getAscent());p.dispose();
            }
        }
    };
    private final JComboBox<Item> models = choice("Chat model",new Item[0]);
    private final NativeHistory historyView;
    private final NativeWatch watch=new NativeWatch();
    private final NativeTranscript transcript = new NativeTranscript(this::retry);
    private final JTextArea draft = text("Message Oracle",2);
    private final NativeDrafts editor=new NativeDrafts(draft);
    private final JButton attach=button("",false,()->{});
    private final JButton expand=button("",false,this::expandDraft);
    private final JPanel resizeDraft=panel(new BorderLayout());
    private NativeTools tools;
    private final JButton thinking=button("Think · Auto",false,this::thinking);
    private String effort="auto";
    private boolean effortChosen;
    private final Map<String,String> draftEffort=new HashMap<>();
    private final JCheckBox web=new JCheckBox("Web search",true);
    private final NativeSearchNotice disclosure=new NativeSearchNotice();
    private final Map<String,Boolean> draftSearch=new HashMap<>();
    private final java.util.Deque<String> previousChats=new java.util.ArrayDeque<>(),nextChats=new java.util.ArrayDeque<>();
    private boolean projectChat;
    private String currentProject="";
    private boolean searchDefault=true,masterSearch=true,loadedSearch;
    private final JButton remove=button("",false,this::clearImage);
    private final JButton thumbnail=button("",false,this::inspectPicture);
    private final JPanel attachment=panel(new BorderLayout(3,0));
    private Picture picture;
    private boolean loadingImage;
    private int imageEpoch;
    private final JLabel title = label("",16,FG,true);
    private boolean enterSends=true,savingEnter,enterKnown;
    private int enterRevision;
    private int textSize=18,readingEpoch;
    private String replyFace=NativeReading.DEFAULT;
    private boolean savingSize;
    private String sendHint(){return enterSends?"Enter to send   ·   Shift + Enter for a new line":"Ctrl + Enter to send   ·   Enter for a new line";}
    private final JLabel status = note(sendHint());
    private final JButton send = button("Send",true,this::send);
    private final JButton stop = button("Stop",false,this::stop);

    private final Timer timer = new Timer(850, event -> tick());
    private String current = "", selectedModel = "";
    private boolean changing, busy, posting, polling, updating, savingRain;
    private boolean selecting,creatingProjectChat;
    private int modelEpoch;
    private int generation, ticks;

    NativeDesktop(String url) { this(url,null); }
    NativeDesktop(String url,RemoteAccess remote) {
        endpoint=url;sharing=remote;
        client=new NativeClient(url);historyView=new NativeHistory(client,transcript,this::failure);
        root.setBackground(BG);historyView.shortcuts(root,this::message);
        rail=sidebar();root.add(rail,BorderLayout.WEST);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control B"),"Toggle sidebar",this::toggleSidebar);
        transcript.branches(this::changeVersion);
        transcript.steps(this::selectVersion);
        transcript.edits(this::editMessage);
        transcript.quotations(this::quote);transcript.ratings(this::rate);transcript.feedback(this::feedback);
        for(String combo:new String[]{"control EQUALS","control shift EQUALS","control ADD","control PLUS"})
            key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke(combo),"Larger text",()->zoom(2));
        for(String combo:new String[]{"control MINUS","control SUBTRACT"})
            key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke(combo),"Smaller text",()->zoom(-2));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 0"),"Reset text",()->zoom(0));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift T"),"Reply font",()->{
            readingEpoch++;
            typeface(NativeReading.next(replyFace));
            String name=NativeReading.caption(replyFace);
            message(name+" replies   ·   Ctrl+Shift+T to switch   ·   Ctrl+Shift+0 to save");
        });
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift 0"),"Remember text size",this::rememberSize);
        conversation=chat();
        shelf=new NativeLibrary(client,id->{query.setText("");openChat(id);},this::askAbout,()->draft.requestFocusInWindow());
        transcript.artifacts(shelf::openArtifact);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift C"),"Copy reply",()->{
            if(current.isEmpty() || !conversation.isVisible()){message("Open a reply to copy it.");return;}
            String text=transcript.quoteTarget();
            if(text==null){message("No finished reply to copy on this page.");return;}
            message(NativeTranscript.clipboard(text)?"Copied to clipboard.":"Could not access the clipboard. Try again.");
        });
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift Q"),"Quote reply",()->{
            String text=transcript.quoteTarget();
            if(current.isEmpty() || text==null){message("Open a reply to quote it.");return;}
            if(!conversation.isVisible())shelf.close();
            quote(text);
        });
        transcript.documents(shelf::openDocument);
        root.add(shelf.workspace(conversation),BorderLayout.CENTER);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control F"),"Find in chat",()->{
            if(current.isEmpty() || posting || busy){message("Open an idle conversation to search.");return;}
            if(!conversation.isVisible())shelf.close();
            tools.dismiss();historyView.finder.open(()->draft.requestFocusInWindow());
        });
        Runnable find=()->root.getActionMap().get("Find in chat").actionPerformed(null);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("F3"),"Older match",()->historyView.findNext(1,find));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("shift F3"),"Newer match",()->historyView.findNext(-1,find));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control L"),"Your library",this::library);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift L"),"Project library",this::projectLibrary);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift P"),"Prompt starters",this::prompts);
        Runnable actions=()->{tools.dismiss();NativeActions.open(root);};
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("F1"),"Actions",actions);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control SLASH"),"Actions",actions);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("control SLASH"),"Actions",actions);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control N"),"New chat",() -> openChat(""));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt LEFT"),"Previous chat",()->travel(true));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt RIGHT"),"Forward chat",()->travel(false));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 1"),"Chat",this::showChat);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 3"),"Council",this::council);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 4"),"Voice",this::voice);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 5"),"Screen",this::screen);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 6"),"Devices",this::devices);
        setBusy(false);
    }
    private static JButton icon(JButton b,String name){
        b.setIcon(glyph(name,17,INK));return b;
    }
    private static JButton quiet(JButton b,String name,String hint){
        b.putClientProperty("quiet",true);b.setToolTipText(hint);
        if(b.getText().isEmpty())b.getAccessibleContext().setAccessibleName(hint);
        b.setBorder(inset(8,10));b.setFont(font(14,false));
        b.setForeground(SOFT);return icon(b,name);
    }
    private static JButton nav(JButton b,String name,String hint){
        quiet(b,name,hint);b.setHorizontalAlignment(SwingConstants.LEFT);
        b.setBorder(inset(7,11));b.setFont(font(15,false));b.setForeground(FG);b.setIconTextGap(13);
        return b;
    }
    private void typeface(String name){
        replyFace=name;transcript.typeface(replyFace);shelf.reading(replyFace,textSize-18);
    }
    private void loadSize(){
        int token=++readingEpoch;
        client.async(()->client.get("api/reading").getAsJsonObject(),data->{
            if(token!=readingEpoch)return;
            typeface(str(data,"face",NativeReading.DEFAULT));int size=num(data,"size",18);
            if(size!=textSize)applyZoom(size-textSize,false);
        },error->{if(token==readingEpoch)failure("Could not read the saved text size.");});
    }
    private void rememberSize(){
        if(savingSize)return;
        savingSize=true;final int size=textSize;final String face=replyFace;readingEpoch++;
        client.async(()->{
            JsonObject before=client.get("api/reading").getAsJsonObject();
            return client.put("api/reading",obj("size",size,"face",face,"version",num(before,"version",-1)));
        },saved->{savingSize=false;message("Saved reply font and "+size+" pt size for future desktop sessions.");},
            error->{savingSize=false;failure(error);});
    }
    private void zoom(int amount){readingEpoch++;applyZoom(amount,true);}
    private void applyZoom(int amount,boolean announce){
        int delta=transcript.zoom(amount);textSize=18+delta;
        shelf.reading(replyFace,delta);
        inputFont(draft,matrix(17+delta,false));
        draft.revalidate();conversation.revalidate();conversation.repaint();
        if(announce)message("Reply text  "+textSize+" pt   ·   Ctrl+0 to reset   ·   Ctrl+Shift+0 to save");
    }
    private void toggleSidebar(){
        rail.setVisible(!rail.isVisible());root.revalidate();root.repaint();
    }
    private JPanel sidebar() {
        JPanel left=new JPanel(new BorderLayout(0,11));left.setBackground(SIDE);
        left.setPreferredSize(new Dimension(256,0));
        left.setBorder(BorderFactory.createCompoundBorder(BorderFactory.createMatteBorder(0,0,0,1,EDGE),inset(15,14)));
        JLabel name=label("ORACLE",24,FG,true);
        name.setFont(wordmark(24));
        name.setBorder(BorderFactory.createEmptyBorder(0,4,8,0));
        JButton commands=quiet(button("",false,()->NativeActions.open(root)),"help","Find an action or keyboard shortcut  (Ctrl+/ or F1)");
        JPanel brand=line(name,commands,4);
        JButton fresh=nav(button("New chat",false,() -> openChat("")),"plus","Start a conversation  (Ctrl+N)");
        JPanel searchBox=surface(new BorderLayout(8,0),PANEL,9);
        JButton find=quiet(button("",false,this::searchMessages),"search","Search all saved messages  (Ctrl+Shift+F)");
        find.setBorder(inset(1,2));searchBox.add(find,BorderLayout.WEST);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift F"),"Search messages",this::searchMessages);
        query.setCaretColor(MINT);query.setForeground(FG);query.setSelectionColor(SEL);query.setSelectedTextColor(FG);
        query.setOpaque(false);query.setBorder(null);inputFont(query,font(14,false));
        shortcut.setFont(terminal(13,false));
        query.getAccessibleContext().setAccessibleName("Search chat titles and previews");
        searchBox.add(query);searchBox.add(shortcut,BorderLayout.EAST);
        query.getDocument().addDocumentListener(new javax.swing.event.DocumentListener(){
            public void insertUpdate(javax.swing.event.DocumentEvent e){searchEpoch++;candidate="";filter();}
            public void removeUpdate(javax.swing.event.DocumentEvent e){searchEpoch++;candidate="";filter();}
            public void changedUpdate(javax.swing.event.DocumentEvent e){filter();}
        });
        query.setToolTipText("Find a title, preview or project. ↑ ↓ to choose a chat, Enter to open, Shift+Enter for all messages, Shift+F10 for actions, Esc to clear");
        key(query,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("shift F10"),"Search result actions",()->{
            if(recent.isEmpty())return;
            int index=Math.max(0,candidateIndex());
            chats.ensureIndexIsVisible(index);
            if(chats.isShowing()){
                Rectangle cell=chats.getCellBounds(index,index);
                recentMenu(index).show(chats,14,cell.y+cell.height);
            }
        });
        for(int direction:new int[]{-1,1}){
            String move=direction<0?"UP":"DOWN";
            key(query,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke(move),"Search "+move,()->browse(direction));
        }
        query.addFocusListener(new FocusAdapter(){
            public void focusLost(FocusEvent e){candidate="";searchCount();}
        });
        key(query,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("shift ENTER"),"Search saved messages",this::searchMessages);
        query.addActionListener(event -> {
            if(allMessages){searchMessages();return;}
            if(recent.isEmpty() || posting)return;
            String target=recent.get(Math.max(0,candidateIndex())).id;
            query.setText("");candidate="";openChat(target);filter();
            if(chats.getSelectedIndex()>=0)chats.ensureIndexIsVisible(chats.getSelectedIndex());
        });
        key(query,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ESCAPE"),"Clear",() -> {
            boolean emptyQuery=query.getText().isEmpty() && !allMessages;
            allMessages=false;searchEpoch++;
            candidate="";query.setText("");searchCount();
            if(emptyQuery)showChat();
        });
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control K"),"Find",() -> {
            if(!rail.isVisible())toggleSidebar();
            allMessages=false;searchEpoch++;searchCount();query.requestFocusInWindow();query.selectAll();
        });
        JButton council=nav(button("Council",false,this::council),"council","Compare local model perspectives  (Ctrl+3)");
        JButton projects=nav(button("Projects",false,this::projects),"folder","Browse local projects  (Ctrl+P)");
        JButton create=quiet(button("",false,this::createProject),"plus","Create a project  (Ctrl+Alt+P)");
        create.setBorder(inset(6,9));create.getAccessibleContext().setAccessibleName("Create a project");
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control alt P"),"Create a project",this::createProject);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control P"),"Projects",this::projects);
        JButton library=nav(button("Your library",false,this::library),"books","Chats, documents and artifacts  (Ctrl+L)");
        JButton pins=nav(button("Pinned",false,()->{}),"pin","Filter to pinned chats");
        JPanel tools=panel(new GridLayout(1,2,4,0));tools.add(council);
        if (TrinityLauncher.available()) {
            JButton trinity=nav(button("Trinity",false,this::openTrinity),"external","Open Trinity in a separate window  (Ctrl+2)");
            key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 2"),"Open Trinity",this::openTrinity);
            tools.add(trinity);
        }
        for(Component c:tools.getComponents()){
            JButton b=(JButton)c;b.setFont(font(14,false));b.setBorder(inset(7,8));b.setIconTextGap(8);
        }
        left.add(stack(2,brand,fresh,pins,line(projects,create,3),library,tools),BorderLayout.NORTH);
        JPanel items=panel(new BorderLayout(0,6));
        JButton reload=quiet(button("",false,this::refresh),"refresh","Refresh chats and models");
        reload.setBorder(inset(4,8));
        quiet(clearProject,"close","Show chats from every project");clearProject.setVisible(false);
        clearProject.getAccessibleContext().setAccessibleName("Clear project filter");clearProject.setBorder(inset(4,6));
        caption.setBorder(inset(0,10));
        pins.addActionListener(e->{
            starsOnly=!starsOnly;pins.setSelected(starsOnly);
            filter();
        });
        quiet(draftsFilter,"edit","Show chats with unsent drafts  (Ctrl+Shift+D)");
        draftsFilter.setBorder(inset(4,6));draftsFilter.getAccessibleContext().setAccessibleName("Filter unsent drafts");
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift D"),"Chat drafts",this::toggleDrafts);
        items.add(line(caption,row(0,clearProject,draftsFilter,reload),4),BorderLayout.NORTH);
        chats.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        chats.setBackground(SIDE);chats.setFixedCellHeight(34);chats.setFixedCellWidth(200);
        chats.getAccessibleContext().setAccessibleName("Saved chats");
        chats.setCellRenderer((list,item,index,selected,focus) -> {
            boolean active=item.id.equals(candidate) || focus;
            boolean unsent=editor.has(item.id);
            boolean menu=active || selected || index==hoverRow;
            JLabel heading=new JLabel(){
                @Override protected void paintComponent(Graphics graphics){
                    super.paintComponent(graphics);
                    if(menu){
                        Graphics2D g=smooth(graphics);g.setColor(SOFT);
                        for(int i=0;i<3;i++)g.fillOval(getWidth()-25+6*i,getHeight()/2-1,3,3);
                        g.dispose();
                    }
                }
            };
            heading.putClientProperty("html.disable",Boolean.TRUE);
            heading.setText(unsent?"Draft   ·   "+item.name:item.name);heading.setFont(forText(font(14,selected),heading.getText()));
            heading.setForeground(unsent || selected?MINT:FG);
            heading.setOpaque(true);heading.setBackground(active?PANEL:selected?SEL:menu?PANEL:SIDE);
            heading.setBorder(active?BorderFactory.createCompoundBorder(BorderFactory.createLineBorder(MINT),inset(5,9)):inset(6,10));
            if(menu)heading.setBorder(BorderFactory.createCompoundBorder(heading.getBorder(),BorderFactory.createEmptyBorder(0,0,0,25)));
            heading.setIconTextGap(8);
            String state=(item.starred?", pinned":"")+(item.project?", in project "+item.projectName:"");
            heading.getAccessibleContext().setAccessibleName(item.name+state+(unsent?", unsent draft":""));
            heading.getAccessibleContext().setAccessibleDescription(item.preview+". Shift+F10 for chat actions.");
            if(item.starred || item.project)heading.setIcon(glyph(item.starred?"pin":"folder",14,MINT));
            return heading;
        });
        key(chats,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Open selected chat",()->{
            if(chats.getSelectedValue()!=null)openChat(chats.getSelectedValue().id);
        });
        chats.setToolTipText("Right-click or press Shift+F10 for chat actions");
        chats.addMouseListener(new MouseAdapter(){
            private void menu(MouseEvent event){
                if(!event.isPopupTrigger())return;
                int i=chats.locationToIndex(event.getPoint());
                if(i<0 || !chats.getCellBounds(i,i).contains(event.getPoint()))return;
                recentMenu(i).show(chats,event.getX(),event.getY());
            }
            public void mousePressed(MouseEvent e){menu(e);}
            public void mouseReleased(MouseEvent e){menu(e);}
        });
        key(chats,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("shift F10"),"Chat actions",()->{
            int i=chats.getSelectedIndex();if(i<0 || !chats.isShowing())return;
            Rectangle cell=chats.getCellBounds(i,i);recentMenu(i).show(chats,14,cell.y+cell.height);
        });
        chats.addListSelectionListener(e -> {
            if(!changing && !e.getValueIsAdjusting() && chats.getSelectedValue()!=null)
                openChat(chats.getSelectedValue().id);
        });
        empty.setBorder(inset(6,10));
        JPanel history=panel(new BorderLayout());
        history.add(empty,BorderLayout.NORTH);history.add(scroll(chats,SIDE));
        items.add(history);left.add(items,BorderLayout.CENTER);
        JButton monitor=nav(button("Monitor",false,() -> {}),"monitor","View processor, memory and graphics usage  (Ctrl+7)");
        monitor.addActionListener(e -> NativeMonitor.show(client,monitor));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 7"),"Monitor",()->{
            if(!rail.isVisible())toggleSidebar();
            EventQueue.invokeLater(()->{if(monitor.isShowing())monitor.doClick(0);});
        });
        JLabel version=note("v"+Oracle.VERSION);version.setFont(terminal(13,false));
        JPanel foot=line(connection,version,4);
        foot.setBorder(BorderFactory.createCompoundBorder(BorderFactory.createMatteBorder(1,0,0,0,EDGE),
                BorderFactory.createEmptyBorder(15,12,3,12)));
        Runnable updateModels=()->{modelEpoch++;refresh();};
        Runnable showSettings=()->NativeSettings.show(client,root,updateModels,this::loadSize);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control COMMA"),"Settings",showSettings);
        JButton settings=nav(button("Settings",false,showSettings),
                "sliders","Models, chat and reading preferences  (Ctrl+,)");
        devices=nav(button("Pair devices",false,this::devices),"devices","Approve or disconnect a Tailscale device  (Ctrl+6)");
        Runnable showMachines=()->NativeMachines.open(client,root,updateModels);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 8"),"Machines",showMachines);
        JButton machines=nav(button("Machines",false,showMachines),"cpu","Borrow models and memory from paired machines  (Ctrl+8)");
        JPanel utilities=panel(new GridLayout(1,2,4,0));
        for(JButton item:new JButton[]{machines,monitor}){
            item.setFont(font(14,false));item.setBorder(inset(7,8));item.setIconTextGap(8);utilities.add(item);
        }
        left.add(stack(3,devices,utilities,settings,searchBox,foot),BorderLayout.SOUTH);
        return left;
    }
    private void askAbout(String project,String name,String passage){
        if(!project.matches("[a-f0-9]{8,32}") || creatingProjectChat)return;
        if(posting || busy){message("Wait until the reply finishes before starting a project chat.");return;}
        final int stamp=generation;
        creatingProjectChat=true;message("Starting a project chat…");
        client.async(()->chatId(client.post("api/chats",obj("projectId",project))),id->{
            creatingProjectChat=false;
            if(stamp!=generation || posting || busy){refresh();return;}
            query.setText("");openChat(id);
            projectChat=true;web.setSelected(false);loadedSearch=true;draftSearch.put(id,false);
            draft.setText(name.isEmpty()?"":passage.isEmpty()?"Using “"+name+"” as a reference, ":
                    "From “"+name+"”\n\n> "+passage.replace("\n","\n> ")+"\n\n");
            draft.setCaretPosition(draft.getText().length());
            previewSearch();refresh();draft.requestFocusInWindow();
            message(name.isEmpty()?"Your new project chat is ready. Web search stays off.":"Finish your question. No message has been sent.");
        },error->{creatingProjectChat=false;if(stamp==generation)failure(error);});
    }
    private void createProject(){
        String created=NativeProjectDetails.open(root,client,new JsonObject());
        if(!created.matches("[a-f0-9]{8,32}"))return;
        int stamp=generation;
        client.async(()->client.get("api/projects/"+created).getAsJsonObject(),info->{
            if(stamp==generation && created.equals(value(info,"id")))shelf.project(created,value(info,"name"));
        },error->{if(stamp==generation)failure(error);});
    }
    private void browseFiles(){
        tools.dismiss();
        if(!currentProject.isEmpty())projectLibrary();else shelf.documents();
    }
    private void projectLibrary(){
        String project=currentProject;
        if(!project.matches("[a-f0-9]{8,32}")){message("Open a project chat to access its files and instructions.");return;}
        int stamp=generation;
        client.async(()->client.get("api/projects/"+project).getAsJsonObject(),info->{
            if(stamp==generation && project.equals(currentProject) && project.equals(value(info,"id")))
                shelf.project(project,value(info,"name"));
        },error->{if(stamp==generation)failure(error);});
    }
    private void projects(){
        if(posting || busy){message("Wait for the current reply before opening another project.");return;}
        NativeProjects.open(root,client,id->{
            if(posting || busy){refresh();return;}
            query.setText("");openChat(id);projectChat=true;previewSearch();refresh();
        },shelf::project,this::failure);
    }
    private void council(){CouncilWindow.open(root,endpoint);}
    private void voice(){
        String input=draft.getSelectedText();
        if(input==null || input.trim().isEmpty()) input=draft.getText().trim().isEmpty()?lastAnswer:draft.getText();
        final String target=current;
        VoiceWindow.open(root,input,words->{
            if(!current.equals(target)||posting){message("Return to the original chat before inserting dictation.");return;}
            if(words==null || words.isEmpty())return;
            draft.replaceSelection(words);draft.requestFocusInWindow();
        });
    }
    private void screen(){ScreenWindow.open(root,endpoint);}
    private void devices(){
        if(sharing==null){message("Use the main Oracle desktop to pair a device.");return;}
        DeviceWindow.open(root,sharing);
    }
    private void openTrinity() {
        client.async(TrinityLauncher::launch, this::message, this::failure);
    }
    private void library(){
        tools.dismiss();
        if(shelf.isVisible())shelf.close();else shelf.open();
    }
    private void searchMessages(){
        if(!rail.isVisible())toggleSidebar();
        String phrase=query.getText().trim();
        if(phrase.isEmpty()){
            allMessages=true;candidate="";searchCount();query.requestFocusInWindow();
            message("Type words and press Enter to search all saved messages. Esc cancels.");return;
        }
        if(phrase.length()>200 || Chats.CREDENTIAL.matcher(phrase).find()){failure("Use up to 200 characters without credentials.");return;}
        int stamp=++searchEpoch;
        message("Searching saved messages on this computer…");
        client.async(()->client.post("api/chats/search",obj("q",phrase)).getAsJsonArray("matches"),hits->{
            if(stamp!=searchEpoch)return;
            if(hits.size()==0){message("No saved messages matched.");return;}
            message("Found "+hits.size()+(hits.size()==1?" chat.":" chats."));
            JsonObject chosen=NativeFind.pick(root,hits);
            if(chosen==null || posting || stamp!=searchEpoch)return;
            allMessages=false;query.setText("");
            String id=value(chosen,"chatId");
            String match=value(chosen,"messageId");historyView.finder.clear();
            if(id.equals(current)){
                showChat();historyView.locate(match,phrase,this::message);
                return;
            }
            openChat(id);searchTarget=match;searchPhrase=match.isEmpty()?"":phrase;
        },err->{if(stamp==searchEpoch)failure(err);});
    }
    private int candidateIndex(){
        if(!candidate.isEmpty())for(int i=0;i<recent.size();i++)if(candidate.equals(recent.get(i).id))return i;
        return -1;
    }
    private void browse(int direction){
        if(recent.isEmpty())return;
        int i=candidateIndex();
        if(i<0)i=direction<0?recent.size()-1:0;
        else i=Math.max(0,Math.min(recent.size()-1,i+direction));
        candidate=recent.get(i).id;
        chats.ensureIndexIsVisible(i);searchCount();
    }
    private void searchCount(){
        int i=candidateIndex();
        if(i<0)candidate="";
        boolean plain=i<0 && query.getText().trim().isEmpty();
        if(allMessages){
            shortcut.setText("Messages");
            query.getAccessibleContext().setAccessibleDescription("Enter searches all saved messages. Escape cancels.");
            chats.repaint();return;
        }
        shortcut.setText(plain?"Ctrl+K":(i<0?"":(i+1)+"/")+recent.size());
        query.getAccessibleContext().setAccessibleDescription(plain?"Search chat titles and previews":
                i<0?recent.size()+" matches":recent.get(i).name+", "+(i+1)+" of "+recent.size());
        chats.repaint();
    }
    private void filterProject(String id){
        if(!id.isEmpty() && !id.matches("[a-f0-9]{8,32}"))return;
        projectFilter=id;candidate="";filter();
    }
    private void filter(){
        clearProject.setVisible(!projectFilter.isEmpty());
        String projectTitle="";
        if(!projectFilter.isEmpty())for(Item item:historyItems)
            if(item.projectId.equals(projectFilter)){projectTitle=item.projectName;break;}
        caption.setText(projectFilter.isEmpty()?(starsOnly?"Pinned":"Recents"):
            projectTitle.isEmpty()?"Project chats":(starsOnly?"Pinned · ":"")+projectTitle);
        if(draftsOnly)caption.setText((starsOnly?"Pinned drafts":"Drafts")+(projectTitle.isEmpty()?"":" · "+projectTitle));
        caption.setToolTipText(projectFilter.isEmpty()?null:"Project · "+projectTitle);
        caption.getAccessibleContext().setAccessibleName(projectFilter.isEmpty()?caption.getText():"Project filter · "+projectTitle);
        boolean before=changing;
        changing=true;
        try{
            String phrase=NativeFind.normalized(query.getText().trim());String[] terms=phrase.split("\\s+");
            java.util.List<Item> rows=new java.util.ArrayList<>();
            int selected=-1;
            for(Item i:historyItems){
                if(i.archived || draftsOnly && !hasDraft(i.id) || starsOnly && !i.starred || !projectFilter.isEmpty() && !projectFilter.equals(i.projectId))continue;
                if(!NativeFind.matches(i.search,terms))continue;
                if(current.equals(i.id))selected=rows.size();
                rows.add(i);
            }
            recent.replace(rows);
            if(selected<0)chats.clearSelection();else if(selected!=chats.getSelectedIndex())chats.setSelectedIndex(selected);
            empty.setText(draftsOnly?"No matching drafts":phrase.isEmpty()?(starsOnly?"No pinned chats":"No chats yet"):"No matching chats");
            empty.setVisible(recent.isEmpty());searchCount();
        } finally {changing=before;}
    }
    private NativeRain chat() {
        JButton rain=quiet(button("",false,this::toggleRain),"rain","Turn digital rain on or off");
        rain.setSelected(false);rainControl=rain;
        JButton browser=quiet(button("Browser",false,() -> client.browser(this::failure)),
                "external","Open the browser for projects, settings and more");
        JButton voice=quiet(button("Voice",false,this::voice),"mic","Read aloud or dictate a draft  (Ctrl+4)");
        JButton screen=quiet(button("Screen",false,this::screen),"screen","Review one screen action  (Ctrl+5)");
        JButton drawer=quiet(button("",false,this::toggleSidebar),"panel","Show or hide sidebar  (Ctrl+B)");
        pin=quiet(button("",false,this::togglePin),"pin","Pin chat");
        pin.setVisible(false);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift A"),"Archive chat",()->toggleTag(true));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift S"),"Pin chat",this::togglePin);
        chatOptions=quiet(button("",false,this::showChatMenu),"chevron","Chat actions  (Alt+M)");
        chatOptions.getAccessibleContext().setAccessibleName("Chat actions");
        chatOptions.setVisible(false);chatOptions.setBorder(inset(5,5));
        title.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
        title.addMouseListener(new MouseAdapter(){
            @Override public void mouseClicked(MouseEvent e){
                if(e.getClickCount()==1 && SwingUtilities.isLeftMouseButton(e))showChatMenu();
            }
        });
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("alt M"),"Chat actions",this::showChatMenu);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control R"),"Chat details",this::details);

        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control S"),"Save conversation",this::export);
        JPanel header=NativeWorkspace.header(drawer,title,chatOptions,pin,voice,screen,rain,browser);
        JButton picture=icon(button("Ask about an image",false,this::chooseImage),"photo");
        JPanel actions=row(6,icon(button("Draft a note",false,() -> suggest("Help me write a short note about ")),"edit"),
                icon(button("Explain an idea",false,() -> suggest("Explain in simple terms how ")),"spark"),picture);
        for(Component button:actions.getComponents()) button.setFont(font(14,false));
        ((FlowLayout)actions.getLayout()).setAlignment(FlowLayout.CENTER);
        JPanel compose=NativeWorkspace.composer(draft);
        draft.setRows(1);inputFont(draft,matrix(17,false));draft.setBorder(inset(0,4));
        draft.setToolTipText("Type / for tools. Press Enter to send or Shift + Enter for a new line.");
        JPanel input=panel(new BorderLayout(9,0));
        input.add(scroll(draft,PANEL),BorderLayout.CENTER);
        thumbnail.setBorder(inset(1,4));thumbnail.putClientProperty("quiet",true);
        key(thumbnail,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Preview attachment",this::inspectPicture);
        attachment.add(thumbnail,BorderLayout.CENTER);
        attachment.add(quiet(remove,"close","Remove picture"),BorderLayout.EAST);
        attachment.setVisible(false);input.add(attachment,BorderLayout.WEST);
        quiet(expand,"expand","Expand draft  (Ctrl+Shift+M)");expand.setBorder(inset(4,5));
        resizeDraft.add(expand,BorderLayout.NORTH);input.add(resizeDraft,BorderLayout.EAST);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift M"),"Expand draft",this::expandDraft);
        compose.add(input,BorderLayout.CENTER);
        for(JComponent target:new JComponent[]{draft,compose,input})
            new NativeDrop(target,this::loadPicture,bitmap->readPicture(()->NativeClient.pasted(bitmap)),this::failure);
        quiet(attach,"plus","Message tools  (type / in an empty message)");
        attach.setBorder(inset(10,9));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift O"),"Browse files",this::browseFiles);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control O"),"Attach picture",this::chooseImage);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control M"),"Find model",this::findModel);
        models.setPreferredSize(new Dimension(244,37));
        models.putClientProperty("modelMenu",true);
        models.setMaximumRowCount(6);
        models.setRenderer((list,item,index,active,focus)->{
            if(item==null)return note("");
            if(index<0)return label(item.name,14,FG,false);
            return modelRow(item.name,item.preview,item.id.equals(selectedModel),active);
        });
        models.addActionListener(e -> selectModel());
        send.setIcon(glyph("send",19,ON_ACCENT));stop.setIcon(glyph("stop",17,WARN));
        models.putClientProperty("quiet",true);
        for(JButton b:new JButton[]{send,stop}){
            b.getAccessibleContext().setAccessibleName(b.getText());b.setToolTipText(b.getText());
            b.setText("");b.setBorder(inset(5,5));
        }
        NativeWorkspace.toggle(web);
        quiet(thinking,"spark","Thinking effort for the next reply  (Ctrl+T)");
        thinking.setBorder(inset(7,7));thinking.setFont(font(13,true));showEffort();
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control T"),"Thinking effort",this::thinking);
        web.addActionListener(event->{loadedSearch=true;draftSearch.put(current,web.isSelected());previewSearch();});
        draft.getDocument().addDocumentListener(new javax.swing.event.DocumentListener(){
            public void insertUpdate(javax.swing.event.DocumentEvent e){previewSearch();}
            public void removeUpdate(javax.swing.event.DocumentEvent e){previewSearch();}
            public void changedUpdate(javax.swing.event.DocumentEvent e){previewSearch();}
        });
        previewSearch();
        web.setToolTipText("Send public search terms from this message to Bing or Wikipedia. Switch off for private text.");
        JPanel options=panel(new BorderLayout(0,8));
        options.add(disclosure,BorderLayout.NORTH);
        options.add(NativeWorkspace.toolbar(attach,models,web,thinking,send,stop),BorderLayout.CENTER);
        compose.add(options,BorderLayout.SOUTH);
        JPanel bottom=panel(new BorderLayout(0,9));
        status.setHorizontalAlignment(SwingConstants.CENTER);
        bottom.add(compose,BorderLayout.CENTER);bottom.add(status,BorderLayout.SOUTH);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift E"),"Send key",this::toggleSendKey);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Send",()->{
            if(enterKnown && enterSends && !savingEnter)send();else lineBreak();
        });
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("control ENTER"),"Send now",this::send);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("shift ENTER"),"Line",this::lineBreak);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ESCAPE"),"Stop",()->{if(busy)stop();else if(expand.isSelected())expandDraft();});
        tools=new NativeTools(draft,attach,web,thinking,this::chooseImage,this::prompts,this::browseFiles,this::findModel);
        return new NativeRain(header,bottom,historyView,actions,disclosure,draft,tools.menu,status);
    }
    private void lineBreak(){
        if(draft.isEditable() && draft.isEnabled() && !posting)draft.replaceSelection("\n");
    }
    private void applySendKey(boolean enter,boolean announce){
        boolean wasHint=status.getText().equals(sendHint());
        enterSends=enter;enterKnown=true;
        draft.setToolTipText("Paste a picture, drop a PNG or JPEG, or type / for tools. "+sendHint());
        send.setToolTipText(enter?"Send  (Enter)":"Send  (Ctrl+Enter)");
        if(wasHint || announce)message(sendHint());
    }
    private void toggleSendKey(){
        if(!enterKnown || savingEnter || posting)return;
        boolean next=!enterSends;enterRevision++;savingEnter=true;
        client.async(()->client.put("api/settings",obj("sendWithEnter",next)),result->{
            savingEnter=false;applySendKey(bool(result,"sendWithEnter",next),true);draft.requestFocusInWindow();
        },error->{savingEnter=false;failure(error);});
    }
    private void expandDraft(){
        if(posting || !draft.isEditable())return;
        if(!conversation.isVisible())shelf.close();
        tools.dismiss();setExpanded(!expand.isSelected());draft.requestFocusInWindow();
    }
    private void setExpanded(boolean value){
        expand.setSelected(value);conversation.expand(value);
        String title=(value?"Collapse":"Expand")+" draft  (Ctrl+Shift+M)";
        expand.getAccessibleContext().setAccessibleName(title);expand.setToolTipText(title);
        expand.setIcon(glyph(value?"collapse":"expand",16,SOFT));resizeControl();
    }
    private void resizeControl(){
        resizeDraft.setVisible(expand.isSelected() || draft.getLineCount()>2 || draft.getDocument().getLength()>=160);
    }
    private void previewSearch(){
        resizeControl();
        boolean currentDraft=hasDraft(current);
        if(currentDraft!=wasDraft){
            wasDraft=currentDraft;
            if(draftsOnly)EventQueue.invokeLater(this::filter);
        }
        boolean privateDraft=picture!=null || projectChat;
        if(privateDraft)web.setSelected(false);
        web.setEnabled(masterSearch && !privateDraft);
        web.setToolTipText(projectChat?"Project chats stay local.":picture!=null?"Image messages skip web search.":
                "Send public search terms from this message to Bing or Wikipedia. Switch off for private text.");
        disclosure.update(draft.getText(),masterSearch && web.isSelected(),picture!=null,projectChat);
        if(conversation!=null){conversation.revalidate();conversation.repaint();}

    }
    private void rain(boolean on){
        if(rainControl.isSelected()!=on) conversation.toggle();
        rainControl.setSelected(on);
        rainControl.setToolTipText(on?"Turn off digital rain on the home screen":"Turn on digital rain on the home screen");
    }
    private void toggleRain(){
        if(savingRain)return;
        boolean next=!rainControl.isSelected();
        savingRain=true;rain(next);
        client.async(() -> client.put("api/settings",obj("digitalRain",next)),result -> {
            savingRain=false;rain(bool(result,"digitalRain",next));
        },error -> {savingRain=false;rain(!next);failure(error);});
    }
    private void showEffort(){
        String display=NativeThinking.label(effort);
        thinking.putClientProperty("caption","Think · "+display);
        thinking.setToolTipText("Thinking effort · "+display+"  (Ctrl+T)");
        thinking.getAccessibleContext().setAccessibleName("Thinking effort · "+display);
        thinking.setSelected(!"auto".equals(effort));
        if(thinking.getParent()!=null)thinking.getParent().revalidate();
    }
    private void thinking(){
        if(posting || busy)return;
        tools.dismiss();
        if(!conversation.isVisible())shelf.close();
        final int stamp=generation;
        EventQueue.invokeLater(()->{
            if(stamp!=generation || posting || busy)return;
            NativeThinking.open(thinking,effort,choice->{
                if(stamp!=generation || posting || busy)return;
                chooseEffort(choice);
            });
        });
    }
    void chooseEffort(String choice){
        if(posting || busy)return;
        String label=NativeThinking.label(choice);
        effort=label.toLowerCase(java.util.Locale.ROOT);effortChosen=true;
        showEffort();draft.requestFocusInWindow();message("Thinking effort   ·   "+label);
    }
    private void chooseImage(){
        if(posting || loadingImage)return;
        FileDialog dialog=new FileDialog((Frame)SwingUtilities.getWindowAncestor(root),"Choose a PNG or JPEG",FileDialog.LOAD);
        dialog.setFile("*.png;*.jpg;*.jpeg");dialog.setVisible(true);dialog.dispose();
        if(dialog.getFile()==null)return;
        java.nio.file.Path source=java.nio.file.Paths.get(dialog.getDirectory(),dialog.getFile());
        loadPicture(source);
    }
    private void loadPicture(java.nio.file.Path source){readPicture(()->NativeClient.picture(source));}
    private void readPicture(java.util.concurrent.Callable<Picture> reader){
        if(loadingImage || posting){message("Wait before attaching a picture.");return;}
        final int epoch=++imageEpoch;
        loadingImage=true;setBusy(busy);message("Checking picture…");
        client.async(reader,photo -> {
            if(epoch!=imageEpoch)return;
            displayPicture(photo);
            message("Picture attached   ·   Use a model with vision to read it.");
            draft.requestFocusInWindow();
        },err -> {
            if(epoch!=imageEpoch)return;
            loadingImage=false;setBusy(busy);failure(err);
        });
    }
    private void displayPicture(Picture photo){
            picture=photo;loadingImage=false;
            draftSearch.put(current,false);loadedSearch=true;web.setSelected(false);
            thumbnail.setIcon(NativeChatPhoto.thumbnail(photo.preview));
            thumbnail.setToolTipText("Open preview   ·   "+photo.description);
            thumbnail.getAccessibleContext().setAccessibleDescription(photo.description);
            thumbnail.getAccessibleContext().setAccessibleName("Attached picture");
            attachment.setVisible(true);setBusy(busy);
    }
    private void inspectPicture(){
        if(picture!=null)NativePhotoView.open(thumbnail,picture.data,picture.description);
    }
    private void clearImage(){
        imageEpoch++;picture=null;loadingImage=false;
        thumbnail.setIcon(null);thumbnail.setToolTipText(null);thumbnail.getAccessibleContext().setAccessibleDescription(null);attachment.setVisible(false);setBusy(busy);
        if(!busy)message(sendHint());
        draft.requestFocusInWindow();
    }
    private void prompts(){
        if(posting)return;
        String target=current;
        String chosen=NativePrompts.pick(root);
        if(chosen!=null && target.equals(current) && !posting){
            NativePrompts.insert(draft,chosen);draft.requestFocusInWindow();
            message("Review your draft and search terms before sending.");
        }
    }
    private void suggest(String text) {
        if(!draft.isEditable())return;
        if(draft.getText().isEmpty())draft.setText(text);
        else draft.insert(text,draft.getCaretPosition());
        draft.requestFocusInWindow();
    }
    private void showChat() {
        if(!conversation.isVisible())shelf.close();
        draft.requestFocusInWindow();
        if(!current.isEmpty()) poll();
    }
    private void message(String text) { status.setText(text);status.setToolTipText("Oracle · "+text);status.setForeground(SOFT); }
    private void failure(String text) { message(text);status.setForeground(WARN); }
    private void setBusy(boolean writing) {
        previewSearch();
        chatOptions.setVisible(!current.isEmpty());chatOptions.setEnabled(!writing && !posting);

        pin.setVisible(!current.isEmpty());pin.setEnabled(!writing && !posting && !pinning && !pinRevision.isEmpty());
        busy=writing;stop.setVisible(writing);send.setVisible(!writing);
        send.setEnabled(canSend(selectedModel,posting,loadingImage,selecting));
        attach.setEnabled(!posting && !loadingImage);remove.setEnabled(!posting);
        models.setEnabled(!writing && !posting && !selecting);thinking.setEnabled(!writing && !posting && !selecting);
    }
    void refresh() {
        if(updating || selecting) return;
        final int epoch=modelEpoch,keyStamp=enterRevision;
        updating=true;
        client.async(() -> new JsonElement[]{client.get("api/chats?projects=1"),client.get("api/models"),client.get("api/settings")}, data -> {
            if(modelEpoch!=epoch){updating=false;refresh();return;}
            connection.setText("Local server");connection.setIcon(glyph("check",15,MINT));connection.setForeground(MINT);
            updating=false;changing=true;
            try {
                historyItems.clear();
                for(JsonElement e:data[0].getAsJsonArray()) {
                    JsonObject c=e.getAsJsonObject();
                    String name=compact(value(c,"title"),64);
                    historyItems.add(new Item(value(c,"id"),name.isEmpty()?"New chat":name,
                            bool(c,"generating",false)?"Writing…":compact(value(c,"preview"),72),value(c,"projectName")));
                    Item added=historyItems.get(historyItems.size()-1);
                    added.revision=value(c,"updatedAt");added.writing=bool(c,"generating",false);
                    added.archived=bool(c,"archived",false);added.starred=bool(c,"starred",false);added.projectId=value(c,"projectId");added.project=!added.projectId.isEmpty();
                }
                filter();
                if(!savingEnter && keyStamp==enterRevision)applySendKey(bool(data[2].getAsJsonObject(),"sendWithEnter",true),false);
                if(!savingRain)rain(bool(data[2].getAsJsonObject(),"digitalRain",true));
                boolean previousDefault=searchDefault;
                searchDefault=bool(data[2].getAsJsonObject(),"webSearchDefault",true);
                if(previousDefault!=searchDefault && current.isEmpty() && draft.getDocument().getLength()==0 &&
                        picture==null && !draftSearch.containsKey(""))loadedSearch=false;
                masterSearch=bool(data[2].getAsJsonObject(),"webSearch",true);
                web.setEnabled(masterSearch);
                if(!masterSearch)web.setSelected(false);
                else if(!loadedSearch && current.isEmpty()){web.setSelected(searchDefault);loadedSearch=true;}
                previewSearch();
                if(models.isPopupVisible())return;
                JsonObject info=data[1].getAsJsonObject();
                selectedModel=value(info,"current");
                models.removeAllItems();
                for(JsonElement e:info.getAsJsonArray("models")) {
                    JsonObject m=e.getAsJsonObject();
                    Item model=new Item(value(m,"id"),value(m,"name"),modelDetail(m));
                    model.vision=visionEnabled(m);model.bytes=modelBytes(m);
                    model.context=num(m,"contextSize",num(m,"contextSetting",0));
                    models.addItem(model);
                    if(selectedModel.equals(model.id)) models.setSelectedItem(model);
                }
                models.setToolTipText(models.getSelectedItem()==null?"Choose a local model":"Model · "+models.getSelectedItem());
                if(models.getItemCount()==0) {
                    models.addItem(new Item("","No local model",""));
                    message("Add a local GGUF model folder in Settings to start chatting.");
                }
            } finally { changing=false;setBusy(busy); }
        },error -> { updating=false;if(epoch!=modelEpoch){refresh();return;}connection.setText("Disconnected");connection.setIcon(null);connection.setForeground(WARN);failure(error); });
    }
    static boolean visionEnabled(JsonObject model){
        JsonObject prefs=model.has("settings") && model.get("settings").isJsonObject()?model.getAsJsonObject("settings"):obj();
        return bool(model,"vision",false) && bool(prefs,"vision",true);
    }
    static double modelBytes(JsonObject model){
        return model.has("sizeBytes") && model.get("sizeBytes").isJsonPrimitive() && model.getAsJsonPrimitive("sizeBytes").isNumber()?model.get("sizeBytes").getAsDouble():0;
    }
    static String modelDetail(JsonObject model){
        java.util.List<String> parts=new java.util.ArrayList<>();
        double bytes=modelBytes(model);
        if(bytes>0)parts.add(String.format(java.util.Locale.ROOT,"%.1f GiB",bytes/(1L<<30)));
        int context=num(model,"contextSize",num(model,"contextSetting",0));
        if(context>0)parts.add(String.format(java.util.Locale.US,"%,d context",context));
        if(visionEnabled(model))parts.add("Vision");
        String state=value(model,"state");
        if("loaded".equals(state))parts.add("Loaded");
        else if("loading".equals(state))parts.add("Loading");
        return parts.isEmpty()?"Local model":String.join("   ·   ",parts);
    }
    static JPanel modelRow(String name,String detail,boolean current,boolean active){
        JPanel row=new JPanel(new BorderLayout(10,0)){
            @Override public void paint(Graphics g){
                doLayout();for(Component child:getComponents())if(child instanceof Container)((Container)child).doLayout();
                super.paint(g);
            }
        };
        row.setBackground(active?SEL:PANEL);row.setBorder(inset(7,12));
        JLabel tick=note("");tick.setPreferredSize(new Dimension(17,30));
        if(current)tick.setIcon(glyph("check",17,MINT));
        JPanel text=panel(new GridLayout(2,1,0,1));
        text.add(label(name,14,active?MINT:FG,current));text.add(note(detail));
        row.add(tick,BorderLayout.WEST);row.add(text);
        row.getAccessibleContext().setAccessibleName(name+(current?", selected":""));
        row.getAccessibleContext().setAccessibleDescription(detail);
        return row;
    }
    static boolean canSend(String model,boolean saving,boolean attaching,boolean switching){
        return !model.isEmpty() && !saving && !attaching && !switching;
    }
    private void findModel(){
        if(posting || selecting || busy){message("Wait for Oracle to finish before switching models.");return;}
        tools.dismiss();JsonArray choices=new JsonArray();
        for(int n=0;n<models.getItemCount();n++){
            Item m=models.getItemAt(n);
            if(!m.id.isEmpty())choices.add(obj("id",m.id,"title",m.name,
                "vision",m.vision,"bytes",m.bytes,"context",m.context,"current",m.id.equals(selectedModel),"snippet",(m.id.equals(selectedModel)?"Selected   ·   ":"")+m.preview));
        }
        if(choices.isEmpty()){message("Add a model folder in Settings first.");return;}
        String original=selectedModel;
        JsonObject hit=NativeFind.pick(root,choices,"Choose a model","Filter local models by name or by a feature such as Vision.",true);
        if(hit==null)return;
        if(!original.equals(selectedModel) || posting || selecting || busy){
            message("Model state changed. Open the model picker again.");return;
        }
        for(int n=0;n<models.getItemCount();n++)if(models.getItemAt(n).id.equals(value(hit,"id"))){
            models.setSelectedIndex(n);draft.requestFocusInWindow();return;
        }
        message("This model is no longer available.");
    }
    private void selectModel() {
        Item item=(Item)models.getSelectedItem();
        if(changing || selecting || item==null || item.id.isEmpty() || selectedModel.equals(item.id)) return;
        modelEpoch++;selecting=true;setBusy(busy);
        message("Selecting "+item.name+"…");
        client.async(() -> client.post("api/models/select",obj("id",item.id)),
                response -> {
                    selecting=false;selectedModel=item.id;setBusy(busy);
                    models.setToolTipText("Model · "+item.name);
                    message(str(response,"notice","Selected "+item.name));refresh();
                },error -> {
                    selecting=false;selectedModel="";setBusy(busy);failure(error);refresh();
                });
    }
    JPopupMenu recentMenu(int index){
        JPopupMenu popup=new JPopupMenu();
        popup.setBackground(PANEL);
        popup.setBorder(BorderFactory.createCompoundBorder(BorderFactory.createLineBorder(EDGE),inset(5,5)));
        if(index<0 || index>=recent.size())return popup;
        Item row=recent.get(index);
        popup.getAccessibleContext().setAccessibleName("Actions for "+row.name);
        boolean active=current.equals(row.id);
        boolean available=!posting && !pinning && !row.writing && !(active && busy);
        String expected=active?pinRevision:row.revision;
        boolean starred=active?pin.isSelected():row.starred;
        recentAction(popup,"Open chat","chat",!posting,()->{
            query.setText("");candidate="";openChat(row.id);filter();
            if(chats.getSelectedIndex()>=0)chats.ensureIndexIsVisible(chats.getSelectedIndex());
        });
        recentAction(popup,"Chat details","edit",available && !busy,()->details(row.id));
        recentAction(popup,starred?"Unpin chat":"Pin chat","pin",available && !expected.isEmpty(),
            ()->changeTag(row.id,expected,false,!starred));
        if(row.projectId.matches("[a-f0-9]{8,32}")){
            boolean filtered=row.projectId.equals(projectFilter);
            recentAction(popup,filtered?"Show all projects":"Only this project","folder",true,()->filterProject(filtered?"":row.projectId));
        }
        popup.addSeparator();
        recentAction(popup,"Archive chat","archive",available && !expected.isEmpty(),
            ()->changeTag(row.id,expected,true,true));
        return popup;
    }
    private void recentAction(JPopupMenu popup,String text,String icon,boolean available,Runnable action){
        JMenuItem item=new JMenuItem(text,glyph(icon,16,INK));
        item.setBackground(PANEL);item.setForeground(FG);item.setFont(font(14,false));item.setIconTextGap(11);
        item.setBorder(inset(8,12));item.setEnabled(available);item.addActionListener(e->action.run());popup.add(item);
    }
    private void showChatMenu(){
        if(!chatOptions.isShowing() || !chatOptions.isEnabled() || pinRevision.isEmpty() || pinning){
            message("Choose an idle conversation first.");return;
        }
        chatMenu().show(title,0,title.getHeight());
    }
    JPopupMenu chatMenu(){
        JPopupMenu menu=new JPopupMenu();
        menu.setBackground(PANEL);
        menu.setBorder(BorderFactory.createCompoundBorder(BorderFactory.createLineBorder(EDGE),inset(5,5)));
        menu.getAccessibleContext().setAccessibleName("Chat actions");
        menuItem(menu,"Find in chat","search","Find in chat","control F");
        menuItem(menu,"Chat details","edit","Rename or edit instructions","control R");
        menuItem(menu,"Pin chat","pin",pin.isSelected()?"Unpin chat":"Pin chat","control shift S");
        menuItem(menu,"Save conversation","download","Save as text","control S");
        if(transcript.questions().size()>1)menuItem(menu,"Questions","chat","Your questions","control shift J");
        if(!transcript.headings().isEmpty())menuItem(menu,"Reply outline","books","Reply outline","control shift H");
        if(!currentProject.isEmpty())menuItem(menu,"Project library","folder","Project files and instructions","control shift L");
        menu.addSeparator();
        menuItem(menu,"Archive chat","archive",archived?"Restore chat":"Archive chat","control shift A");
        return menu;
    }
    private void menuItem(JPopupMenu menu,String action,String symbol,String label,String shortcut){
        String conversation=current,revision=pinRevision;
        JMenuItem item=new JMenuItem(label,glyph(symbol,16,INK));
        item.setIconTextGap(11);item.setBackground(PANEL);item.setForeground(FG);
        item.setFont(font(14,false));item.setBorder(inset(8,9));
        item.setAccelerator(KeyStroke.getKeyStroke(shortcut));
        item.setEnabled(!current.isEmpty() && !busy && !posting && !pinning && !revision.isEmpty());
        item.addActionListener(event->{
            if(!conversation.equals(current) || !revision.equals(pinRevision) || busy || posting || pinning){
                message("Conversation changed. Open its actions again.");return;
            }
            Action target=root.getActionMap().get(action);
            if(target!=null && target.isEnabled())target.actionPerformed(event);
        });
        menu.add(item);
    }
    private void export(){
        if(current.isEmpty() || posting || busy){message("Choose an idle conversation to save.");return;}
        final String chat=current;
        FileDialog picker=new FileDialog((Frame)SwingUtilities.getWindowAncestor(root),"Save conversation as plain text",FileDialog.SAVE);
        picker.setFile("Oracle-"+java.time.LocalDate.now()+".txt");picker.setVisible(true);picker.dispose();
        String file=picker.getFile();
        if(file==null)return;
        if(!file.toLowerCase(java.util.Locale.ROOT).endsWith(".txt"))file+=".txt";
        final java.nio.file.Path output=java.nio.file.Paths.get(picker.getDirectory(),file);
        client.async(()->NativeExport.write(client.get("api/chats/"+chat).getAsJsonObject(),output),
                count->message("Saved "+count+" messages as plain text."),this::failure);
    }
    private void showPin(JsonObject chat){
        archived=bool(chat,"archived",false);
        boolean pinned=bool(chat,"starred",false);
        pinRevision=value(chat,"updatedAt");
        pin.setSelected(pinned);
        String action=pinned?"Unpin chat":"Pin chat";
        pin.setToolTipText(action+"  (Ctrl+Shift+S)");
        pin.getAccessibleContext().setAccessibleName(action);
        pin.setEnabled(!pinning && !posting && !busy && !pinRevision.isEmpty());
    }
    private void togglePin(){toggleTag(false);}
    private void toggleTag(boolean archive){
        if(current.isEmpty() || busy || posting || pinning || pinRevision.isEmpty()){
            message("Choose an idle conversation first.");return;
        }
        changeTag(current,pinRevision,archive,archive?!archived:!pin.isSelected());
    }
    private void changeTag(String id,String expected,boolean archive,boolean flag){
        if(posting || pinning || current.equals(id) && busy || expected.isEmpty() || !id.matches("[a-f0-9]{8,32}"))return;
        JsonObject update=obj(archive?"archived":"starred",flag,"expected",expected);
        pinning=true;pin.setEnabled(false);
        client.async(()->client.post("api/chats/"+id+"/details",update),saved->{
            pinning=false;
            if(current.equals(id)){
                showPin(saved);
                message(archive?(archived?"Archived in Your library · Ctrl+Shift+A to restore":"Restored to sidebar."):
                        bool(saved,"starred",false)?"Chat pinned.":"Chat unpinned.");
                poll();
            }else setBusy(busy);
            refresh();
        },error->{pinning=false;setBusy(busy);failure(error);if(current.equals(id))poll();refresh();});
    }
    private void details(){details(current);}
    private void details(String target){
        if(posting || busy || !target.matches("[a-f0-9]{8,32}")){message("Choose an idle conversation first.");return;}
        int stamp=generation;
        client.async(()->client.get("api/chats/"+target).getAsJsonObject(),record->{
            if(stamp!=generation || busy || posting || bool(record,"generating",false))return;
            NativeChatDetails.edit(root,client,record,saved->{
                if(!value(record,"projectId").equals(value(saved,"projectId"))){
                    draftSearch.put(target,false);
                    if(current.equals(target)){
                        currentProject=value(saved,"projectId");projectChat=!currentProject.isEmpty();
                        web.setSelected(false);loadedSearch=true;previewSearch();
                    }
                }
                refresh();if(current.equals(target)){title.setText(value(saved,"title"));showPin(saved);poll();message("Chat details updated.");}
            });
        },this::failure);
    }
    private void travel(boolean back){
        if(posting || loadingImage){message("Wait for your message or attachment to finish saving.");return;}
        java.util.Deque<String> from=back?previousChats:nextChats;
        java.util.Deque<String> to=back?nextChats:previousChats;
        while(!from.isEmpty() && from.peekLast().equals(current))from.removeLast();
        if(from.isEmpty()){message(back?"No earlier conversation.":"No later conversation.");return;}
        to.addLast(current);
        visit(from.removeLast(),false);
        filter();
        int selected=chats.getSelectedIndex();
        if(selected>=0)chats.ensureIndexIsVisible(selected);
    }
    private void openChat(String id){visit(id,true);}
    private void visit(String id,boolean remember) {
        if(posting) { message("Wait for your message to be saved."); return; }
        if(!id.isEmpty() && current.equals(id)) { showChat(); return; }
        if(remember && !current.equals(id)){
            previousChats.addLast(current);
            if(previousChats.size()>50)previousChats.removeFirst();
            nextChats.clear();
        }
        tools.dismiss();
        if(picture!=null && !current.equals(id))draftSearch.put(current,false);
        if(expand.isSelected())setExpanded(false);
        Picture restored=editor.switchImage(current,id,picture);
        editor.switchTo(current,id);chats.repaint();
        generation++;polling=false;
        if(!current.equals(id)){
            if(effortChosen && editor.has(current))draftEffort.put(current,effort);
            else draftEffort.remove(current);
            String saved=draftEffort.remove(id);
            effortChosen=saved!=null && (restored!=null || draft.getDocument().getLength()>0);
            effort=effortChosen?saved:"auto";
        }
        showEffort();
        watch.clear();allMessages=false;searchEpoch++;searchTarget="";searchPhrase="";projectChat=false;currentProject="";
        for(Item i:historyItems)if(i.id.equals(id)){projectChat=i.project;break;}
        pinRevision="";pin.setSelected(false);
        current=id;lastAnswer="";retryWords="";historyView.reset();clearImage();
        web.setSelected(masterSearch && draftSearch.getOrDefault(id,searchDefault));loadedSearch=id.isEmpty() || draftSearch.containsKey(id);
        setBusy(false);
        title.setIcon(null);title.setText(id.isEmpty()?"":"Opening chat…");
        if(restored!=null){
            displayPicture(restored);
            message("Draft picture restored. Review it before sending.");
        }else message(sendHint());
        if(draftsOnly)filter();
        if(id.isEmpty()) chats.clearSelection();
        rainControl.setVisible(id.isEmpty());conversation.home(id.isEmpty());showChat();
    }
    private void tick() {
        ticks++;
        if(sharing!=null){
            boolean enabled=!sharing.address().isEmpty();
            int requests=sharing.waiting();
            devices.setText(requests>0?"Pair requests  ·  "+requests:enabled?"Sharing  ·  "+sharing.minutes()+" min":"Pair devices");
            devices.setForeground(requests>0?WARN:enabled?MINT:FG);
        }
        if(!current.isEmpty() && (busy || ticks%8==0)) poll();
        if(ticks%18==0) refresh();
    }
    private void poll() {
        if(current.isEmpty() || posting || polling) return;
        final int epoch=generation;
        final String id=current;
        polling=true;
        JsonObject request=watch.request();
        client.async(() -> client.post("api/chats/"+id+"/watch",request),result -> {
            if(epoch!=generation) return;
            polling=false;
            JsonObject c=watch.accept(result);
            if(c==null)return;
            boolean wasBusy=busy;
            setBusy(bool(c,"generating",false));showPin(c);
            String heading=compact(value(c,"title"),60);
            title.setText((archived?"Archived · ":"")+(heading.isEmpty()?"Chat":heading));
            rainControl.setVisible(false);conversation.home(false);
            if(!effortChosen){effort=str(c,"effort","auto");showEffort();}
            currentProject=value(c,"projectId");projectChat=!currentProject.isEmpty();
            if(projectChat)title.setIcon(glyph("folder",17,MINT));else title.setIcon(null);
            historyView.display(c);
            if(!searchTarget.isEmpty()){
                historyView.locate(searchTarget,searchPhrase,this::message);searchTarget="";searchPhrase="";
            }
            if(!loadedSearch){
                boolean selected=c.has("tools") && c.get("tools").isJsonObject()?bool(c.getAsJsonObject("tools"),"web",searchDefault):searchDefault;
                web.setSelected(masterSearch && selected);loadedSearch=true;
            }
            previewSearch();
            lastAnswer="";
            JsonArray messages=c.getAsJsonArray("messages");
            if(messages!=null)for(int i=messages.size()-1;i>=0;i--){
                JsonObject m=messages.get(i).getAsJsonObject();
                if("assistant".equals(str(m,"role","")) && !str(m,"content","").isEmpty()){
                    lastAnswer=str(m,"content","");break;
                }
            }
            retryWords=NativeSearchNotice.retryTerms(c);
            if(busy) message("Oracle is writing…   ·   Esc to stop");
            else if(wasBusy) { message(sendHint());refresh(); }
        },err -> {
            if(epoch!=generation) return;
            polling=false;failure(err);
        });
    }
    private void feedback(String id,JsonObject reaction){
        if(posting || busy || pinning || current.isEmpty() || pinRevision.isEmpty())return;
        int stamp=generation;String revision=pinRevision;
        JsonObject next=NativeFeedback.open(root,reaction);
        if(next==null)return;
        if(stamp!=generation || !revision.equals(pinRevision)){message("This chat changed. Review the answer and try again.");return;}
        rating(id,next);
    }
    private void rate(String id,String value){
        rating(id,value.isEmpty()?new JsonObject():obj("value",value));
    }
    private void rating(String id,JsonObject feedback){
        if(posting || busy || pinning || current.isEmpty() || pinRevision.isEmpty())return;
        String path="api/chats/"+current+"/messages/"+id+"/reaction";
        feedback.addProperty("expected",pinRevision);
        String value=value(feedback,"value");
        int stamp=++generation;
        posting=true;polling=false;setBusy(false);
        client.async(()->client.put(path,feedback),response->{
            if(stamp!=generation)return;
            posting=false;setBusy(false);watch.clear();poll();
            message(value.isEmpty()?"Rating removed.":"Rating saved with this chat.");
        },problem->{
            if(stamp!=generation)return;
            posting=false;setBusy(false);failure(problem);poll();
        });
    }
    private void quote(String words){
        if(posting || !draft.isEditable() || current.isEmpty())return;
        if(words.length()>8000){message("Select a passage of up to 8,000 characters to quote.");return;}
        if(Chats.CREDENTIAL.matcher(words).find()){failure("Choose a passage without credentials.");return;}
        String value=words.replace("\r\n","\n").replace('\r','\n').trim();
        if(value.isEmpty())return;
        tools.dismiss();loadedSearch=true;draftSearch.put(current,false);web.setSelected(false);
        String section="> "+value.replace("\n","\n> ")+"\n\n";
        int position=draft.getCaretPosition();
        draft.insert(section,0);draft.setCaretPosition(section.length()+position);
        previewSearch();draft.requestFocusInWindow();
        message("Quote added above your draft. Web search is off.");
    }
    private void editMessage(String id,String text){
        if(current.isEmpty() || posting || busy || pinning || pinRevision.isEmpty()){message("Choose an idle chat to edit.");return;}
        if(selecting || selectedModel.isEmpty()){message("Choose an available model before editing.");return;}
        String chat=current;
        NativeEdit.open(root,client,"api/chats/"+chat+"/messages/"+id+"/edit",pinRevision,text,effort,()->{
            draftSearch.put(chat,false);
            if(current.equals(chat)){
                generation++;polling=false;watch.clear();web.setSelected(false);loadedSearch=true;
                setBusy(true);message("Requesting a new version…");poll();
            }
            refresh();
        });
    }
    private void changeVersion(String messageId,int active,int total){
        if(posting || busy || current.isEmpty())return;
        String chat=current;
        JSpinner selection=new JSpinner(new SpinnerNumberModel(active+1,1,total,1));
        selection.getAccessibleContext().setAccessibleName("Reply version");
        JPanel panel=stack(10,label("Choose a saved version",16,FG,true),
                note("The messages after it change with the version you choose."),
                note("You can switch back at any time. No new reply is requested."),
                line(note("Version 1 to "+total),selection,10));
        if(JOptionPane.showConfirmDialog(root,panel,"Conversation versions",JOptionPane.OK_CANCEL_OPTION,
                JOptionPane.PLAIN_MESSAGE)!=JOptionPane.OK_OPTION || !chat.equals(current) || busy || posting)return;
        try{selection.commitEdit();}catch(java.text.ParseException e){failure("Choose a number from 1 to "+total+".");return;}
        int next=((Number)selection.getValue()).intValue()-1;
        if(next==active)return;
        selectVersion(messageId,next,total);
    }
    private void selectVersion(String messageId,int next,int total){
        if(posting || busy || pinning || current.isEmpty() || next<0 || next>=total || pinRevision.isEmpty())return;
        String chat=current,revision=pinRevision;
        int stamp=++generation;
        posting=true;polling=false;setBusy(false);
        client.async(()->client.post("api/chats/"+chat+"/messages/"+messageId+"/version",obj("version",next,"expected",revision)),record->{
            if(stamp!=generation)return;
            posting=false;setBusy(false);showPin(record);historyView.display(record);
            message("Switched to version "+(next+1)+" of "+total+".");poll();refresh();
        },err->{if(stamp==generation){posting=false;setBusy(false);failure(err);poll();}});
    }
    private void retry(String messageId){
        if(posting || busy || current.isEmpty())return;
        if(selecting || selectedModel.isEmpty()){message("Choose an available model before retrying.");return;}
        final String id=current;
        String words=web.isSelected() && !Boolean.getBoolean("oracle.web.offline")?retryWords:"";
        if(!words.isEmpty()){
            int decision=NativeSearchNotice.review(root,words);
            if(decision<0 || decision==2 || busy || posting || !id.equals(current))return;
            if(decision==0)words="";
        }
        final String approved=words;
        final int epoch=++generation;
        polling=false;posting=true;setBusy(false);message("Requesting a new reply…");
        boolean online=!approved.isEmpty();String selectedEffort=effort;
        client.async(() -> client.post("api/chats/"+id+"/regenerate",obj("messageId",messageId,"searchWeb",online,"effort",selectedEffort,"expectedSearch",approved)),
                result -> {
                    if(epoch!=generation)return;
                    posting=false;setBusy(true);poll();refresh();
                },error -> {
                    if(epoch!=generation)return;
                    posting=false;setBusy(false);failure(error);
                });
    }
    private void send() {
        if(tools.menu.isVisible()){tools.dismiss();return;}
        String content=draft.getText().trim();
        if((content.isEmpty() && picture==null) || posting || loadingImage) return;
        if(busy) { message("Wait for Oracle to finish or press Stop."); return; }
        if(selecting){message("Wait for the model change to finish.");return;}
        if(selectedModel.isEmpty()){failure("Choose a model or add a local folder in Settings.");return;}
        if(Chats.CREDENTIAL.matcher(content).find()) { failure("Remove credentials before sending.");return; }
        final String existing=current;
        final java.util.concurrent.atomic.AtomicReference<String> created=new java.util.concurrent.atomic.AtomicReference<>();
        boolean search=masterSearch && web.isSelected() && !projectChat && picture==null;
        JsonObject request=obj("content",content,"searchWeb",search,"effort",effort);
        request.addProperty("expectedSearch",search?WebSearch.query(content):"");
        if(picture!=null){
            JsonArray images=new JsonArray();images.add(picture.data);
            request.add("images",images);
        }
        generation++;polling=false;posting=true;setBusy(false);draft.setEditable(false);message("Sending…");
        client.async(() -> {
            String id=existing.isEmpty()?chatId(client.post("api/chats",obj())):existing;
            if(existing.isEmpty())created.set(id);
            client.post("api/chats/"+id+"/send",request);
            return id;
        },id -> {
            draftSearch.remove(existing);draftEffort.remove(existing);
            if(!existing.equals(id))nextChats.clear();
            current=id;if(expand.isSelected())setExpanded(false);editor.sent(existing);draft.setEditable(true);posting=false;
            clearImage();setBusy(true);message("Waiting for Oracle…");refresh();poll();draft.requestFocusInWindow();
        },error -> {
            posting=false;
            if(created.get()!=null){
                current=created.get();watch.clear();conversation.home(false);rainControl.setVisible(false);
                title.setText("New chat");refresh();poll();
            }
            setBusy(false);draft.setEditable(true);failure(error);draft.requestFocusInWindow();
        });
    }
    private void stop() {
        if(!busy || current.isEmpty()) return;
        final String id=current;
        client.async(() -> client.post("api/chats/"+id+"/stop",obj()),ignored -> poll(),this::failure);
    }
    void start() { loadSize();refresh();timer.start();draft.requestFocusInWindow(); }
    void close() { shelf.close();tools.dismiss();watch.clear();timer.stop();conversation.stop();historyView.reset();client.close();picture=null;editor.close();draftSearch.clear();draftEffort.clear();previousChats.clear();nextChats.clear(); }
}
