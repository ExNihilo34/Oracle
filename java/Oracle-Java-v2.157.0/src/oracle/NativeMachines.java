package oracle;

import com.google.gson.*;
import java.awt.*;
import java.awt.event.*;
import java.util.*;
import javax.swing.*;
import static oracle.NativeTheme.*;
import static oracle.Util.*;

/** Uses only Oracle's own loopback API. Pairing and lending remain in the original Oracle. */
final class NativeMachines extends JPanel {
    private static final String[] MODES={"off","same","any"}, POOLS={"off","auto","all"};
    private static final String GUIDE="Use original Oracle → Settings → Machines to pair a Mac or PC. "
            +"Keep lending enabled on the helper. Refresh here.";
    private static final String NOTICE="Remote models may see your conversation and attached images.\n"
            +"Pooled machines receive model layers and computation data.\n"
            +"A helper may fetch a matching engine. Use only machines you trust.";
    private final NativeClient client;
    private final Runnable changed;
    private final JLabel active=note(" "),engine=note(" "),summary=note(" "),hint=note(" ");
    private final JTextArea message=explanation(2);
    private final JPanel rows=panel(new GridLayout(0,1,0,7));
    private final JScrollPane list;
    final JCheckBox enabled=new JCheckBox("Borrow from paired machines");
    final JComboBox<String> mode=choice("When this PC is busy",new String[]{"Off","Same model","Any ready model"});
    final JComboBox<String> pool=choice("Pool memory",new String[]{"Off","Auto · only if needed","All eligible"});
    final JButton refresh=button("Refresh",false,()->load(true)),apply=button("Apply",true,this::save);
    private final JButton close=button("Close",false,this::dismiss);
    final Map<String,JCheckBox> choices=new LinkedHashMap<>();
    private JsonObject original;
    private boolean busy,saving,closed,rpc;
    private String info="";
    interface Confirmation { boolean ask(String question,String action); }
    Confirmation confirm=(question,action)->JOptionPane.showOptionDialog(this,question,"Machines",
            JOptionPane.DEFAULT_OPTION,JOptionPane.WARNING_MESSAGE,null,new String[]{"Cancel",action},"Cancel")==1;

    static void open(NativeClient client,JComponent anchor,Runnable changed){
        if(!EventQueue.isDispatchThread()){EventQueue.invokeLater(()->open(client,anchor,changed));return;}
        NativeMachines view=new NativeMachines(client,changed);
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(anchor),"Machines",Dialog.ModalityType.APPLICATION_MODAL);
        dialog.setDefaultCloseOperation(WindowConstants.DO_NOTHING_ON_CLOSE);
        dialog.addWindowListener(new WindowAdapter(){
            @Override public void windowClosing(WindowEvent e){view.dismiss();}
        });
        dialog.setContentPane(view);dialog.pack();
        dialog.setMinimumSize(new Dimension(520,516));
        dialog.setLocationRelativeTo(anchor);
        view.load(false);
        try{dialog.setVisible(true);}finally{view.closed=true;dialog.dispose();}
    }

    NativeMachines(NativeClient client,Runnable changed){
        super(new BorderLayout(0,12));
        this.client=client;this.changed=changed;
        setBorder(inset(18,21));setBackground(BG);
        getAccessibleContext().setAccessibleName("Machines");
        JLabel title=label("Machines",25,FG,true);title.setFont(NativeTheme.display(25,true));
        title.setIcon(glyph("cpu",24,MINT));title.setIconTextGap(11);
        refresh.setIcon(glyph("refresh",16,MINT));
        refresh.setToolTipText("Check paired helpers again  (F5)");
        NativeWorkspace.toggle(enabled);enabled.setFont(font(16,true));
        enabled.getAccessibleContext().setAccessibleDescription("Allow this PC to use the checked helpers after you apply changes.");
        engine.setFont(terminal(13,false));
        JPanel settings=surface(new BorderLayout(0,9),SIDE,14);
        settings.add(line(enabled,engine,8),BorderLayout.NORTH);
        JPanel routing=panel(new GridLayout(1,2,14,0));
        mode.setPreferredSize(new Dimension(180,35));pool.setPreferredSize(new Dimension(180,35));
        routing.add(field("When this PC is busy",mode));routing.add(field("Pool memory",pool));
        mode.getAccessibleContext().setAccessibleDescription("Off leaves routing manual. Otherwise a helper can answer when this PC is busy.");
        pool.getAccessibleContext().setAccessibleDescription("Auto adds memory only if needed. All eligible uses every available selected helper.");
        settings.add(routing);settings.add(hint,BorderLayout.SOUTH);
        enabled.addActionListener(e->controls());mode.addActionListener(e->controls());pool.addActionListener(e->controls());
        summary.setFont(terminal(14,false));summary.setForeground(MINT);
        active.setHorizontalAlignment(SwingConstants.RIGHT);
        JPanel top=panel(new BorderLayout(0,12));
        top.add(line(title,refresh,8),BorderLayout.NORTH);top.add(settings);
        JPanel section=line(active,summary,16);
        section.add(label("Helpers",16,FG,true),BorderLayout.WEST);
        top.add(section,BorderLayout.SOUTH);
        add(top,BorderLayout.NORTH);

        JPanel holder=new JPanel(new BorderLayout()){
            @Override public Dimension getPreferredSize(){return new Dimension(1,rows.getPreferredSize().height);}
        };
        holder.setOpaque(false);holder.add(rows,BorderLayout.NORTH);
        list=scroll(holder,BG);
        list.getAccessibleContext().setAccessibleName("Paired helpers");
        list.setPreferredSize(new Dimension(598,190));
        list.setViewportBorder(BorderFactory.createEmptyBorder(0,0,0,6));
        list.getVerticalScrollBar().setUnitIncrement(28);
        add(list);
        JTextArea help=explanation(2);help.setText(GUIDE);
        help.getAccessibleContext().setAccessibleName("Pairing instructions");
        message.getAccessibleContext().setAccessibleName("Machine status");
        JPanel footer=panel(new BorderLayout(0,8));
        footer.add(help,BorderLayout.NORTH);
        footer.add(scroll(message,BG));
        footer.add(line(note("Ctrl+Enter to apply"),row(7,close,apply),10),BorderLayout.SOUTH);
        add(footer,BorderLayout.SOUTH);
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("ESCAPE"),"Close",this::dismiss);
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("F5"),"Refresh",()->refresh.doClick(0));
        key(this,WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("control ENTER"),"Apply",()->apply.doClick(0));
        controls();status("Reading machine settings…",false);
    }

    @Override public void paint(Graphics graphics){
        Graphics2D g=smooth(graphics);
        try{super.paint(g);}finally{g.dispose();}
    }
    private static JTextArea explanation(int lines){
        JTextArea area=text("",lines);
        area.setEditable(false);area.setOpaque(false);area.setBorder(null);area.setForeground(SOFT);
        inputFont(area,font(13,false));return area;
    }
    private static JPanel field(String text,JComboBox<?> box){
        JLabel title=note(text);title.setLabelFor(box);
        JPanel field=panel(new BorderLayout(0,4));field.add(title,BorderLayout.NORTH);field.add(box);return field;
    }
    private static String safe(String text){
        if(Chats.CREDENTIAL.matcher(text).find())return "";
        return NativeClient.compact(text,250);
    }
    private static boolean flag(JsonObject data,String key){
        if(!data.has(key) || !data.get(key).isJsonPrimitive() || !data.getAsJsonPrimitive(key).isBoolean())
            throw malformed();
        return data.get(key).getAsBoolean();
    }
    private static Problem malformed(){return new Problem(502,"Could not verify the machine list. Refresh before making changes.");}
    static JsonObject checked(JsonObject data){
        if(num(data,"version",-1)<0 || !Arrays.asList(MODES).contains(str(data,"mode","")) ||
                !Arrays.asList(POOLS).contains(str(data,"pool","")) || !data.has("helpers") ||
                !data.get("helpers").isJsonArray() || data.getAsJsonArray("helpers").size()>256)throw malformed();
        flag(data,"enabled");flag(data,"rpcSupported");
        Set<String> ids=new HashSet<>();
        for(JsonElement entry:data.getAsJsonArray("helpers")){
            if(!entry.isJsonObject())throw malformed();
            JsonObject helper=entry.getAsJsonObject();
            String id=str(helper,"id","");
            if(id.trim().isEmpty() || id.length()>512 || !ids.add(id))throw malformed();
            flag(helper,"enabled");
        }
        return data;
    }

    private void addHelper(JsonObject helper){
        String name=safe(str(helper,"name",""));
        if(name.isEmpty())name="Helper "+(choices.size()+1);
        JCheckBox choice=new JCheckBox();
        choice.putClientProperty("html.disable",Boolean.TRUE);
        choice.setText(name);choice.setSelected(bool(helper,"enabled",false));
        choice.setOpaque(false);choice.setForeground(FG);choice.setFont(forText(font(15,true),name));
        choice.setBorder(null);choice.setIconTextGap(10);choice.setCursor(Cursor.getPredefinedCursor(Cursor.HAND_CURSOR));
        choices.put(str(helper,"id",""),choice);
        boolean online=bool(helper,"online",false),used=bool(helper,"busy",false),ready=bool(helper,"ready",false);
        String state=used?"In use":!online?"Offline":ready?"Ready":"Online";
        JLabel badge=label(state,14,used?WARN:online?MINT:SOFT,true);
        badge.setIcon(glyph(used?"cpu":!online?"devices":ready?"check":"monitor",15,badge.getForeground()));
        int count=Math.max(0,num(helper,"models",0));
        long bytes=0;
        JsonElement memory=helper.get("memoryBytes");
        if(memory!=null && memory.isJsonPrimitive() && memory.getAsJsonPrimitive().isNumber())bytes=memory.getAsLong();
        String details=(bytes>0?String.format(Locale.ROOT,"%.1f GiB memory   ·   ",bytes/1073741824d):"")
                +count+(count==1?" model":" models")+(bool(helper,"router",false)?"   ·   Router":"");
        String note=safe(str(helper,"message",""));
        if(!note.isEmpty())details+="   ·   "+note;
        JLabel description=note(details);description.setBorder(BorderFactory.createEmptyBorder(0,24,0,0));
        choice.getAccessibleContext().setAccessibleDescription(state+". "+details);
        JPanel card=surface(new BorderLayout(0,3),PANEL,9);
        card.add(line(choice,badge,8),BorderLayout.NORTH);card.add(description);
        choice.addActionListener(e->controls());
        choice.addFocusListener(new FocusAdapter(){
            @Override public void focusGained(FocusEvent e){rows.scrollRectToVisible(card.getBounds());}
        });
        rows.add(card);
    }
    private void showState(JsonObject data){
        busy=true;
        rows.removeAll();choices.clear();
        rpc=bool(data,"rpcSupported",false);
        enabled.setSelected(bool(data,"enabled",false));
        mode.setSelectedIndex(Arrays.asList(MODES).indexOf(str(data,"mode","")));
        pool.setSelectedIndex(Arrays.asList(POOLS).indexOf(str(data,"pool","")));
        String tag=safe(str(data,"tag",""));
        engine.setText(tag.matches("[a-zA-Z0-9._-]{1,24}")?"Engine "+tag:"");
        for(JsonElement helper:data.getAsJsonArray("helpers"))addHelper(helper.getAsJsonObject());
        if(choices.isEmpty()){
            JPanel empty=surface(new BorderLayout(0,5),PANEL,14);
            empty.add(label("No paired helpers yet",16,FG,true),BorderLayout.NORTH);
            empty.add(note("Borrow models or add memory from a trusted computer."));
            rows.add(empty);
        }
        StringJoiner names=new StringJoiner(", ");
        if(data.has("active") && data.get("active").isJsonArray())for(JsonElement label:data.getAsJsonArray("active"))
            if(label.isJsonPrimitive() && label.getAsJsonPrimitive().isString())names.add(safe(label.getAsString()));
        active.setText(names.length()>0?"Using "+names:"");
        original=payload(num(data,"version",-1));
        info=safe(str(data,"message",""));
        busy=false;controls();
        rows.revalidate();rows.repaint();list.getViewport().setViewPosition(new Point());
        status(info.isEmpty()?"Choose the machines this PC can use.":info,false);
    }
    private JsonObject payload(int version){
        JsonArray disabled=new JsonArray();
        for(Map.Entry<String,JCheckBox> row:choices.entrySet())if(!row.getValue().isSelected())disabled.add(row.getKey());
        return obj("version",version,"enabled",enabled.isSelected(),"mode",MODES[mode.getSelectedIndex()],
                "pool",POOLS[pool.getSelectedIndex()],"disabled",disabled);
    }
    private boolean modified(){return original!=null && !payload(num(original,"version",-1)).equals(original);}
    private void controls(){
        boolean edit=!closed && !busy && original!=null;
        enabled.setEnabled(edit);
        mode.setEnabled(edit && enabled.isSelected());pool.setEnabled(mode.isEnabled() && rpc);
        refresh.setEnabled(!closed && !busy);apply.setEnabled(edit && modified());close.setEnabled(!saving);
        int selected=0;
        for(JCheckBox choice:choices.values()){
            choice.setEnabled(edit);
            if(choice.isSelected())selected++;
        }
        summary.setText(selected+" / "+choices.size()+" selected");
        hint.setText(original==null?" ":!rpc?"This engine can use helper models but cannot pool memory.":
                !enabled.isSelected()?"Turn on borrowing to use helper models in chat.":
                "You can choose a helper model in chat even with both options off.");
    }
    private void status(String text,boolean warning){
        message.setText(text);message.setCaretPosition(0);message.setForeground(warning?WARN:MINT);
    }
    private void dismiss(){
        if(saving || (modified() && !confirm.ask("Discard these machine changes?","Discard")))return;
        closed=true;Window w=SwingUtilities.getWindowAncestor(this);if(w instanceof JDialog)w.dispose();
    }
    void load(boolean probe){
        if(closed || busy || (modified() && !confirm.ask("Refreshing will discard unsaved changes.","Refresh")))return;
        busy=true;controls();status(probe?"Checking paired helpers…":"Reading machine settings…",false);
        client.async(()->checked(probe?client.post("api/machines/refresh",obj()):client.get("api/machines").getAsJsonObject()),
                data->{if(closed)return;showState(data);if(probe)changed.run();},this::failed);
    }
    private void save(){
        if(closed || busy || !modified())return;
        int version=num(original,"version",-1);
        JsonObject request=payload(version);
        boolean broader=!bool(original,"enabled",false)
                || mode.getSelectedIndex()>Arrays.asList(MODES).indexOf(str(original,"mode",""))
                || pool.getSelectedIndex()>Arrays.asList(POOLS).indexOf(str(original,"pool",""));
        for(JsonElement id:original.getAsJsonArray("disabled"))if(!request.getAsJsonArray("disabled").contains(id))broader=true;
        if(enabled.isSelected() && broader && !confirm.ask(NOTICE,"Allow borrowing"))return;
        saving=busy=true;controls();status("Applying machine settings…",false);
        client.async(()->{
            JsonObject reply=checked(client.put("api/machines",request));
            if(num(reply,"version",-1)!=version+1)throw malformed();
            return reply;
        },data->{
            if(closed)return;
            saving=false;showState(data);
            status(info.isEmpty()?"Machine settings saved.":"Saved. "+info,false);
            changed.run();
        },this::failed);
    }
    private void failed(String error){
        if(closed)return;
        busy=saving=false;controls();status("Refresh to check the latest settings. "+safe(error),true);
    }
}
