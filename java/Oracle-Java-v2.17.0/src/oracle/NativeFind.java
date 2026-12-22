package oracle;
import com.google.gson.*;
import javax.swing.*;
import java.awt.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.*;
final class NativeFind {
    private NativeFind(){}
    static JList<JsonObject> results(JsonArray hits){
        DefaultListModel<JsonObject> rows=new DefaultListModel<>();
        for(JsonElement item:hits)rows.addElement(item.getAsJsonObject());
        JList<JsonObject> list=new JList<>(rows);
        list.setBackground(BG);list.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        list.setFixedCellHeight(64);list.setFixedCellWidth(545);
        list.getAccessibleContext().setAccessibleName("Matching saved conversations");
        list.setCellRenderer((l,item,i,selected,focus)->{
            JPanel row=new JPanel(new GridLayout(2,1));row.setBorder(inset(7,12));row.setBackground(selected?SEL:SIDE);
            String title=compact(value(item,"title"),70);
            row.add(label(title.isEmpty()?"New chat":title,15,selected?MINT:FG,true));
            row.add(note(compact(value(item,"snippet"),120)));
            return row;
        });
        if(!rows.isEmpty())list.setSelectedIndex(0);
        return list;
    }
    static JsonObject pick(Component parent,JsonArray hits){
        return pick(parent,hits,"Search saved messages","Choose a conversation. Results show the closest match in each chat.");
    }
    static JsonObject pick(Component parent,JsonArray hits,String title,String hint){
        JList<JsonObject> list=results(hits);
        JScrollPane pane=scroll(list,BG);
        pane.setPreferredSize(new Dimension(558,Math.min(hits.size(),6)*64));
        JPanel view=stack(10,note(hint),pane);
        int answer=JOptionPane.showOptionDialog(parent,view,title,JOptionPane.OK_CANCEL_OPTION,
                JOptionPane.PLAIN_MESSAGE,null,new Object[]{"Open chat","Cancel"},"Open chat");
        return answer==0?list.getSelectedValue():null;
    }
}
