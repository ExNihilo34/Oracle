package oracle;
import java.awt.*;
import java.util.function.Consumer;
import javax.swing.*;
import com.google.gson.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
import static oracle.Util.*;

final class NativeProjects {
    private NativeProjects(){}
    static JsonArray conversations(JsonArray rows,String id){
        JsonArray result=new JsonArray();
        for(JsonElement item:rows){
            JsonObject row=item.getAsJsonObject();
            if(!id.isEmpty() && id.equals(value(row,"projectId")))result.add(obj("chatId",value(row,"id"),
                    "title",str(row,"title","New chat"),"snippet",value(row,"preview")));
        }
        return result;
    }
    static String[] labels(JsonArray projects){
        String[] names=new String[projects.size()];
        for(int i=0;i<names.length;i++){
            JsonObject p=projects.get(i).getAsJsonObject();
            names[i]=(i+1)+".   "+compact(value(p,"name"),40)+"    ·    "+num(p,"chats",0)+" chats    ·    "+num(p,"files",0)+" files";
        }
        return names;
    }
    static boolean matches(JsonObject project,String[] terms){
        return NativeFind.matches(NativeFind.normalized(value(project,"name")+" "+value(project,"description")),terms);
    }
    static final class Picker extends JPanel {
        final JList<JsonObject> list=new JList<>();
        final JTextField filter=new JTextField();
        final JLabel count=note("");
        final JButton pinned=button("Pinned",false,this::togglePinned);
        final JButton edit=button("Edit",false,()->finish(4));
        final JButton create=button("New project",false,()->finish(3));
        final JButton start=button("New chat",true,()->finish(0));
        final JButton chats=button("Browse chats",false,()->finish(1));
        final JButton library=button("Library",false,()->finish(2));
        private final JsonArray projects;
        private final Runnable close;
        int result=-1;
        Picker(JsonArray projects,Runnable close){
            super(new BorderLayout(0,14));this.projects=projects;this.close=close;
            setBackground(BG);setBorder(inset(20,22));
            JLabel title=label("Projects",24,FG,true);title.setFont(display(24,true));
            create.setIcon(glyph("plus",16,FG));
            JPanel search=surface(new BorderLayout(9,0),PANEL,8);
            JLabel icon=note("");icon.setIcon(glyph("search",17,SOFT));search.add(icon,BorderLayout.WEST);
            inputFont(filter,font(15,false));filter.setOpaque(false);filter.setBorder(inset(3,1));
            filter.setCaretColor(MINT);filter.setForeground(FG);filter.setSelectionColor(SEL);filter.setSelectedTextColor(FG);
            filter.getAccessibleContext().setAccessibleName("Find a project");filter.setToolTipText("Find a project by name or description");
            pinned.setIcon(glyph("pin",14,INK));pinned.setIconTextGap(6);pinned.setFont(font(13,false));pinned.setBorder(inset(5,7));
            pinned.setToolTipText("Show only pinned projects");
            search.add(filter);search.add(row(8,count,pinned),BorderLayout.EAST);
            add(stack(10,line(title,row(7,edit,create),10),note("Project chats use your files and skip public web search."),search),BorderLayout.NORTH);
            list.setBackground(BG);list.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
            list.setFixedCellHeight(60);list.getAccessibleContext().setAccessibleName("Local projects");
            list.setCellRenderer((box,project,index,selected,focus)->{
                String name=value(project,"name");
                int threads=num(project,"chats",0),files=num(project,"files",0);
                String detail=threads+(threads==1?" chat":" chats")+"   ·   "+files+(files==1?" file":" files");
                String description=value(project,"description").replaceAll("\\s+"," ").trim();
                if(!description.isEmpty())detail+="   ·   "+description;
                JPanel card=new JPanel(new BorderLayout(12,0)){
                    public void paint(Graphics g){doLayout();for(Component c:getComponents())if(c instanceof Container)((Container)c).doLayout();super.paint(g);}
                };
                card.setBackground(selected?SEL:BG);card.setBorder(inset(7,11));
                JLabel folder=note("");folder.setIcon(glyph(bool(project,"starred",false)?"pin":"folder",18,selected?MINT:SOFT));
                JPanel text=panel(new GridLayout(2,1));text.add(label(name,15,selected?MINT:FG,selected));text.add(note(detail));
                card.add(folder,BorderLayout.WEST);card.add(text);card.getAccessibleContext().setAccessibleName(name+", "+detail);
                return card;
            });
            list.addListSelectionListener(e->{
                boolean valid=list.getSelectedValue()!=null;
                edit.setEnabled(valid);start.setEnabled(valid);library.setEnabled(valid);chats.setEnabled(valid && num(list.getSelectedValue(),"chats",0)>0);
            });
            list.addMouseListener(new java.awt.event.MouseAdapter(){
                public void mouseClicked(java.awt.event.MouseEvent event){
                    int n=list.locationToIndex(event.getPoint());
                    if(n>=0 && event.getClickCount()==2 && SwingUtilities.isLeftMouseButton(event) &&
                       list.getCellBounds(n,n).contains(event.getPoint()))finish(2);
                }
            });
            add(scroll(list,BG));
            key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel",()->finish(-1));
            key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("F2"),"Edit project",()->finish(4));
            key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control ENTER"),"New chat",()->finish(0));
            edit.setToolTipText("Edit project details  (F2)");start.setToolTipText("Start a chat in this project  (Ctrl+Enter)");
            key(list,WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Library",()->finish(2));
            filter.addActionListener(e->finish(2));
            for(int step:new int[]{-1,1}){
                String arrow=step<0?"UP":"DOWN";
                key(filter,WHEN_FOCUSED,KeyStroke.getKeyStroke(arrow),arrow,()->{
                    int i=list.getSelectedIndex()+step;
                    if(i>=0 && i<list.getModel().getSize()){list.setSelectedIndex(i);list.ensureIndexIsVisible(i);}
                });
            }
            filter.getDocument().addDocumentListener(new javax.swing.event.DocumentListener(){
                public void insertUpdate(javax.swing.event.DocumentEvent e){update();}
                public void removeUpdate(javax.swing.event.DocumentEvent e){update();}
                public void changedUpdate(javax.swing.event.DocumentEvent e){}
            });
            JButton cancel=button("Cancel",false,()->finish(-1));
            add(line(row(1,cancel),row(4,library,chats,start),5),BorderLayout.SOUTH);
            update();
        }
        private void togglePinned(){
            pinned.setSelected(!pinned.isSelected());pinned.setToolTipText(pinned.isSelected()?"Show all projects":"Show only pinned projects");
            update();filter.requestFocusInWindow();
        }
        private void update(){
            String[] phrase=NativeFind.normalized(filter.getText().trim()).split("\\s+");
            DefaultListModel<JsonObject> rows=new DefaultListModel<>();
            for(JsonElement e:projects)if((!pinned.isSelected() || bool(e.getAsJsonObject(),"starred",false)) && matches(e.getAsJsonObject(),phrase))
                rows.addElement(e.getAsJsonObject());
            list.setModel(rows);
            if(rows.isEmpty()){edit.setEnabled(false);library.setEnabled(false);chats.setEnabled(false);start.setEnabled(false);}
            else{list.setSelectedIndex(0);list.ensureIndexIsVisible(0);}
            count.setText(projects.isEmpty()?"Create your first project":rows.isEmpty()?"No matches":rows.size()+" of "+projects.size());
            filter.getAccessibleContext().setAccessibleDescription(count.getText());
        }
        private void finish(int option){
            if(option>=0 && option!=3 && list.getSelectedValue()==null)return;
            result=option;close.run();
        }
    }
    static void open(Component parent,NativeClient client,Consumer<String> select,java.util.function.BiConsumer<String,String> library,Consumer<String> error){
        open(parent,client,select,library,error,"");
    }
    private static void open(Component parent,NativeClient client,Consumer<String> select,java.util.function.BiConsumer<String,String> library,Consumer<String> error,String preferred){
        client.async(()->client.get("api/projects").getAsJsonArray(),projects->{
            JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(parent),"Projects",Dialog.ModalityType.APPLICATION_MODAL);
            Picker view=new Picker(projects,dialog::dispose);
            if(!preferred.isEmpty())for(int i=0;i<projects.size();i++)if(preferred.equals(value(projects.get(i).getAsJsonObject(),"id"))){
                view.list.setSelectedIndex(i);int row=i;EventQueue.invokeLater(()->view.list.ensureIndexIsVisible(row));break;
            }
            dialog.setContentPane(view);dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
            dialog.setMinimumSize(new Dimension(523,389));dialog.setSize(598,505);dialog.setLocationRelativeTo(parent);
            EventQueue.invokeLater(()->view.filter.requestFocusInWindow());dialog.setVisible(true);
            int option=view.result;
            if(option<0)return;
            if(option==3 || option==4){
                JsonObject current=view.list.getSelectedValue();
                String id=NativeProjectDetails.open(parent,client,option==3?new JsonObject():current);
                open(parent,client,select,library,error,id.isEmpty() && current!=null?value(current,"id"):id);
                return;
            }
            JsonObject active=view.list.getSelectedValue();
            String project=value(active,"id");
            if(option==2){library.accept(project,value(active,"name"));return;}
            if(option==0){
                client.async(()->chatId(client.post("api/chats",obj("projectId",project))),select,error);return;
            }
            client.async(()->conversations(client.get("api/chats").getAsJsonArray(),project),chats->{
                if(chats.isEmpty()){JOptionPane.showMessageDialog(parent,"There are no chats in this project yet.");return;}
                JsonObject selected=NativeFind.pick(parent,chats,"Project chats","Select a saved conversation from this project.");
                if(selected!=null)select.accept(value(selected,"chatId"));
            },error);
        },error);
    }
}
