package oracle;

import java.awt.*;
import java.util.ArrayList;
import java.util.List;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** Small Markdown tables as inert, selectable cells. Oversized or ambiguous blocks stay readable as text. */
final class NativeTable extends JPanel {
    private final JTextArea[][] cells;
    private final String[][] data;
    final int after;
    private boolean stacked;
    private int delta;
    private NativeTable(List<String[]> rows,int next){
        super(null);setBackground(EDGE);
        after=next;data=rows.toArray(new String[rows.size()][]);
        cells=new JTextArea[data.length][data[0].length];
        getAccessibleContext().setAccessibleName("Reply table, "+(data.length-1)+" rows, "+data[0].length+" columns");
        for(int i=0;i<data.length;i++)for(int j=0;j<data[i].length;j++){
            JTextArea item=cells[i][j]=text(i==0?"Column "+(j+1):"Row "+i+", "+data[0][j],0);
            item.setEditable(false);item.setText(data[i][j]);item.setBorder(inset(8,10));
            item.setBackground(i==0?SIDE:(i%2==0?BG:PANEL));item.setCaretPosition(0);
            add(item);
        }
        zoom(0);
    }
    static NativeTable parse(String[] lines,int header){
        if(header<0 || header+2>=lines.length || lines[header+1].indexOf('-')<0 ||
                lines[header+1].indexOf('|')<0)return null;
        String[] titles=split(lines[header]),rule=split(lines[header+1]);
        if(rule.length<2 || rule.length>6 || titles.length!=rule.length)return null;
        for(int c=0;c<rule.length;c++)if(titles[c].isEmpty() || !rule[c].matches(":?-{3,}:?"))return null;
        List<String[]> rows=new ArrayList<>();rows.add(titles);
        int n=header+2;
        for(;n<lines.length && lines[n].contains("|");n++){
            if(rows.size()*rule.length>72 || rows.size()>24)return null;
            String[] values=split(lines[n]);if(values.length!=rule.length)return null;
            rows.add(values);
        }
        return rows.size()<2?null:new NativeTable(rows,n);
    }
    static String[] split(String line){
        String s=line.trim();if(s.length()>1500)return new String[0];
        if(s.startsWith("|"))s=s.substring(1);
        if(s.endsWith("|") && !s.endsWith("\\|"))s=s.substring(0,s.length()-1);
        List<String> result=new ArrayList<>();StringBuilder cell=new StringBuilder();
        for(int i=0;i<s.length();i++){
            char ch=s.charAt(i);
            if(ch=='\\' && i+1<s.length() && s.charAt(i+1)=='|'){cell.append('|');i++;}
            else if(ch=='|'){result.add(cell.toString().trim());cell.setLength(0);}
            else cell.append(ch);
            if(cell.length()>450 || result.size()>6)return new String[0];
        }
        result.add(cell.toString().trim());return result.toArray(new String[result.size()]);
    }
    void zoom(int value){
        delta=value;
        for(int i=0;i<cells.length;i++)for(JTextArea c:cells[i])c.setFont(font(15+delta,i==0));
    }
    int measure(int width){
        int columns=data[0].length;
        boolean shortRows=(width-1)/columns<Math.max(90,7*(15+delta));
        if(stacked!=shortRows){
            stacked=shortRows;
            for(int i=0;i<cells.length;i++)for(int j=0;j<columns;j++){
                JTextArea cell=cells[i][j];cell.setVisible(!stacked || i>0);
                cell.setText(stacked && i>0?data[0][j]+"   ·   "+data[i][j]:data[i][j]);cell.setCaretPosition(0);
            }
        }
        int y=1;
        for(int i=stacked?1:0;i<cells.length;i++){
            int height=0;
            for(int j=0;j<columns;j++){
                JTextArea cell=cells[i][j];
                int left=stacked?1:1+(width-1)*j/columns;
                int right=stacked?width:1+(width-1)*(j+1)/columns;
                cell.setBounds(left,y,Math.max(1,right-left-1),Short.MAX_VALUE);
                int needed=cell.getPreferredSize().height;
                if(stacked){
                    cell.setSize(cell.getWidth(),needed);y+=needed+1;
                }else height=Math.max(height,needed);
            }
            if(!stacked){
                for(JTextArea cell:cells[i])cell.setSize(cell.getWidth(),height);
                y+=height+1;
            }
        }
        return y;
    }
    String summary(){return (data.length-1)+(data.length==2?" row":" rows")+"   ·   "+data[0].length+" columns";}
    /** Export original columns even in the narrow stacked layout. Keep formulas as text. */
    String tabbed(){
        StringBuilder text=new StringBuilder();
        for(int i=0;i<data.length;i++){
            if(i>0)text.append('\n');
            for(int j=0;j<data[i].length;j++){
                if(j>0)text.append('\t');
                String cell=data[i][j].replaceAll("[\\p{Cntrl}\\u2028\\u2029]"," ").trim();
                String probe=cell.replaceFirst("^[\\p{Z}\\p{Cf}]+","");
                if(!probe.isEmpty() && "=+-@\"＝＋－＠".indexOf(probe.charAt(0))>=0 &&
                        !probe.matches("[+-]?[0-9]+(?:\\.[0-9]+)?"))text.append('\'');
                text.append(cell);
            }
        }
        return text.toString();
    }
    String selection(){
        for(JTextArea[] row:cells)for(JTextArea cell:row)
            if(cell.isVisible() && cell.getSelectedText()!=null)return cell.getSelectedText();
        return null;
    }
}
