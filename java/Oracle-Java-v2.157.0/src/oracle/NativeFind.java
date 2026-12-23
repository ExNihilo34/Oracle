package oracle;
import com.google.gson.*;
import java.awt.*;
import java.awt.event.*;
import java.util.Locale;
import java.util.function.Consumer;
import javax.swing.*;
import javax.swing.event.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;

/** Refine search or project results already returned by the local server. No queries while typing. */
final class NativeFind extends JPanel {
    final JList<JsonObject> list=new JList<>();
    final JTextField filter=new JTextField();
    final JButton open=button("Open chat",true,this::accept);
    final JLabel count=note("");
    final JComboBox<String> sort=choice("Sort models",new String[]{"Default order","Name A–Z","Smallest first","Largest context"});
    final JCheckBox vision=new JCheckBox("Vision only");
    private final JsonArray hits;
    private final boolean models;
    private final String[] keys;
    private static final java.time.format.DateTimeFormatter DATE=java.time.format.DateTimeFormatter
            .ofLocalizedDate(java.time.format.FormatStyle.MEDIUM).withZone(java.time.ZoneId.systemDefault());
    static String origin(JsonObject row){
        if(!row.has("inTitle"))return "";
        String source=Util.bool(row,"inTitle",false)?"Title":"user".equals(value(row,"role"))?"You":
                "assistant".equals(value(row,"role"))?"Oracle":"Message";
        String stamp=value(row,"createdAt");
        if(stamp.isEmpty())stamp=value(row,"updatedAt");
        if(!stamp.isEmpty())try{return source+"   ·   "+DATE.format(java.time.Instant.parse(stamp));}
        catch(java.time.DateTimeException invalid){ /* Imported chats may have no usable date. */ }
        return source;
    }
    private static final java.util.regex.Pattern ACCENTS=java.util.regex.Pattern.compile("(?<=\\p{IsLatin})\\p{M}+");
    private final Consumer<JsonObject> choose;

    NativeFind(JsonArray hits,String title,String hint,Consumer<JsonObject> choose){
        this(hits,title,hint,choose,false);
    }
    NativeFind(JsonArray hits,String title,String hint,Consumer<JsonObject> choose,boolean model){
        super(new BorderLayout(0,12));this.hits=hits;this.choose=choose;this.models=model;
        keys=new String[hits.size()];
        for(int i=0;i<hits.size();i++){
            JsonObject row=hits.get(i).getAsJsonObject();
            keys[i]=normalized(value(row,"title")+" "+value(row,"snippet")+" "+origin(row));
        }
        if(model)open.setText("Select model");
        setBackground(BG);setBorder(inset(19,22));
        JLabel heading=label(title,23,FG,true);heading.setFont(display(23,true));
        filter.getAccessibleContext().setAccessibleName(model?"Find a local model":"Filter results");
        filter.setToolTipText(model?"Type a model name or feature":"Filter these results by title or excerpt");
        filter.setBackground(PANEL);filter.setForeground(FG);filter.setCaretColor(MINT);
        filter.setSelectionColor(SEL);filter.setSelectedTextColor(FG);
        inputFont(filter,font(16,false));filter.setBorder(inset(5,4));filter.setOpaque(false);
        JPanel field=surface(new BorderLayout(8,0),PANEL,8);
        JLabel search=note("");search.setIcon(glyph("search",17,SOFT));
        field.add(search,BorderLayout.WEST);field.add(filter);field.add(count,BorderLayout.EAST);
        if(model){
            NativeWorkspace.toggle(vision);vision.setToolTipText("Only show models with image input enabled  (Ctrl+I)");
            vision.addItemListener(event->updateResults());
            key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control I"),"Vision only",()->vision.doClick(0));
            sort.setFont(font(13,false));sort.setPreferredSize(new Dimension(158,33));
            sort.setToolTipText("Order by name, file size or configured context");
            sort.addActionListener(e->updateResults());
            add(stack(8,heading,note(hint),field,line(vision,sort,8)),BorderLayout.NORTH);
        }else add(stack(8,heading,note(hint),field),BorderLayout.NORTH);
        list.setBackground(BG);list.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        list.setFixedCellHeight(66);
        list.getAccessibleContext().setAccessibleName(model?"Matching local models":"Matching saved conversations");
        list.setCellRenderer((l,item,i,selected,focus)->{
            if(model)return NativeDesktop.modelRow(value(item,"title"),value(item,"snippet"),Util.bool(item,"current",false),selected);
            JPanel row=new JPanel(new GridLayout(2,1)){
                @Override public void paint(Graphics g){doLayout();getComponent(0).doLayout();super.paint(g);}
            };
            row.setBorder(inset(7,12));row.setBackground(selected?SEL:BG);
            String name=compact(value(item,"title"),100);if(name.isEmpty())name="New chat";
            String snippet=compact(value(item,"snippet"),160);
            String source=origin(item);
            JLabel titleText=label(name,15,selected?MINT:FG,true);
            row.add(source.isEmpty()?titleText:line(titleText,note(source),9));
            row.add(note(snippet.isEmpty()?"No preview":snippet));
            row.getAccessibleContext().setAccessibleName(name);
            row.getAccessibleContext().setAccessibleDescription(source.isEmpty()?snippet:source+", "+snippet);
            return row;
        });
        add(scroll(list,BG));
        list.addListSelectionListener(e->open.setEnabled(list.getSelectedValue()!=null));
        list.addMouseListener(new MouseAdapter(){
            public void mouseClicked(MouseEvent e){
                int i=list.locationToIndex(e.getPoint());
                if(e.getClickCount()==2 && SwingUtilities.isLeftMouseButton(e) && i>=0 &&
                   list.getCellBounds(i,i).contains(e.getPoint()))accept();
            }
        });
        JButton cancel=button("Cancel",false,()->choose.accept(null));
        JPanel actions=panel(new FlowLayout(FlowLayout.RIGHT,6,0));actions.add(cancel);actions.add(open);
        add(line(note(model?"↑ ↓   Move     Enter   Select":"↑ ↓   Move     Enter   Open"),actions,8),BorderLayout.SOUTH);
        for(int direction:new int[]{-1,1}){
            String arrow=direction<0?"UP":"DOWN";
            key(filter,WHEN_FOCUSED,KeyStroke.getKeyStroke(arrow),arrow,()->{
                int index=list.getSelectedIndex()+direction;
                if(index>=0 && index<list.getModel().getSize())select(index);
            });
        }
        for(int direction:new int[]{-1,1}){
            String edge=direction<0?"First result":"Last result";
            key(filter,WHEN_FOCUSED,KeyStroke.getKeyStroke(direction<0?"alt HOME":"alt END"),edge,()->{
                int n=list.getModel().getSize();
                if(n>0)select(direction<0?0:n-1);
            });
            String page=direction<0?"Page up":"Page down";
            key(filter,WHEN_FOCUSED,KeyStroke.getKeyStroke(direction<0?"PAGE_UP":"PAGE_DOWN"),page,()->{
                int n=list.getModel().getSize();
                if(n==0)return;
                int step=Math.max(1,list.getVisibleRect().height/Math.max(1,list.getFixedCellHeight())-1);
                select(Math.max(0,Math.min(n-1,list.getSelectedIndex()+direction*step)));
            });
        }
        filter.addActionListener(e->accept());
        key(list,WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Open",this::accept);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel",()->choose.accept(null));
        filter.getDocument().addDocumentListener(new DocumentListener(){
            public void insertUpdate(DocumentEvent e){updateResults();}
            public void removeUpdate(DocumentEvent e){updateResults();}
            public void changedUpdate(DocumentEvent e){}
        });
        updateResults();
    }
    private void select(int index){
        list.setSelectedIndex(index);list.ensureIndexIsVisible(index);
        JsonObject row=list.getSelectedValue();
        if(row!=null)filter.getAccessibleContext().setAccessibleDescription(value(row,"title")+", "+
                (index+1)+" of "+list.getModel().getSize());
    }
    static String normalized(String name){
        return ACCENTS.matcher(java.text.Normalizer.normalize(name,java.text.Normalizer.Form.NFD)).replaceAll("").toLowerCase(Locale.ROOT);
    }
    static boolean matches(String text,String[] terms){
        for(String word:terms)if(!text.contains(word))return false;
        return true;
    }
    void updateResults(){
        String[] terms=normalized(filter.getText().trim()).split("\\s+");
        int preferred=0;
        DefaultListModel<JsonObject> rows=new DefaultListModel<>();
        java.util.List<JsonObject> matches=new java.util.ArrayList<>();
        for(int i=0;i<hits.size();i++){
            JsonObject row=hits.get(i).getAsJsonObject();
            if(models && vision.isSelected() && !Util.bool(row,"vision",false))continue;
            if(!matches(keys[i],terms))continue;
            matches.add(row);
        }
        if(models)switch(sort.getSelectedIndex()){
            case 1:matches.sort((a,b)->value(a,"title").compareToIgnoreCase(value(b,"title")));break;
            case 2:matches.sort((a,b)->Double.compare(sizeOf(a),sizeOf(b)));break;
            case 3:matches.sort((a,b)->Integer.compare(Util.num(b,"context",0),Util.num(a,"context",0)));break;
            default:break;
        }
        for(JsonObject row:matches){
            if(models && Util.bool(row,"current",false))preferred=rows.size();
            rows.addElement(row);
        }
        list.setModel(rows);count.setText(rows.size()==0?"No matches":rows.size()+" of "+hits.size());
        if(!rows.isEmpty()){list.setSelectedIndex(preferred);list.ensureIndexIsVisible(preferred);}
        open.setEnabled(!rows.isEmpty());filter.getAccessibleContext().setAccessibleDescription(count.getText());
    }
    private static double sizeOf(JsonObject item){
        JsonElement bytes=item.get("bytes");
        if(bytes==null || !bytes.isJsonPrimitive() || !bytes.getAsJsonPrimitive().isNumber())return Double.MAX_VALUE;
        return bytes.getAsDouble()>0?bytes.getAsDouble():Double.MAX_VALUE;
    }
    private void accept(){if(list.getSelectedValue()!=null)choose.accept(list.getSelectedValue());}
    static NativeFind outline(java.util.List<NativeTranscript.Heading> headings,Consumer<JsonObject> select){
        JsonArray rows=new JsonArray();
        for(int i=0;i<headings.size();i++){
            NativeTranscript.Heading heading=headings.get(i);
            rows.add(Util.obj("title",heading.title,"index",i,"snippet","Heading "+(i+1)+"   ·   Level "+heading.level));
        }
        NativeFind view=new NativeFind(rows,"Reply outline","Jump to a heading in the current page of messages.",select);
        view.open.setText("Jump to heading");view.filter.getAccessibleContext().setAccessibleName("Find a heading");
        view.filter.setToolTipText("Filter headings on this page");view.list.setFixedCellHeight(44);
        view.list.getAccessibleContext().setAccessibleName("Reply headings");
        view.list.setCellRenderer((list,row,index,selected,focus)->{
            int i=Util.num(row,"index",0);NativeTranscript.Heading heading=headings.get(i);
            JLabel title=label(heading.title,heading.level==1?16:15,selected?MINT:FG,heading.level<3);
            title.setOpaque(true);title.setBackground(selected?SEL:BG);
            int offset=10+Math.min(4,heading.level-1)*16;
            title.setBorder(BorderFactory.createEmptyBorder(6,offset,6,9));
            title.getAccessibleContext().setAccessibleName("Level "+heading.level+", "+heading.title);
            return title;
        });
        return view;
    }
    static void showOutline(Component parent,NativeTranscript transcript,Consumer<String> status){
        java.util.List<NativeTranscript.Heading> headings=transcript.headings();
        if(headings.isEmpty()){status.accept("No formatted reply headings on this page.");return;}
        JDialog window=new JDialog(SwingUtilities.getWindowAncestor(parent),"Reply outline",Dialog.ModalityType.APPLICATION_MODAL);
        NativeFind view=outline(headings,row->{
            window.dispose();
            if(row!=null)status.accept(transcript.showSection(headings.get(Util.num(row,"index",0))));
        });
        window.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);window.setContentPane(view);
        window.setMinimumSize(new Dimension(506,339));window.setSize(564,Math.min(490,264+headings.size()*44));
        window.setLocationRelativeTo(parent);EventQueue.invokeLater(()->view.filter.requestFocusInWindow());
        window.setVisible(true);
    }
    static JsonObject pick(Component parent,JsonArray hits){
        return pick(parent,hits,"Search saved messages","Search up to 40 conversations by title, excerpt, sender or date.");
    }
    static JsonObject pick(Component parent,JsonArray hits,String title,String hint){
        return pick(parent,hits,title,hint,false);
    }
    static JsonObject pick(Component parent,JsonArray hits,String title,String hint,boolean model){
        return pick(parent,hits,title,hint,model,null);
    }
    static JsonObject pick(Component parent,JsonArray hits,String title,String hint,boolean model,String action){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(parent),title,Dialog.ModalityType.APPLICATION_MODAL);
        JsonObject[] selected={null};
        NativeFind view=new NativeFind(hits,title,hint,result->{selected[0]=result;dialog.dispose();},model);
        if(action!=null){
            view.open.setText(action);view.filter.getAccessibleContext().setAccessibleName("Filter "+title.toLowerCase(Locale.ROOT));
            view.list.getAccessibleContext().setAccessibleName(title);
        }
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);dialog.setContentPane(view);
        dialog.setMinimumSize(new Dimension(510,model?383:330));dialog.setSize(598,Math.min(500,(model?350:294)+hits.size()*60));
        dialog.setLocationRelativeTo(parent);EventQueue.invokeLater(()->view.filter.requestFocusInWindow());
        dialog.setVisible(true);return selected[0];
    }
}
