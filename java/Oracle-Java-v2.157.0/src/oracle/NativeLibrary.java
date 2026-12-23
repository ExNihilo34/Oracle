package oracle;

import java.awt.*;
import java.awt.event.*;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.function.Consumer;
import javax.swing.*;
import javax.swing.event.*;
import com.google.gson.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;

/** Local, on-demand reading pane. Only metadata for the active tab is listed. */
final class NativeLibrary extends JPanel {
    enum Kind {
        CHATS("Chats","chat","api/chats"),
        DOCUMENTS("Documents","folder","api/projects/files"),
        ARTIFACTS("Artifacts","code","api/artifacts");
        final String label,icon,path;
        Kind(String label,String icon,String path){this.label=label;this.icon=icon;this.path=path;}
    }
    static final class Entry {
        final Kind kind;
        final String id,title,subtitle,chat,project,date,notice,search;
        final boolean archived;
        final int version;
        Entry(Kind type,JsonObject row)throws IOException{
            kind=type;id=chatId(row);archived=kind==Kind.CHATS && bool(row,"archived",false);
            boolean file=kind==Kind.DOCUMENTS,artifact=kind==Kind.ARTIFACTS;
            project=value(row,"projectId");chat=artifact?value(row,"chatId"):kind==Kind.CHATS?id:"";
            version=num(row,"version",0);
            if(file && !project.matches("[a-f0-9]{8,32}") || artifact && (version<1 || !chat.matches("[a-f0-9]{8,32}")))throw new IOException();
            String name=compact(value(row,file?"name":"title"),180);
            title=!name.isEmpty()?name:kind==Kind.CHATS?"New chat":"Untitled";
            String origin=compact(value(row,file?"project":artifact?"chatTitle":"preview"),120);
            if(archived)origin="Archived"+(origin.isEmpty()?"":"   ·   "+origin);
            subtitle=artifact?"Version "+version+(origin.isEmpty()?"":"   ·   "+origin):origin.isEmpty()?kind.label:origin;
            date=value(row,file?"addedAt":"updatedAt");notice=value(row,"note");
            search=NativeFind.normalized(title+" "+subtitle);
        }
        @Override public String toString(){return title+" · "+subtitle;}
        String path(int n){
            if(kind==Kind.DOCUMENTS)return "api/projects/"+project+"/files/"+id+"/text";
            if(kind==Kind.ARTIFACTS && n>0)return "api/artifacts/"+id+"/text/"+n;
            throw new IllegalArgumentException("Choose a document or artifact.");
        }
    }
    static List<Entry> entries(Kind kind,JsonElement response){
        JsonArray data=kind==Kind.ARTIFACTS?response.getAsJsonObject().getAsJsonArray("artifacts"):response.getAsJsonArray();
        List<Entry> result=new ArrayList<>();
        for(JsonElement element:data){
            if(!element.isJsonObject())continue;
            try{result.add(new Entry(kind,element.getAsJsonObject()));}
            catch(IOException ignored){/* An invalid record must never become a request path. */}
        }
        result.sort((a,b)->b.date.compareTo(a.date));
        return result;
    }

    private final NativeClient client;
    private final Consumer<String> chat;
    interface Ask {void accept(String project,String name,String passage);}
    private final Ask ask;
    private final Runnable returnFocus;
    private final JPanel content=panel(new BorderLayout(0,13)),catalog=panel(new BorderLayout(0,12));
    private final JPanel reader=panel(new BorderLayout(0,12));
    private final JTextField query=new JTextField(){
        @Override protected void paintComponent(Graphics graphics){
            super.paintComponent(graphics);
            if(getDocument().getLength()!=0)return;
            Graphics2D g=smooth(graphics);
            g.setFont(getFont());g.setColor(SOFT);
            FontMetrics f=g.getFontMetrics();
            String noun=kind==null?"library":kind.label.toLowerCase(Locale.ROOT);
            g.drawString("Search "+noun,3,(getHeight()-f.getHeight())/2+f.getAscent());g.dispose();
        }
    };
    /** Replacing a filter fires at most two events regardless of the result count. */
    static final class Rows extends AbstractListModel<Entry>{
        private List<Entry> items=new ArrayList<>();
        @Override public int getSize(){return items.size();}
        @Override public Entry getElementAt(int index){return items.get(index);}
        void clear(){
            int n=items.size();items=new ArrayList<>();if(n>0)fireIntervalRemoved(this,0,n-1);
        }
        void replace(List<Entry> data){
            clear();items=data;if(!items.isEmpty())fireIntervalAdded(this,0,items.size()-1);
        }
        boolean isEmpty(){return items.isEmpty();}
        int size(){return items.size();}
    }
    private final Rows visible=new Rows();
    private final JList<Entry> list=new JList<>(visible);
    private final JLabel count=note(""),status=note(" ");
    private final JComboBox<String> ordering=choice("Sort library",new String[]{"Newest","Oldest","Name A–Z","Name Z–A"});
    private final int[] lastOrder=new int[Kind.values().length];
    private final JButton[] tabs=new JButton[Kind.values().length];
    private final JButton archived=button("Archived",false,()->{});
    private final JButton fresh=button("New chat",false,this::newProjectChat);
    private final JButton upload=button("Add file",false,this::addFile);
    private final JButton open=button("Open",true,this::activate);
    private final JTextArea text=NativeTheme.text("Library text",1);
    private String readingFace=NativeReading.DEFAULT;
    private int readingDelta;
    void reading(String face,int delta){
        readingFace=face;readingDelta=delta;
        inputFont(text,NativeReading.forFace(face,16+delta,false));
    }
    private final NativePageFind finder=new NativePageFind(text);
    private final JLabel heading=label(" ",17,FG,true),origin=note(" ");
    private final JButton source=button("Open chat",false,this::openSource);
    private final JButton edit=button("Edit",false,this::edit);
    private final JButton copy=button("Copy page",false,this::copyPage),save=button("Save text",false,this::saveText);
    private final JButton full=button("Full text",false,this::fullText);
    private final JButton back=button("Back",false,this::back);
    private static final int PAGE=20000;
    private final JComboBox<String> versions=choice("Artifact version",new String[0]);
    private final JButton previous=button("Previous",false,()->turn(-1)),next=button("Next",false,()->turn(1));
    private final JPanel paging=panel(new GridLayout(1,2,8,0));
    private int offset,revision,mark=-1,span,lastPage;
    private boolean loading;
    private Kind kind=Kind.CHATS;
    private List<Entry> records=new ArrayList<>();
    private Entry current;
    private String scope="";
    private final JLabel scopeName=label("Project",15,FG,true);
    private final JPanel scopeRow=panel(new BorderLayout(10,0));
    private int epoch;

    NativeLibrary(NativeClient client,Consumer<String> chat,Ask ask,Runnable focus){
        super(new BorderLayout(0,18));
        this.client=client;this.chat=chat;this.ask=ask;this.returnFocus=focus;
        setBackground(PANEL);setVisible(false);
        setBorder(BorderFactory.createCompoundBorder(BorderFactory.createMatteBorder(0,1,0,0,EDGE),inset(20,20)));
        getAccessibleContext().setAccessibleName("Your library");
        JLabel title=label("Your library",24,FG,true);title.setFont(NativeTheme.display(24,true));
        JButton refresh=icon("refresh","Refresh library",()->load(kind));
        JButton close=icon("close","Close library",this::close);
        JButton search=icon("search","Search library or page  (Ctrl+F)",this::search);
        add(line(title,row(5,search,refresh,close),6),BorderLayout.NORTH);
        add(content,BorderLayout.CENTER);

        JPanel categories=panel(new GridLayout(1,3,4,0));
        for(Kind k:Kind.values()){
            JButton b=tabs[k.ordinal()]=button(k.label,false,()->load(k));
            b.setFont(font(14,false));b.setBorder(inset(8,5));b.putClientProperty("quiet",true);
            int shortcut=k.ordinal()+1;
            b.setToolTipText("Browse "+k.label.toLowerCase(Locale.ROOT)+"  (Alt+"+shortcut+")");
            key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("alt "+shortcut),"Browse "+k.label,()->load(k));
            categories.add(b);
        }
        JPanel field=surface(new BorderLayout(9,0),BG,10);
        JLabel magnifier=note("");magnifier.setIcon(glyph("search",16,SOFT));field.add(magnifier,BorderLayout.WEST);
        query.setColumns(14);query.setBorder(null);inputFont(query,font(15,false));query.setOpaque(false);
        query.setCaretColor(FG);query.setForeground(FG);query.setSelectionColor(SEL);query.setSelectedTextColor(FG);
        query.getAccessibleContext().setAccessibleName("Filter library");
        query.setToolTipText("Filter by name or source");
        field.add(query);
        query.getDocument().addDocumentListener(new DocumentListener(){
            public void insertUpdate(DocumentEvent event){filter();}
            public void removeUpdate(DocumentEvent event){filter();}
            public void changedUpdate(DocumentEvent event){}
        });
        query.addActionListener(e->activate());
        key(query,WHEN_FOCUSED,KeyStroke.getKeyStroke("DOWN"),"Next result",()->highlight(list.getSelectedIndex()+1));
        key(query,WHEN_FOCUSED,KeyStroke.getKeyStroke("UP"),"Previous result",()->highlight(list.getSelectedIndex()-1));
        key(query,WHEN_FOCUSED,KeyStroke.getKeyStroke("alt HOME"),"First result",()->highlight(0));
        key(query,WHEN_FOCUSED,KeyStroke.getKeyStroke("alt END"),"Last result",()->highlight(visible.size()-1));
        for(int direction:new int[]{-1,1}){
            String action=direction<0?"Previous results page":"Next results page";
            key(query,WHEN_FOCUSED,KeyStroke.getKeyStroke(direction<0?"PAGE_UP":"PAGE_DOWN"),action,()->{
                int step=Math.max(1,list.getVisibleRect().height/list.getFixedCellHeight()-1);
                highlight(list.getSelectedIndex()+direction*step);
            });
        }
        query.setToolTipText("Filter by name or source. Use ↑ and ↓ or Page Up and Page Down, then Enter to open.");
        list.getAccessibleContext().setAccessibleName("Library results");
        list.setFixedCellHeight(62);list.setFixedCellWidth(240);list.setBackground(PANEL);
        list.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        list.setCellRenderer((owner,item,index,selected,focusRow)->{
            JPanel words=panel(new GridLayout(2,1));
            JPanel line=new JPanel(new BorderLayout(12,0)){
                @Override public void validate(){super.validate();doLayout();words.doLayout();}
            };line.setBorder(inset(10,10));line.setBackground(selected?SEL:PANEL);
            line.getAccessibleContext().setAccessibleName(item.toString());
            if(focusRow)line.setBorder(BorderFactory.createCompoundBorder(BorderFactory.createLineBorder(MINT),inset(9,9)));
            JLabel marker=note("");marker.setIcon(glyph(item.kind.icon,18,selected?MINT:SOFT));
            line.add(marker,BorderLayout.WEST);
            words.add(label(item.title,15,FG,true));words.add(note(item.subtitle));line.add(words);
            return line;
        });
        list.addListSelectionListener(e->open.setEnabled(list.getSelectedIndex()>=0));
        list.addMouseListener(new MouseAdapter(){
            @Override public void mouseClicked(MouseEvent e){
                int i=list.locationToIndex(e.getPoint());
                if(i>=0 && e.getClickCount()==2 && SwingUtilities.isLeftMouseButton(e)
                        && list.getCellBounds(i,i).contains(e.getPoint()))activate();
            }
        });
        key(list,WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Open selection",this::activate);
        scopeName.setIcon(glyph("folder",17,MINT));scopeName.setIconTextGap(9);
        JButton clear=button("Show all",false,()->{clearScope();query.setText("");filter();query.requestFocusInWindow();});
        clear.setFont(font(13,false));clear.setBorder(inset(5,8));clear.setToolTipText("Include all projects and unassigned chats");
        JButton instructions=button("Instructions",false,this::instructions);
        instructions.setFont(font(13,false));instructions.setBorder(inset(5,8));
        instructions.setToolTipText("Edit this project’s instructions");
        scopeRow.add(scopeName);scopeRow.add(row(4,instructions,clear),BorderLayout.EAST);
        JPanel filters=panel(new BorderLayout(0,9));
        ordering.setPreferredSize(new Dimension(118,39));ordering.setFont(font(13,false));
        ordering.setToolTipText("Sort the current library tab");
        ordering.addActionListener(event->{
            if(kind==null)return;
            lastOrder[kind.ordinal()]=ordering.getSelectedIndex();
            Entry selected=list.getSelectedValue();filter();
            if(selected!=null && visible.size()>0)list.setSelectedValue(selected,true);
        });
        filters.add(scopeRow,BorderLayout.NORTH);filters.add(stack(12,categories,line(field,ordering,8)));
        scopeRow.setVisible(false);catalog.add(filters,BorderLayout.NORTH);
        catalog.add(scroll(list,PANEL));
        upload.setIcon(glyph("plus",15,INK));upload.setToolTipText("Add a document (Ctrl+I) or drop one on the list  ·  Up to 20 MiB");
        TransferHandler fileDrop=new TransferHandler(){
            @Override public boolean canImport(TransferSupport support){
                if(!isVisible() || kind!=Kind.DOCUMENTS || !upload.isEnabled() || current!=null ||
                   !support.isDataFlavorSupported(java.awt.datatransfer.DataFlavor.javaFileListFlavor))return false;
                if(support.isDrop()){
                    if((support.getSourceDropActions()&COPY)==0)return false;
                    support.setDropAction(COPY);
                }
                return true;
            }
            @Override public boolean importData(TransferSupport support){
                if(!canImport(support))return false;
                try{
                    Object value=support.getTransferable().getTransferData(java.awt.datatransfer.DataFlavor.javaFileListFlavor);
                    java.nio.file.Path path=NativeDocument.dropped(value);
                    addFile(path);return true;
                }catch(Exception invalid){
                    count.setText("Choose one file");count.setToolTipText("Drop one local document at a time.");return false;
                }
            }
        };
        list.setTransferHandler(fileDrop);upload.setTransferHandler(fileDrop);catalog.setTransferHandler(fileDrop);
        archived.setToolTipText("Show only archived chats");
        archived.addActionListener(e->{archived.setSelected(!archived.isSelected());filter();});
        fresh.getAccessibleContext().setAccessibleName("New project chat");
        fresh.setToolTipText("Start a new chat with this project's files  (Ctrl+Enter)");fresh.setVisible(false);
        fresh.setFont(font(13,false));fresh.setBorder(inset(7,9));
        catalog.add(line(count,row(5,fresh,archived,upload,open),6),BorderLayout.SOUTH);
        key(catalog,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control I"),"Import document",this::addFile);
        key(catalog,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control ENTER"),"New project chat",this::newProjectChat);

        text.setEditable(false);text.setBackground(BG);text.setBorder(inset(16,15));reading(readingFace,0);
        text.setLineWrap(true);text.setWrapStyleWord(true);text.setTabSize(4);
        versions.setPreferredSize(new Dimension(140,35));
        versions.setToolTipText("Alt+Page Up for the newer version, Alt+Page Down for the older one");
        key(reader,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("alt PAGE_UP"),"Newer version",()->historyStep(-1));
        key(reader,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("alt PAGE_DOWN"),"Older version",()->historyStep(1));
        versions.addActionListener(e->{
            if(loading || current==null || versions.getSelectedIndex()<0)return;
            int n=Integer.parseInt(versions.getSelectedItem().toString().substring(8));
            if(n!=revision)readPage(n,0);
        });
        edit.setToolTipText("Use this text as the starting point for a new artifact version");
        reader.add(line(stack(5,heading,origin),line(versions,edit,6),8),BorderLayout.NORTH);
        paging.add(previous);paging.add(next);
        key(reader,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("alt HOME"),"First page",()->edge(false));
        key(reader,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("alt END"),"Last page",()->edge(true));
        previous.setToolTipText("Alt+Left for previous page, Alt+Home for first");
        next.setToolTipText("Alt+Right for next page, Alt+End for last");
        key(reader,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("alt LEFT"),"Previous page",()->turn(-1));
        key(reader,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("alt RIGHT"),"Next page",()->turn(1));
        JPanel reading=panel(new BorderLayout(0,8));reading.add(finder,BorderLayout.NORTH);reading.add(scroll(text,BG));reader.add(reading);
        key(text,WHEN_FOCUSED,KeyStroke.getKeyStroke("control ENTER"),"Ask about",()->{
            if(current!=null && current.kind==Kind.DOCUMENTS && source.isEnabled())openSource();
        });
        key(text,WHEN_FOCUSED,KeyStroke.getKeyStroke("control F"),"Find text",this::search);
        JPanel actions=panel(new GridLayout(1,0,5,0));
        for(JButton b:new JButton[]{back,copy,save,source}){
            b.setFont(font(13,false));b.setBorder(inset(8,3));actions.add(b);
        }
        save.setToolTipText("Save all text from the selected version as a new .txt file");
        copy.setToolTipText("Copy the visible page as plain text");
        full.setFont(font(13,false));full.setBorder(inset(5,9));
        full.setToolTipText("Read and search all pages of this version  (Ctrl+Shift+G)");
        key(reader,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control shift G"),"Full text",this::fullText);
        reader.add(stack(10,line(status,full,7),paging,actions),BorderLayout.SOUTH);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Leave library",()->{
            if(finder.isVisible())finder.dismiss();else if(current!=null)back();else if(!query.getText().isEmpty())query.setText("");else close();
        });
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control F"),"Filter",this::search);
    }
    private void search(){
        if(current!=null){if(!loading)finder.open();return;}
        query.requestFocusInWindow();query.selectAll();
    }
    private JButton icon(String name,String hint,Runnable action){
        JButton b=button("",false,action);b.setBorder(inset(7,8));b.setIcon(glyph(name,17,INK));
        b.getAccessibleContext().setAccessibleName(hint);b.setToolTipText(hint);b.putClientProperty("quiet",true);
        return b;
    }
    JPanel workspace(JComponent conversation){
        JPanel region=panel(null);
        region.setLayout(new LayoutManager(){
            public void addLayoutComponent(String name,Component c){}
            public void removeLayoutComponent(Component c){}
            public Dimension preferredLayoutSize(Container p){return new Dimension(940,700);}
            public Dimension minimumLayoutSize(Container p){return new Dimension(490,480);}
            public void layoutContainer(Container p){
                int width=p.getWidth(),height=p.getHeight();
                int right=!isVisible()?0:width<956?width:Math.min(700,Math.max(402,width*40/100));
                conversation.setVisible(right<width);
                if(width>right)conversation.setBounds(0,0,width-right,height);
                setBounds(width-right,0,right,height);
            }
        });
        region.add(conversation);region.add(this);
        return region;
    }
    void open(){setVisible(true);load(kind);}
    void documents(){clearScope();setVisible(true);query.setText("");load(Kind.DOCUMENTS);}
    void project(String id,String name){
        if(!id.matches("[a-f0-9]{8,32}"))return;
        scope=id;scopeName.setText(name);scopeName.setToolTipText(name);
        scopeRow.setVisible(true);fresh.setVisible(true);setVisible(true);query.setText("");load(Kind.DOCUMENTS);
    }
    private void instructions(){
        if(scope.isEmpty())return;
        String project=scope;int stamp=epoch;
        client.async(()->client.get("api/projects/"+project).getAsJsonObject(),info->{
            if(stamp==epoch && project.equals(scope) && project.equals(value(info,"id")))NativeInstructions.open(this,client,info);
        },error->{if(stamp==epoch){count.setText(error);count.setToolTipText(error);}});
    }
    private void newProjectChat(){
        if(scope.isEmpty() || current!=null || !isVisible())return;
        ask.accept(scope,"","");
    }
    private void clearScope(){
        fresh.setVisible(false);
        scope="";scopeRow.setVisible(false);scopeName.setText("Project");scopeName.setToolTipText(null);
    }
    void close(){
        if(!isVisible())return;
        ++epoch;finder.clear();setVisible(false);clearScope();current=null;records.clear();visible.clear();text.setText("");query.setText("");
        getParent().revalidate();getParent().repaint();EventQueue.invokeLater(returnFocus);
    }
    private void showPage(JPanel page){
        finder.clear();content.removeAll();content.add(page);content.revalidate();content.repaint();
    }
    void load(Kind tab){load(tab,null,null,0);}
    void openDocument(String project,String file,int start,int length){
        if(!project.matches("[a-f0-9]{8,32}") || !file.matches("[a-f0-9]{8,32}"))return;
        clearScope();setVisible(true);query.setText("");load(Kind.DOCUMENTS,project,file,0,start,length);
    }
    void openArtifact(String chatId,String artifact,int n){
        if(!chatId.matches("[a-f0-9]{8,32}") || !artifact.matches("[a-f0-9]{8,32}") || n<1)return;
        clearScope();setVisible(true);query.setText("");load(Kind.ARTIFACTS,chatId,artifact,n);
    }
    private void load(Kind tab,String owner,String artifact,int n){load(tab,owner,artifact,n,-1,0);}
    private void load(Kind tab,String owner,String artifact,int n,int target,int length){
        final int stamp=++epoch;
        if(kind!=tab)query.setText("");
        if(kind!=tab)archived.setSelected(false);
        archived.setVisible(tab==Kind.CHATS);
        kind=tab;current=null;
        if(ordering.getSelectedIndex()!=lastOrder[kind.ordinal()])ordering.setSelectedIndex(lastOrder[kind.ordinal()]);
        upload.setVisible(kind==Kind.DOCUMENTS);text.setText("");showPage(catalog);
        for(Kind k:Kind.values())tabs[k.ordinal()].setSelected(k==kind);
        query.getAccessibleContext().setAccessibleDescription("Find "+kind.label.toLowerCase(Locale.ROOT)+" by name or source. Arrow keys select a result. Enter opens it.");
        query.repaint();
        records.clear();visible.clear();open.setEnabled(false);count.setText("Loading…");count.setToolTipText(null);
        EventQueue.invokeLater(()->{if(stamp==epoch)query.requestFocusInWindow();});
        client.async(()->entries(tab,client.get(tab.path)),result->{
            if(stamp!=epoch)return;
            records=result;filter();
            if(artifact!=null){
                for(Entry entry:result){
                    if(!artifact.equals(entry.id) || !(tab==Kind.DOCUMENTS?entry.project:entry.chat).equals(owner))continue;
                    list.setSelectedValue(entry,true);
                    preview(entry,n,target,length);
                    return;
                }
                count.setText(tab==Kind.DOCUMENTS?"Document no longer available.":"Artifact no longer available.");
            }
        },error->{if(stamp==epoch){count.setText(error);count.setToolTipText(error);}});
    }
    private void addFile(){addFile(null);}
    private void addFile(java.nio.file.Path dropped){
        if(!upload.isEnabled() || kind!=Kind.DOCUMENTS || current!=null)return;
        int stamp=epoch;
        upload.setEnabled(false);upload.setText("Opening…");
        client.async(()->client.get("api/projects").getAsJsonArray(),projects->{
            if(stamp!=epoch){resetUpload();return;}
            if(!projects.isEmpty()){reviewFile(stamp,dropped,projects,scope);return;}
            String created=NativeProjectDetails.open(this,client,new JsonObject());
            if(created.isEmpty() || stamp!=epoch){resetUpload();return;}
            client.async(()->client.get("api/projects").getAsJsonArray(),updated->{
                if(stamp!=epoch){resetUpload();return;}
                for(JsonElement row:updated)if(created.equals(value(row.getAsJsonObject(),"id"))){
                    reviewFile(stamp,dropped,updated,created);return;
                }
                uploadFailed(stamp,"The project is no longer available. Choose another destination.");
            },error->uploadFailed(stamp,error));
        },error->uploadFailed(stamp,error));
    }
    private void reviewFile(int stamp,java.nio.file.Path dropped,JsonArray projects,String preferred){
            java.nio.file.Path path=dropped==null?NativeDocument.choose(this):dropped;
            if(path==null || stamp!=epoch){resetUpload();return;}
            upload.setText("Reading…");
            client.async(()->NativeDocument.read(path),document->{
                if(stamp!=epoch){resetUpload();return;}
                String target=document.confirm(this,projects,preferred);
                if(target.isEmpty() || stamp!=epoch){resetUpload();return;}
                upload.setText("Adding…");
                client.async(()->chatId(document.upload(client,target)),file->{
                    resetUpload();
                    if(stamp==epoch){
                        if(!target.equals(scope))clearScope();
                        query.setText("");load(Kind.DOCUMENTS,target,file,0);
                    }
                },error->uploadFailed(stamp,error));
            },error->uploadFailed(stamp,error));
    }
    private void resetUpload(){upload.setEnabled(true);upload.setText("Add file");}
    private void uploadFailed(int stamp,String error){
        resetUpload();
        if(epoch==stamp)JOptionPane.showMessageDialog(this,label(compact(error,100),14,FG,false),"Add file",JOptionPane.WARNING_MESSAGE);
    }
    static void sort(List<Entry> matches,int index){
        java.util.Comparator<Entry> title=(a,b)->String.CASE_INSENSITIVE_ORDER.compare(a.title,b.title);
        java.util.Comparator<Entry> date=(a,b)->a.date.compareTo(b.date);
        if(index==1)matches.sort(date);
        else if(index==2 || index==3)matches.sort(index==2?title:title.reversed());
    }
    private void highlight(int index){
        if(visible.isEmpty())return;
        int item=Math.min(visible.size()-1,Math.max(0,index));
        list.setSelectedIndex(item);list.ensureIndexIsVisible(item);
        query.getAccessibleContext().setAccessibleDescription((item+1)+" of "+visible.size()+". "+list.getSelectedValue().title+". Enter opens it.");
    }
    private void filter(){
        String needle=query.getText().trim();String[] terms=NativeFind.normalized(needle).split("\\s+");
        List<Entry> matches=new ArrayList<>();
        for(Entry row:records)if((kind!=Kind.CHATS || !archived.isSelected() || row.archived) && (scope.isEmpty() || scope.equals(row.project)) && NativeFind.matches(row.search,terms))matches.add(row);
        sort(matches,ordering.getSelectedIndex());visible.replace(matches);
        if(!visible.isEmpty())highlight(0);
        else query.getAccessibleContext().setAccessibleDescription("No matches. Change the search to see results.");
        open.setEnabled(!visible.isEmpty());
        list.getAccessibleContext().setAccessibleDescription(visible.size()+" results. Enter opens the selected item.");
        String empty=needle.isEmpty() && kind==Kind.DOCUMENTS?"Drop a file":needle.isEmpty()?"No "+kind.label.toLowerCase(Locale.ROOT)+" yet":"No matches";
        count.setText(visible.isEmpty()?empty:visible.size()+" "+(visible.size()==1?"item":"items"));
    }
    void activate(){
        Entry selected=list.getSelectedValue();
        if(selected==null)return;
        if(selected.kind==Kind.CHATS){close();chat.accept(selected.chat);return;}
        preview(selected,selected.version,-1,0);
    }
    private void preview(Entry entry,int requested,int target,int length){
        mark=target>=0 && target<5000000 && length>0?target:-1;
        span=Math.min(200,Math.max(0,length));
        current=entry;heading.setText(entry.title);origin.setText(entry.subtitle);
        boolean document=entry.kind==Kind.DOCUMENTS;
        source.setText(document?"Ask about":"Open chat");
        source.setToolTipText(document?"Draft a project question about the document or the selected passage  (Ctrl+Enter)":"Go to the original chat");
        source.setVisible(document || !entry.chat.isEmpty());showPage(reader);back.requestFocusInWindow();
        versions.setVisible(entry.kind==Kind.ARTIFACTS);edit.setVisible(versions.isVisible());
        loading=true;versions.removeAllItems();paging.setVisible(false);
        origin.setText(entry.kind==Kind.ARTIFACTS?entry.subtitle.replaceFirst("^Version [0-9]+ *(· *)?", ""):entry.subtitle);
        readPage(requested,mark<0?0:(mark/PAGE)*PAGE);
    }
    void historyStep(int step){
        if(loading || current==null || current.kind!=Kind.ARTIFACTS || !versions.isEnabled())return;
        int target=versions.getSelectedIndex()+step;
        if(target>=0 && target<versions.getItemCount())versions.setSelectedIndex(target);
    }
    void edge(boolean end){
        if(loading || current==null || !(end?next:previous).isEnabled())return;
        readPage(revision,end?lastPage:0);
    }
    void turn(int step){
        if(loading || current==null || !(step>0?next:previous).isEnabled())return;
        readPage(revision,Math.max(0,offset+step*PAGE));
    }
    private void readPage(int n,int start){
        Entry entry=current;
        final int stamp=++epoch;
        full.setEnabled(false);source.setEnabled(entry.kind!=Kind.DOCUMENTS);
        revision=n;offset=start;edit.setEnabled(false);copy.setEnabled(false);save.setEnabled(false);
        loading=true;versions.setEnabled(false);previous.setEnabled(false);next.setEnabled(false);
        text.getHighlighter().removeAllHighlights();
        text.setText("");finder.updateMatches();status.setToolTipText(null);status.setText("Loading text…");
        client.async(()->client.libraryPage(entry.path(n),start),page->{
            if(epoch!=stamp)return;
            if(entry.kind==Kind.ARTIFACTS){
                JsonArray history=page.getAsJsonArray("versions");
                versions.removeAllItems();
                for(int i=history.size()-1;i>=0;i--)versions.addItem("Version "+history.get(i).getAsInt());
                versions.setSelectedItem("Version "+n);
                versions.setEnabled(versions.getItemCount()>1);
            }
            String body=value(page,"text");text.setText(body);text.setCaretPosition(0);
            int length=body.codePointCount(0,body.length()),total=num(page,"total",length);
            if(mark>=start && mark<start+length){
                int from=body.offsetByCodePoints(0,mark-start);
                int to=body.offsetByCodePoints(from,Math.min(span,start+length-mark));
                try{
                    text.getHighlighter().addHighlight(from,to,new javax.swing.text.DefaultHighlighter.DefaultHighlightPainter(CURRENT_MATCH));
                    text.setCaretPosition(from);
                }catch(javax.swing.text.BadLocationException ignored){/* Text is still readable. */}
            }
            String notice=entry.notice.isEmpty()?"":"   ·   "+entry.notice;
            String note=length==0?"No text found":(total>PAGE?"Page "+(start/PAGE+1)+" of "+((total+PAGE-1)/PAGE)+"   ·   ":"")+total+" characters"+notice;
            status.setText(note);status.setToolTipText(note);
            source.setEnabled(entry.kind!=Kind.DOCUMENTS || length>0);
            copy.setEnabled(length>0);save.setEnabled(length>0);full.setEnabled(length>0);
            edit.setEnabled(length>0 && total<=200000);
            edit.setToolTipText(total>200000?"Editing is available up to 200,000 characters":"Save a new version starting with this text");
            lastPage=(Math.max(0,total-1)/PAGE)*PAGE;
            paging.setVisible(total>PAGE);previous.setEnabled(start>0);next.setEnabled(start+length<total);
            loading=false;finder.updateMatches();
        },error->{
            if(stamp!=epoch)return;
            loading=false;status.setText(error);status.setToolTipText(error);
            versions.setEnabled(versions.getItemCount()>1);
        });
    }
    private void fullText(){
        if(current==null || loading || !full.isEnabled())return;
        Entry entry=current;int n=revision,stamp=epoch;
        String before=status.getText(),phrase=finder.isVisible()?finder.input.getText():"";
        full.setEnabled(false);status.setText("Loading full text…");
        client.async(()->NativeLibraryExport.collect(client,entry,n),content->{
            if(stamp!=epoch)return;
            status.setText(before);full.setEnabled(true);
            String caption=entry.kind==Kind.ARTIFACTS?"Version "+n:"Full document";
            NativeMessageReader.open(this,content,readingDelta,readingFace,phrase,entry.title+" · "+caption,caption);
        },error->{if(epoch==stamp){full.setEnabled(true);status.setText(error);status.setToolTipText(error);}});
    }
    private void edit(){
        if(current==null || current.kind!=Kind.ARTIFACTS || loading || !edit.isEnabled())return;
        Entry file=current;
        int n=revision,stamp=epoch;
        String[] history=new String[versions.getItemCount()];
        for(int i=0;i<history.length;i++)history[i]=versions.getItemAt(i);
        int latest=Integer.parseInt(history[0].substring(8));
        edit.setEnabled(false);status.setText("Opening version "+n+"…");
        client.async(()->NativeLibraryExport.collect(client,file,n),value->{
            if(stamp==epoch)NativeArtifactEditor.edit(this,client,file,n,latest,value,history,result->{
                if(stamp!=epoch)return;
                edit.setEnabled(true);
                if(result==null)status.setText("No new version saved.");
                else openArtifact(file.chat,file.id,num(result,"version",n));
            });
        },error->{if(stamp==epoch){edit.setEnabled(true);status.setText(error);}});
    }
    private void copyPage(){
        if(loading || current==null || text.getText().isEmpty())return;
        String body=text.getText();
        try{
            Library.checkText(body);
            Toolkit.getDefaultToolkit().getSystemClipboard().setContents(new java.awt.datatransfer.StringSelection(body),null);
            status.setText("Page copied as plain text.");
        }catch(Problem bad){status.setText("Remove credentials before copying.");}
        catch(RuntimeException busy){status.setText("Clipboard unavailable. Try again.");}
    }
    private void saveText(){
        if(loading || current==null || !save.isEnabled())return;
        Entry file=current;int n=revision,stamp=epoch;
        FileDialog dialog=new FileDialog((Frame)SwingUtilities.getWindowAncestor(this),"Save all text",FileDialog.SAVE);
        dialog.setFile(file.kind==Kind.ARTIFACTS?"Oracle artifact v"+n+".txt":"Oracle document.txt");
        try{
            dialog.setVisible(true);
            if(stamp!=epoch || dialog.getFile()==null || dialog.getDirectory()==null)return;
            String name=dialog.getFile();
            if(!name.toLowerCase(Locale.ROOT).endsWith(".txt"))name+=".txt";
            java.nio.file.Path path=java.nio.file.Paths.get(dialog.getDirectory(),name);
            save.setEnabled(false);status.setText("Saving all text…");
            client.async(()->{
                NativeLibraryExport.save(path,NativeLibraryExport.collect(client,file,n));
                return "Text saved.";
            },message->saved(stamp,message),error->saved(stamp,error));
        }finally{dialog.dispose();}
    }
    private void saved(int stamp,String message){
        if(stamp!=epoch)return;
        save.setEnabled(true);status.setText(message);status.setToolTipText(message);
    }
    private void openSource(){
        if(current!=null && current.kind==Kind.DOCUMENTS){
            if(loading || !source.isEnabled())return;
            String selected=text.getSelectedText();
            String quote=selected==null?"":selected.replace("\r\n","\n").replace('\r','\n').trim();
            if(quote.length()>8000){status.setText("Select up to 8,000 characters.");return;}
            if(Chats.CREDENTIAL.matcher(quote).find()){status.setText("Choose text without credentials.");return;}
            ask.accept(current.project,current.title,quote);return;
        }
        if(current==null || current.chat.isEmpty())return;
        String id=current.chat;close();chat.accept(id);
    }
    private void back(){
        ++epoch;current=null;text.setText("");showPage(catalog);list.requestFocusInWindow();
    }
}
