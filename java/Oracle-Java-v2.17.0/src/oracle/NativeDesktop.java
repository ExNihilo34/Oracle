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
        final String id, name, preview;
        boolean starred,project;
        Item(String id,String name,String preview) { this.id=id;this.name=name;this.preview=preview; }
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
    private String lastAnswer="",searchTarget="",retryWords="";
    private int searchEpoch;
    private JButton devices;
    private final NativeRain conversation;
    private final JPanel rail;
    private final JLabel connection=label("Connecting…",13,SOFT,true);
    private JButton rainControl,details,export;
    private boolean starsOnly;
    private final java.util.List<Item> historyItems = new java.util.ArrayList<>();
    private final DefaultListModel<Item> recent = new DefaultListModel<>();
    private final JList<Item> chats = new JList<>(recent);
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
    private final NativeWatch watch=new NativeWatch();
    private final NativeTranscript transcript = new NativeTranscript(this::retry);
    private final JTextArea draft = text("Message Oracle",2);
    private final NativeDrafts editor=new NativeDrafts(draft);
    private final JButton attach=button("",false,this::chooseImage);
    private final JButton thinking=button("Think · Auto",false,this::thinking);
    private String effort="auto";
    private boolean effortChosen;
    private final JCheckBox web=new JCheckBox("Web search",true);
    private final NativeSearchNotice disclosure=new NativeSearchNotice();
    private final Map<String,Boolean> draftSearch=new HashMap<>();
    private boolean projectChat;
    private boolean searchDefault=true,masterSearch=true,loadedSearch;
    private final JButton remove=button("",false,this::clearImage);
    private final JLabel thumbnail=note("");
    private final JPanel attachment=panel(new BorderLayout(3,0));
    private Picture picture;
    private boolean loadingImage;
    private int imageEpoch;
    private final JLabel title = label("New chat",16,SOFT,true);
    private final JLabel status = note("Enter to send   ·   Shift + Enter for a new line");
    private final JButton send = button("Send",true,this::send);
    private final JButton stop = button("Stop",false,this::stop);

    private final Timer timer = new Timer(850, event -> tick());
    private String current = "", selectedModel = "";
    private boolean changing, busy, posting, polling, updating, savingRain;
    private boolean selecting;
    private int modelEpoch;
    private int generation, ticks;

    NativeDesktop(String url) { this(url,null); }
    NativeDesktop(String url,RemoteAccess remote) {
        endpoint=url;sharing=remote;
        client=new NativeClient(url);
        root.setBackground(BG);
        rail=sidebar();root.add(rail,BorderLayout.WEST);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control B"),"Toggle sidebar",this::toggleSidebar);
        transcript.branches(this::changeVersion);
        conversation=chat();
        root.add(conversation,BorderLayout.CENTER);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift P"),"Prompt starters",this::prompts);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("F1"),"Actions",()->NativeActions.open(root));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control N"),"New chat",() -> openChat(""));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 1"),"Chat",this::showChat);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 3"),"Council",this::council);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 4"),"Voice",this::voice);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 5"),"Screen",this::screen);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 6"),"Devices",this::devices);
        setBusy(false);
    }
    private static JButton icon(JButton b,String name){
        b.setIcon(glyph(name,17,MINT));return b;
    }
    private static JButton quiet(JButton b,String name,String hint){
        b.putClientProperty("quiet",true);b.setToolTipText(hint);
        if(b.getText().isEmpty())b.getAccessibleContext().setAccessibleName(hint);
        b.setBorder(inset(8,10));b.setFont(font(14,false));
        b.setForeground(SOFT);return icon(b,name);
    }
    private static JButton nav(JButton b,String name,String hint){
        quiet(b,name,hint);b.setHorizontalAlignment(SwingConstants.LEFT);
        b.setBorder(inset(7,11));b.setFont(font(14,true));b.setForeground(FG);b.setIconTextGap(13);
        return b;
    }
    private void toggleSidebar(){
        rail.setVisible(!rail.isVisible());root.revalidate();root.repaint();
    }
    private JPanel sidebar() {
        JPanel left=new JPanel(new BorderLayout(0,11));left.setBackground(SIDE);
        left.setPreferredSize(new Dimension(256,0));
        left.setBorder(BorderFactory.createCompoundBorder(BorderFactory.createMatteBorder(0,0,0,1,EDGE),inset(15,14)));
        JLabel name=label("O R A C L E",19,FG,true);
        name.setIcon(new ImageIcon(mark(38)));name.setIconTextGap(12);
        name.setBorder(BorderFactory.createEmptyBorder(0,4,8,0));
        JButton commands=quiet(button("",false,()->NativeActions.open(root)),"help","Find an action or keyboard shortcut  (F1)");
        JPanel brand=line(name,commands,4);
        JButton fresh=button("New chat",true,() -> openChat(""));
        fresh.setToolTipText("Start a conversation  (Ctrl+N)");
        fresh.setIcon(glyph("new",19,SIDE));fresh.setBorder(inset(11,15));
        JPanel searchBox=surface(new BorderLayout(8,0),PANEL,9);
        JButton find=quiet(button("",false,this::searchMessages),"search","Search all saved messages  (Ctrl+Shift+F)");
        find.setBorder(inset(1,2));searchBox.add(find,BorderLayout.WEST);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control shift F"),"Search messages",this::searchMessages);
        query.setCaretColor(MINT);query.setForeground(FG);query.setSelectionColor(SEL);query.setSelectedTextColor(FG);
        query.setOpaque(false);query.setBorder(null);query.setFont(font(14,false));
        query.getAccessibleContext().setAccessibleName("Search chat titles and previews");
        searchBox.add(query);searchBox.add(shortcut,BorderLayout.EAST);
        query.getDocument().addDocumentListener(new javax.swing.event.DocumentListener(){
            public void insertUpdate(javax.swing.event.DocumentEvent e){searchEpoch++;filter();}
            public void removeUpdate(javax.swing.event.DocumentEvent e){searchEpoch++;filter();}
            public void changedUpdate(javax.swing.event.DocumentEvent e){filter();}
        });
        query.addActionListener(event -> { if(!recent.isEmpty())openChat(recent.get(0).id); });
        key(query,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ESCAPE"),"Clear",() -> query.setText(""));
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control K"),"Find",() -> {
            if(!rail.isVisible())toggleSidebar();
            query.requestFocusInWindow();query.selectAll();
        });
        JButton council=nav(button("Council",false,this::council),"council","Compare local model perspectives  (Ctrl+3)");
        JButton projects=nav(button("Projects",false,this::projects),"folder","Browse local projects  (Ctrl+P)");
        JPanel workspaces=panel(new GridLayout(1,2,3,0));workspaces.add(council);workspaces.add(projects);
        for(JButton action:new JButton[]{council,projects}){action.setBorder(inset(8,7));action.setIconTextGap(8);}
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control P"),"Projects",this::projects);
        if (TrinityLauncher.available()) {
            JButton trinity = nav(button("Open Trinity",false,this::openTrinity),
                    "external","Open Trinity in a separate window  (Ctrl+2)");
            key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control 2"),
                    "Open Trinity",this::openTrinity);
            left.add(stack(6,brand,fresh,workspaces,trinity,searchBox),BorderLayout.NORTH);
        } else left.add(stack(6,brand,fresh,workspaces,searchBox),BorderLayout.NORTH);
        JPanel items=panel(new BorderLayout(0,6));
        JButton reload=quiet(button("",false,this::refresh),"refresh","Refresh chats and models");
        reload.setBorder(inset(4,8));
        JLabel caption=label("Recent chats",14,SOFT,true);
        caption.setBorder(inset(0,10));
        JButton stars=quiet(button("",false,()->{}),"star","Show starred chats only");
        stars.setBorder(inset(4,7));stars.addActionListener(e->{
            starsOnly=!starsOnly;stars.setSelected(starsOnly);
            caption.setText(starsOnly?"Starred":"Recent chats");filter();
        });
        items.add(line(caption,row(3,stars,reload),4),BorderLayout.NORTH);
        chats.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        chats.setBackground(SIDE);chats.setFixedCellHeight(56);chats.setFixedCellWidth(200);
        chats.getAccessibleContext().setAccessibleName("Saved chats");
        chats.setCellRenderer((list,item,index,selected,focus) -> {
            JPanel p=new JPanel(new GridLayout(2,1));
            p.setBorder(inset(6,10));p.setBackground(selected?SEL:focus?PANEL:SIDE);
            JLabel heading=label(item.name,14,selected?MINT:FG,true);
            if(item.starred || item.project)heading.setIcon(glyph(item.starred?"star":"folder",14,MINT));
            p.add(heading);p.add(note(item.preview));
            return p;
        });
        chats.addListSelectionListener(e -> {
            if(!changing && !e.getValueIsAdjusting() && chats.getSelectedValue()!=null)
                openChat(chats.getSelectedValue().id);
        });
        empty.setBorder(inset(6,10));
        JPanel history=panel(new BorderLayout());
        history.add(empty,BorderLayout.NORTH);history.add(scroll(chats,SIDE));
        items.add(history);left.add(items,BorderLayout.CENTER);
        JButton monitor=nav(button("Monitor",false,() -> {}),"monitor","View processor, memory and graphics usage");
        monitor.addActionListener(e -> NativeMonitor.show(client,monitor));
        JPanel foot=line(connection,note("v"+Oracle.VERSION),4);
        foot.setBorder(BorderFactory.createCompoundBorder(BorderFactory.createMatteBorder(1,0,0,0,EDGE),
                BorderFactory.createEmptyBorder(15,12,3,12)));
        JButton settings=nav(button("Settings",false,() -> NativeSettings.show(client,root,this::refresh)),
                "sliders","Manage local models");
        devices=nav(button("Pair devices",false,this::devices),"devices","Approve or disconnect a Tailscale device  (Ctrl+6)");
        left.add(stack(3,devices,monitor,settings,foot),BorderLayout.SOUTH);
        return left;
    }
    private void projects(){
        if(posting || busy){message("Wait for the current reply before opening another project.");return;}
        NativeProjects.open(root,client,id->{
            if(posting || busy){refresh();return;}
            query.setText("");openChat(id);projectChat=true;previewSearch();refresh();
        },this::failure);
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
    private void searchMessages(){
        if(!rail.isVisible())toggleSidebar();
        String phrase=query.getText().trim();
        if(phrase.isEmpty()){query.requestFocusInWindow();message("Type words in Search chats, then click the magnifier to search all messages.");return;}
        if(phrase.length()>200 || Chats.CREDENTIAL.matcher(phrase).find()){failure("Use up to 200 characters without credentials.");return;}
        int stamp=++searchEpoch;
        message("Searching saved messages on this computer…");
        client.async(()->client.post("api/chats/search",obj("q",phrase)).getAsJsonArray("matches"),hits->{
            if(stamp!=searchEpoch)return;
            if(hits.size()==0){message("No saved messages matched.");return;}
            message("Found "+hits.size()+(hits.size()==1?" chat.":" chats."));
            JsonObject chosen=NativeFind.pick(root,hits);
            if(chosen==null || posting)return;
            query.setText("");
            String id=value(chosen,"chatId");
            String match=value(chosen,"messageId");
            if(id.equals(current)){
                if(!match.isEmpty() && !transcript.jumpTo(match))message("For earlier messages, open Browser.");
                return;
            }
            openChat(id);searchTarget=match;
        },err->{if(stamp==searchEpoch)failure(err);});
    }
    private void filter(){
        boolean before=changing;
        changing=true;
        try{
            String phrase=query.getText().trim().toLowerCase(java.util.Locale.ROOT);
            shortcut.setVisible(phrase.isEmpty());
            recent.clear();
            for(Item i:historyItems){
                if(starsOnly && !i.starred)continue;
                if(!phrase.isEmpty() && !(i.name+" "+i.preview).toLowerCase(java.util.Locale.ROOT).contains(phrase))continue;
                recent.addElement(i);
                if(current.equals(i.id))chats.setSelectedIndex(recent.size()-1);
            }
            empty.setText(phrase.isEmpty()?(starsOnly?"No starred chats":"No chats yet"):"No matching chats");
            empty.setVisible(recent.isEmpty());
        } finally {changing=before;}
    }
    private NativeRain chat() {
        JButton rain=quiet(button("",false,this::toggleRain),"rain","Turn digital rain on or off");
        rain.setSelected(true);rainControl=rain;
        JButton browser=quiet(button("Browser",false,() -> client.browser(this::failure)),
                "external","Open the browser for projects, settings and more");
        JButton voice=quiet(button("Voice",false,this::voice),"mic","Read aloud or dictate a draft  (Ctrl+4)");
        JButton screen=quiet(button("Screen",false,this::screen),"screen","Review one screen action  (Ctrl+5)");
        JButton drawer=quiet(button("",false,this::toggleSidebar),"panel","Show or hide sidebar  (Ctrl+B)");
        details=quiet(button("",false,this::details),"edit","Edit chat title, star or instructions  (Ctrl+R)");
        details.setVisible(false);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control R"),"Chat details",this::details);
        export=quiet(button("",false,this::export),"download","Save the conversation as text  (Ctrl+S)");
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control S"),"Save conversation",this::export);
        JPanel header=NativeWorkspace.header(drawer,title,details,export,voice,screen,rain,browser);
        JButton picture=icon(button("Ask about an image",false,this::chooseImage),"photo");
        JPanel actions=row(6,icon(button("Draft a note",false,() -> suggest("Help me write a short note about ")),"edit"),
                icon(button("Explain an idea",false,() -> suggest("Explain in simple terms how ")),"spark"),picture);
        for(Component button:actions.getComponents()) button.setFont(font(14,false));
        ((FlowLayout)actions.getLayout()).setAlignment(FlowLayout.CENTER);
        JPanel compose=NativeWorkspace.composer(draft);
        draft.setFont(font(17,false));draft.setBorder(inset(0,4));
        draft.setToolTipText("Press Enter to send. Use Shift + Enter for another line.");
        JPanel input=panel(new BorderLayout(9,0));
        input.add(scroll(draft,PANEL),BorderLayout.CENTER);
        attachment.add(thumbnail,BorderLayout.CENTER);
        attachment.add(quiet(remove,"close","Remove picture"),BorderLayout.EAST);
        attachment.setVisible(false);input.add(attachment,BorderLayout.WEST);
        compose.add(input,BorderLayout.CENTER);
        quiet(attach,"photo","Attach a PNG or JPEG up to 5 MB  (Ctrl+O)");
        attach.setBorder(inset(10,9));
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("control O"),"Attach picture",this::chooseImage);
        models.setPreferredSize(new Dimension(244,37));
        models.addActionListener(e -> selectModel());
        send.setIcon(glyph("send",18,SIDE));stop.setIcon(glyph("stop",17,WARN));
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
        JPanel options=panel(new BorderLayout(0,14));
        options.add(disclosure,BorderLayout.NORTH);
        options.add(NativeWorkspace.toolbar(attach,models,web,thinking,send,stop),BorderLayout.CENTER);
        compose.add(options,BorderLayout.SOUTH);
        JPanel bottom=panel(new BorderLayout(0,9));
        status.setHorizontalAlignment(SwingConstants.CENTER);
        bottom.add(compose,BorderLayout.CENTER);bottom.add(status,BorderLayout.SOUTH);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Send",this::send);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("control ENTER"),"Send now",this::send);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("shift ENTER"),"Line",() -> draft.replaceSelection("\n"));
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ESCAPE"),"Stop",this::stop);
        return new NativeRain(header,bottom,transcript,actions,disclosure,draft);
    }
    private void previewSearch(){
        web.setEnabled(masterSearch && !projectChat);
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
        String choice=NativeThinking.pick(root,effort);
        if(choice==null)return;
        effort=choice;effortChosen=true;showEffort();draft.requestFocusInWindow();
    }
    private void chooseImage(){
        if(posting || loadingImage)return;
        FileDialog dialog=new FileDialog((Frame)SwingUtilities.getWindowAncestor(root),"Choose a PNG or JPEG",FileDialog.LOAD);
        dialog.setFile("*.png;*.jpg;*.jpeg");dialog.setVisible(true);dialog.dispose();
        if(dialog.getFile()==null)return;
        java.nio.file.Path source=java.nio.file.Paths.get(dialog.getDirectory(),dialog.getFile());
        final int epoch=++imageEpoch;
        loadingImage=true;setBusy(busy);message("Checking picture…");
        client.async(() -> NativeClient.picture(source),photo -> {
            if(epoch!=imageEpoch)return;
            picture=photo;loadingImage=false;
            thumbnail.setIcon(NativeChatPhoto.thumbnail(photo.preview));
            thumbnail.getAccessibleContext().setAccessibleName("Attached picture");
            attachment.setVisible(true);setBusy(busy);
            message("Picture attached   ·   Use a model with vision to read it.");
            draft.requestFocusInWindow();
        },err -> {
            if(epoch!=imageEpoch)return;
            loadingImage=false;setBusy(busy);failure(err);
        });
    }
    private void clearImage(){
        imageEpoch++;picture=null;loadingImage=false;
        thumbnail.setIcon(null);attachment.setVisible(false);setBusy(busy);
        if(!busy)message("Enter to send   ·   Shift + Enter for a new line");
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
        draft.requestFocusInWindow();
        if(!current.isEmpty()) poll();
    }
    private void message(String text) { status.setText(text);status.setToolTipText("Oracle · "+text);status.setForeground(SOFT); }
    private void failure(String text) { message(text);status.setForeground(WARN); }
    private void setBusy(boolean writing) {
        previewSearch();
        export.setVisible(!current.isEmpty());export.setEnabled(!writing && !posting);
        details.setVisible(!current.isEmpty());details.setEnabled(!writing && !posting);
        busy=writing;stop.setVisible(writing);send.setVisible(!writing);
        send.setEnabled(canSend(selectedModel,posting,loadingImage,selecting));
        attach.setEnabled(!posting && !loadingImage);remove.setEnabled(!posting);
        models.setEnabled(!writing && !posting && !selecting);thinking.setEnabled(!writing && !posting && !selecting);
    }
    void refresh() {
        if(updating || selecting) return;
        final int epoch=modelEpoch;
        updating=true;
        client.async(() -> new JsonElement[]{client.get("api/chats"),client.get("api/models"),client.get("api/settings")}, data -> {
            if(modelEpoch!=epoch){updating=false;refresh();return;}
            connection.setText("Local server");connection.setIcon(glyph("check",15,MINT));connection.setForeground(MINT);
            updating=false;changing=true;
            try {
                historyItems.clear();
                for(JsonElement e:data[0].getAsJsonArray()) {
                    JsonObject c=e.getAsJsonObject();
                    String name=compact(value(c,"title"),64);
                    historyItems.add(new Item(value(c,"id"),name.isEmpty()?"New chat":name,
                            bool(c,"generating",false)?"Writing…":compact(value(c,"preview"),72)));
                    Item added=historyItems.get(historyItems.size()-1);
                    added.starred=bool(c,"starred",false);added.project=!value(c,"projectId").isEmpty();
                }
                filter();
                if(!savingRain)rain(bool(data[2].getAsJsonObject(),"digitalRain",true));
                searchDefault=bool(data[2].getAsJsonObject(),"webSearchDefault",true);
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
                    Item model=new Item(value(m,"id"),value(m,"name"),"");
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
    static boolean canSend(String model,boolean saving,boolean attaching,boolean switching){
        return !model.isEmpty() && !saving && !attaching && !switching;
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
    private void details(){
        if(posting || busy || current.isEmpty()){message("Choose an idle conversation first.");return;}
        String target=current;
        client.async(()->client.get("api/chats/"+target).getAsJsonObject(),record->{
            if(!current.equals(target) || busy || posting)return;
            JsonObject update=NativeChatDetails.edit(root,record);
            if(update==null || !current.equals(target) || busy || posting)return;
            client.async(()->client.post("api/chats/"+target+"/details",update),saved->{
                refresh();if(current.equals(target)){title.setText(value(saved,"title"));poll();message("Chat details updated.");}
            },this::failure);
        },this::failure);
    }
    private void openChat(String id) {
        if(posting) { message("Wait for your message to be saved."); return; }
        if(!id.isEmpty() && current.equals(id)) { showChat(); return; }
        editor.switchTo(current,id);
        generation++;polling=false;
        effort="auto";effortChosen=false;showEffort();
        watch.clear();searchEpoch++;searchTarget="";projectChat=false;
        for(Item i:historyItems)if(i.id.equals(id)){projectChat=i.project;break;}
        current=id;lastAnswer="";retryWords="";transcript.reset();clearImage();
        web.setSelected(masterSearch && draftSearch.getOrDefault(id,searchDefault));loadedSearch=id.isEmpty() || draftSearch.containsKey(id);
        setBusy(false);
        title.setIcon(null);title.setText(id.isEmpty()?"New chat":"Opening chat…");
        message("Enter to send   ·   Shift + Enter for a new line");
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
            setBusy(bool(c,"generating",false));
            String heading=compact(value(c,"title"),60);
            title.setText(heading.isEmpty()?"Chat":heading);
            rainControl.setVisible(false);conversation.home(false);
            if(!effortChosen){effort=str(c,"effort","auto");showEffort();}
            projectChat=!value(c,"projectId").isEmpty();
            if(projectChat)title.setIcon(glyph("folder",17,MINT));else title.setIcon(null);
            transcript.display(c);
            if(!searchTarget.isEmpty()){
                boolean found=transcript.jumpTo(searchTarget);searchTarget="";
                message(found?"Jumped to the matching message.":"For matches older than 150 messages, open Browser.");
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
            else if(wasBusy) { message("Enter to send   ·   Shift + Enter for a new line");refresh(); }
        },err -> {
            if(epoch!=generation) return;
            polling=false;failure(err);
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
        int stamp=++generation;
        posting=true;polling=false;setBusy(false);
        client.async(()->client.post("api/chats/"+chat+"/messages/"+messageId+"/version",obj("version",next)),record->{
            if(stamp!=generation)return;
            posting=false;setBusy(false);transcript.display(record);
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
        String content=draft.getText().trim();
        if((content.isEmpty() && picture==null) || posting || loadingImage) return;
        if(busy) { message("Wait for Oracle to finish or press Stop."); return; }
        if(selecting){message("Wait for the model change to finish.");return;}
        if(selectedModel.isEmpty()){failure("Choose a model or add a local folder in Settings.");return;}
        if(Chats.CREDENTIAL.matcher(content).find()) { failure("Remove credentials before sending.");return; }
        final String existing=current;
        final java.util.concurrent.atomic.AtomicReference<String> created=new java.util.concurrent.atomic.AtomicReference<>();
        JsonObject request=obj("content",content,"searchWeb",web.isSelected(),"effort",effort);
        request.addProperty("expectedSearch",web.isSelected() && !projectChat && picture==null?WebSearch.query(content):"");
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
            draftSearch.remove(existing);
            current=id;editor.sent(existing);draft.setEditable(true);posting=false;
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
    void start() { refresh();timer.start();draft.requestFocusInWindow(); }
    void close() { watch.clear();timer.stop();conversation.stop();transcript.reset();client.close();editor.close();draftSearch.clear(); }
}
