package oracle;

import com.google.gson.*;
import java.awt.*;
import java.awt.datatransfer.StringSelection;
import java.awt.event.*;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import javax.swing.*;
import javax.swing.text.*;
import static oracle.NativeTheme.*;
import static oracle.CouncilPlan.*;
import static oracle.Util.*;

/** Modeless Council workspace. Its lifetime is independent of a run on the local server. */
final class CouncilWindow implements AutoCloseable {
    private static JDialog window;
    static void open(Component parent,String url){
        if(!EventQueue.isDispatchThread()){EventQueue.invokeLater(() -> open(parent,url));return;}
        if(window!=null && window.isDisplayable()){window.setVisible(true);window.toFront();return;}
        Window owner=parent instanceof Window?(Window)parent:parent==null?null:SwingUtilities.getWindowAncestor(parent);
        CouncilWindow view=new CouncilWindow(url);
        JDialog dialog=window=new JDialog(owner,"Oracle  ·  Council",Dialog.ModalityType.MODELESS);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
        dialog.setIconImage(mark(64));dialog.setContentPane(view.root);
        dialog.addWindowListener(new WindowAdapter(){
            @Override public void windowClosed(WindowEvent e){view.close();if(window==dialog)window=null;}
        });
        Rectangle bounds=GraphicsEnvironment.getLocalGraphicsEnvironment().getMaximumWindowBounds();
        dialog.setMinimumSize(new Dimension(Math.min(870,bounds.width),Math.min(600,bounds.height)));
        dialog.setSize(Math.min(1180,bounds.width),Math.min(825,bounds.height));
        dialog.setLocationRelativeTo(owner);dialog.setVisible(true);
        view.connect();view.question.requestFocusInWindow();
    }
    private static final String[] FORMATS={"Merge","Review","Debate","Route","Triumvirate","Magi"};
    private static final String[] EXPLAIN={
        "Each seat answers independently. The chair combines the strongest ideas.",
        "The first seat writes a draft. The others critique it before the first seat revises.",
        "Seats compare their answers and revise them. The chair resolves disagreements.",
        "The chair selects the most useful perspective. That seat answers directly.",
        "The builder, reviewer and optimizer check a proposal, revise it and review changes.",
        "Three judges vote on a proposal. A critical concern requires a unanimous vote."
    };
    private static final class Model {
        final String id,name;
        Model(JsonObject m){id=str(m,"id","");name=str(m,"name","Local model");}
        public String toString(){return name;}
    }
    private final NativeClient client;
    final JPanel root=new JPanel(new BorderLayout(0,16));
    private final JPanel config=panel(new BorderLayout()),rows=panel(new BorderLayout());
    private final JComboBox<String> style=choice("Council style",FORMATS);
    private final JComboBox<String> length=choice("Response length",new String[]{"Short","Normal","Long"});
    private final JComboBox<Integer> rounds=choice("Rounds",new Integer[]{1,2,3});
    private final JComboBox<String> amend=choice("Revote",new String[]{"Amend once","One vote only"});
    private final JComboBox<Model> chair=choice("Chair model",new Model[0]);
    private final List<JComboBox<Model>> models=new ArrayList<>();
    private final List<JComboBox<String>> roles=new ArrayList<>();
    private final List<Model> catalog=new ArrayList<>();
    private final JLabel headline=label("Ask the Council",21,FG,true);
    private final JLabel progress=label("Ready",13,MINT,true);
    private final JTextArea question=text("What should the Council consider?",4);
    private final JTextArea explanation=plain("Style description",3,BG);
    private final JTextArea guidance=plain("Model guidance",3,BG);
    private final JTextArea status=plain("Council status",2,SIDE);
    private final JTextPane output=new JTextPane();
    private final JScrollPane reader=scroll(output,SIDE);
    private final JButton refresh=button("Refresh",false,this::connect);
    private final JButton add=button("+ Seat",false,this::addSeat),remove=button("Remove",false,this::removeSeat);
    private final JButton start=button("Run Council",true,this::start);
    private final JButton stop=button("Stop",false,this::cancel);
    private final JButton clear=button("Clear run",false,this::clear);
    private final JButton copy=button("Copy",false,this::copy);
    private final JButton answer=button("Answer",false,() -> select(true));
    private final JButton discussion=button("Discussion",false,() -> select(false));
    private final JProgressBar bar=new JProgressBar();
    private final Timer timer=new Timer(500,e -> poll());
    private JsonObject session=obj("status","idle");
    private boolean configuring,requesting,polling,showAnswer;
    private String current="",shown="";
    private int sequence;

    private static JTextArea plain(String name,int lines,Color background){
        JTextArea area=text(name,lines);area.setFont(font(14,false));area.setForeground(SOFT);
        area.setBackground(background);area.setEditable(false);area.setFocusable(false);return area;
    }
    CouncilWindow(String url){
        client=new NativeClient(url);
        root.setBorder(inset(18,22));root.setBackground(BG);
        JLabel brand=label("Council",24,FG,true);
        brand.setIcon(new ImageIcon(mark(38)));brand.setIconTextGap(12);
        root.add(line(brand,note("Local models   ·   Separate from your chats"),12),BorderLayout.NORTH);
        JPanel workspace=panel(new BorderLayout(20,0));
        root.add(workspace,BorderLayout.CENTER);
        JPanel left=panel(new BorderLayout(0,12));
        left.setPreferredSize(new Dimension(366,0));
        JScrollPane scroller=scroll(config,BG);left.add(scroller,BorderLayout.CENTER);
        JPanel controls=panel(new BorderLayout(8,0));
        controls.add(start);controls.add(stop,BorderLayout.EAST);
        left.add(controls,BorderLayout.SOUTH);
        workspace.add(left,BorderLayout.WEST);
        start.setIcon(glyph("spark",17,SIDE));start.setToolTipText("Run with Ctrl + Enter");
        stop.setIcon(glyph("stop",15,WARN));
        refresh.setIcon(glyph("refresh",13,MINT));
        copy.setIcon(glyph("copy",14,MINT));
        for(JButton b:new JButton[]{refresh,add,remove,clear,copy}){
            b.setFont(font(13,true));b.setBorder(inset(7,10));
        }
        JPanel right=surface(new BorderLayout(0,12),SIDE,16);
        right.add(line(headline,progress,8),BorderLayout.NORTH);
        output.setBackground(SIDE);output.setForeground(FG);output.setCaretColor(MINT);
        output.setEditable(false);output.setSelectionColor(SEL);output.setSelectedTextColor(FG);
        output.getAccessibleContext().setAccessibleName("Council response");
        ((DefaultCaret)output.getCaret()).setUpdatePolicy(DefaultCaret.NEVER_UPDATE);
        JPanel display=panel(new BorderLayout(0,12));
        display.add(line(row(4,discussion,answer),copy,8),BorderLayout.NORTH);
        display.add(reader);
        right.add(display,BorderLayout.CENTER);
        bar.setForeground(MINT);bar.setBackground(EDGE);bar.setBorderPainted(false);
        bar.setPreferredSize(new Dimension(80,5));
        right.add(stack(10,bar,line(scroll(status,SIDE),clear,8)),BorderLayout.SOUTH);
        workspace.add(right);
        style.addActionListener(e -> {if(!configuring)resetSeats();});
        key(question,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("control ENTER"),"Run Council",this::start);
        resetSeats();update();showSession();
    }
    private static JPanel pair(Component a,Component b){
        JPanel p=panel(new GridLayout(1,2,8,0));p.add(a);p.add(b);return p;
    }
    private static JPanel field(String name,JComponent component){
        JLabel title=label(name,13,SOFT,true);title.setLabelFor(component);
        return stack(5,title,component);
    }
    private String style(){return STYLES[style.getSelectedIndex()];}
    private void resetSeats(){
        roles.clear();models.clear();
        for(String role:defaults(style()))appendSeat(role,current);
        rebuild();
    }
    private void appendSeat(String role,String id){
        int seat=models.size()+1;
        JComboBox<Model> model=choice("Seat "+seat+" model",catalog.toArray(new Model[0]));
        model.setPreferredSize(new Dimension(150,36));selectModel(model,id);
        models.add(model);
        String[] titles=fixed(style())?new String[]{title(role)}:Arrays.stream(ROLES).map(CouncilPlan::title).toArray(String[]::new);
        JComboBox<String> roleChoice=choice("Seat "+seat+" perspective",titles);
        roleChoice.setSelectedItem(title(role));roleChoice.setPreferredSize(new Dimension(125,36));
        roles.add(roleChoice);
    }
    private static void selectModel(JComboBox<Model> box,String id){
        for(int i=0;i<box.getItemCount();i++)if(box.getItemAt(i).id.equals(id)){box.setSelectedIndex(i);return;}
    }
    private void addSeat(){
        if(models.size()<8 && !fixed(style())){appendSeat(ROLES[models.size()%ROLES.length],current);rebuild();}
    }
    private void removeSeat(){
        if(models.size()>1 && !fixed(style())){roles.remove(roles.size()-1);models.remove(models.size()-1);rebuild();}
    }
    private void rebuild(){
        String format=style();
        explanation.setText(EXPLAIN[style.getSelectedIndex()]);
        question.setBorder(inset(8,10));
        JScrollPane compose=scroll(question,PANEL);compose.setPreferredSize(new Dimension(270,111));
        List<Component> form=new ArrayList<>();
        form.add(field("Question",compose));form.add(pair(field("Style",style),field("Length",length)));
        form.add(explanation);
        if("debate".equals(format))form.add(line(note("Debate rounds"),rounds,10));
        if("triumvirate".equals(format))form.add(line(note("Review rounds per stage"),rounds,10));
        if("magi".equals(format))form.add(line(note("If the vote fails"),amend,10));
        form.add(line(label("Perspectives",16,FG,true),refresh,6));
        List<Component> lines=new ArrayList<>();
        for(int i=0;i<roles.size();i++){
            JPanel seat=panel(new BorderLayout(7,0));
            seat.add(roles.get(i),BorderLayout.WEST);seat.add(models.get(i));
            lines.add(seat);
        }
        rows.removeAll();rows.add(stack(6,lines.toArray(new Component[0])));form.add(rows);
        if(!fixed(format))form.add(pair(add,remove));
        if(usesChair(format))form.add(field("Chair",chair));
        guidance.setText(catalog.size()==0?"No local model found. Add a model in Oracle, then refresh.":
                catalog.size()==1?"One local model takes every role in turn. These perspectives share the same model.":
                "Seats run in order. Switching models can take time. The last model used stays loaded.");
        form.add(guidance);
        config.removeAll();config.add(stack(9,form.toArray(new Component[0])),BorderLayout.NORTH);
        config.setPreferredSize(new Dimension(1,config.getComponent(0).getPreferredSize().height));
        config.revalidate();config.repaint();update();
    }
    private static boolean running(JsonObject session){
        String state=str(session,"status","idle");return state.equals("running")||state.equals("cancelling");
    }
    private static String modelId(JComboBox<Model> box){
        Model selected=(Model)box.getSelectedItem();return selected==null?"":selected.id;
    }
    JsonObject settings(){
        JsonArray seats=new JsonArray();
        for(int i=0;i<models.size();i++)seats.add(obj("model",modelId(models.get(i)),
                "role",roles.get(i).getSelectedItem().toString().toLowerCase(Locale.ROOT)));
        return obj("question",question.getText().trim(),"style",style(),"length",LENGTHS[length.getSelectedIndex()],
                "chair",modelId(chair),"seats",seats,"rounds",rounds.getSelectedItem(),
                "fixRounds",rounds.getSelectedItem(),"deltaRounds",rounds.getSelectedItem(),"amend",amend.getSelectedIndex()==0);
    }
    private void connect(){
        if(requesting)return;
        requesting=true;update();info("Checking local models…");
        client.async(() -> new JsonObject[]{client.get("api/models").getAsJsonObject(),client.get("api/council").getAsJsonObject()},response -> {
            requesting=false;load(response[0],response[1]);
        },this::failure);
    }
    void load(JsonObject choices,JsonObject state){
        configuring=true;
        boolean first=catalog.isEmpty();
        JsonObject settings=first && state.has("seats")?state:settings();
        catalog.clear();chair.removeAllItems();
        current=str(choices,"current","");
        for(JsonElement m:choices.getAsJsonArray("models")){
            Model model=new Model(m.getAsJsonObject());catalog.add(model);chair.addItem(model);
        }
        selectModel(chair,str(settings,"chair",current));
        style.setSelectedIndex(Math.max(0,Arrays.asList(STYLES).indexOf(str(settings,"style","merge"))));
        length.setSelectedIndex(Math.max(0,Arrays.asList(LENGTHS).indexOf(str(settings,"length","short"))));
        rounds.setSelectedItem(num(settings,"triumvirate".equals(style())?"fixRounds":"rounds",1));
        amend.setSelectedIndex(bool(settings,"amend",true)?0:1);
        if(first && question.getText().isEmpty())question.setText(str(settings,"question",""));
        models.clear();roles.clear();
        for(JsonElement e:settings.getAsJsonArray("seats")){
            JsonObject seat=e.getAsJsonObject();appendSeat(str(seat,"role","analyst"),str(seat,"model",current));
        }
        configuring=false;rebuild();apply(state);
    }
    private void start(){
        if(!start.isEnabled())return;
        JsonObject input=settings();
        if(str(input,"question","").isEmpty()){error("Enter a question first.");question.requestFocusInWindow();return;}
        requesting=true;sequence++;update();info("Starting Council…");
        client.async(() -> client.post("api/council",input),response -> {
            requesting=false;showAnswer=false;shown="";apply(response);
        },this::failure);
    }
    private void cancel(){command("cancel");}
    private void clear(){command("clear");}
    private void command(String action){
        String id=str(session,"id","");
        if(requesting || !id.matches("[0-9a-f]{16}"))return;
        sequence++;requesting=true;update();
        client.async(() -> client.post("api/council/"+id+"/"+action,obj()),response -> {
            requesting=false;apply(response);
        },this::failure);
    }
    private void poll(){
        if(polling||requesting||!running(session))return;
        int stamp=sequence;polling=true;
        client.async(() -> client.get("api/council").getAsJsonObject(),state -> {
            polling=false;if(stamp==sequence)apply(state);
        },msg -> {polling=false;if(stamp==sequence)error(msg+" Retrying…");});
    }
    private void failure(String message){
        requesting=false;update();error(message);
    }
    private void info(String text){status.setText(text);status.setCaretPosition(0);status.setForeground(SOFT);}
    private void error(String message){info(message);status.setForeground(WARN);}
    void apply(JsonObject response){
        boolean change=!str(response,"id","").equals(str(session,"id",""));
        boolean finished=running(session)&&!running(response);
        session=response;
        if(change||finished)showAnswer=!str(response,"answer","").isEmpty();
        if(running(session))timer.start();else timer.stop();
        update();showSession();
        if("failed".equals(str(session,"status","")))error(str(session,"message","Try a different model."));
        else info(str(session,"message","Ctrl + Enter to start. Only the current run is kept in memory."));
    }
    private void update(){
        boolean active=running(session),enabled=!active&&!requesting;
        question.setEditable(enabled);
        for(JComponent c:new JComponent[]{style,length,rounds,amend,chair,refresh})c.setEnabled(enabled);
        for(JComboBox<String> role:roles)role.setEnabled(enabled && !fixed(style()));
        for(JComboBox<Model> model:models)model.setEnabled(enabled);
        add.setEnabled(enabled&&roles.size()<8);remove.setEnabled(enabled&&roles.size()>1);
        start.setEnabled(enabled&&!catalog.isEmpty());stop.setVisible(active);
        stop.setEnabled(!requesting&&"running".equals(str(session,"status","")));
        clear.setEnabled(enabled&&session.has("id"));
        boolean hasAnswer=!str(session,"answer","").isEmpty();
        answer.setEnabled(hasAnswer);if(!hasAnswer)showAnswer=false;
        answer.setSelected(showAnswer);discussion.setSelected(!showAnswer);
        copy.setEnabled(session.has("id"));
        int count=ChatsHistory.items(session,"turns").size();
        int total=num(session,"maxTurns",1);
        bar.setMaximum(total);bar.setValue(hasAnswer?total:Math.max(0,count-(active?1:0)));
        String state=str(session,"status","idle");
        headline.setText("idle".equals(state)?"Ask the Council":title(str(session,"style","merge")));
        progress.setText(active?"Turn "+Math.max(1,count)+"  ·  "+num(session,"durationMs",0)/1000+" s":title(state));
        progress.setForeground("failed".equals(state)?WARN:MINT);
        root.revalidate();root.repaint();
    }
    private void select(boolean selected){
        if(showAnswer==selected)return;
        showAnswer=selected;shown="";update();showSession();
    }
    private void showSession(){
        String key=showAnswer+":"+session.toString();
        if(key.equals(shown))return;
        String selected=output.getSelectedText();
        if(selected!=null && !shown.isEmpty() && running(session))return;
        boolean reset=shown.isEmpty();shown=key;
        JScrollBar scroll=reader.getVerticalScrollBar();
        int previous=scroll.getValue();
        boolean bottom=previous+scroll.getVisibleAmount()>=scroll.getMaximum()-50;
        StyledDocument doc=new DefaultStyledDocument();
        if(!session.has("id")){
            write(doc,"One question, several perspectives\n\n",FG,19,true);
            write(doc,"Choose a style and assign a local model to each seat. One model can take every role.\n\n",SOFT,16,false);
            write(doc,"Merge",MINT,15,true);write(doc," compares ideas.\n",FG,15,false);
            write(doc,"Review",MINT,15,true);write(doc," checks a draft before revising it.\n",FG,15,false);
            write(doc,"Debate",MINT,15,true);write(doc," lets each seat challenge the others.\n\n",FG,15,false);
            write(doc,"The Council sees only your question and its own contributions. It cannot run tools or take actions.",SOFT,14,false);
        }else{
            write(doc,str(session,"question","")+"\n\n",SOFT,15,false);
            String notice=str(session,"notice","");
            if(!notice.isEmpty())write(doc,notice+"\n\n",WARN,14,false);
            if(showAnswer)write(doc,str(session,"answer",""),FG,17,false);
            else{
                int n=0;
                for(JsonElement e:ChatsHistory.items(session,"turns")){
                    JsonObject t=e.getAsJsonObject();
                    write(doc,(++n)+"   "+str(t,"phase","")+"  ·  "+str(t,"name","")+"\n",MINT,15,true);
                    write(doc,str(t,"modelName","")+"  ·  "+str(t,"state","")+
                            (bool(t,"abridged",false)?"  ·  Shortened notes":"")+"\n",SOFT,13,false);
                    String body=str(t,"text","");
                    write(doc,(body.isEmpty()?"…":body)+"\n\n",FG,16,false);
                }
                if(n==0)write(doc,"Preparing the first contribution…",SOFT,15,false);
            }
        }
        output.setDocument(doc);
        EventQueue.invokeLater(() -> {
            if(output.getDocument()==doc)scroll.setValue(showAnswer||reset?0:bottom?scroll.getMaximum():previous);
        });
    }
    private static void write(StyledDocument doc,String text,Color color,int size,boolean bold){
        SimpleAttributeSet style=new SimpleAttributeSet();
        Font face=forText(font(size,bold),text);
        StyleConstants.setFontFamily(style,face.getFamily());StyleConstants.setBold(style,face.isBold());
        StyleConstants.setFontSize(style,size);StyleConstants.setForeground(style,color);
        try{doc.insertString(doc.getLength(),text,style);}catch(BadLocationException impossible){throw new AssertionError(impossible);}
    }
    private void copy(){
        String value=showAnswer?str(session,"answer",""):output.getText();
        try{
            Toolkit.getDefaultToolkit().getSystemClipboard().setContents(new StringSelection(value),null);
            info(showAnswer?"Answer copied.":"Discussion copied.");
        }catch(IllegalStateException|SecurityException e){error("The clipboard is busy. Select text and use Ctrl + C.");}
    }
    @Override public void close(){timer.stop();client.close();}
}
