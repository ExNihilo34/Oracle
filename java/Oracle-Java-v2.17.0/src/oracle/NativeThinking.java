package oracle;
import java.awt.*;
import java.util.*;
import javax.swing.*;
import static oracle.NativeTheme.*;
final class NativeThinking {
    private NativeThinking(){}
    private static final String[] labels={"Auto","Off","Low","Medium","High"};
    static String label(String value){
        for(String level:labels)if(level.equalsIgnoreCase(value))return level;
        return labels[0];
    }
    static String pick(Component owner,String selected){
        JComboBox<String> options=choice("Thinking effort",labels);
        options.setSelectedItem(label(selected));
        options.setPreferredSize(new Dimension(400,38));
        JPanel body=stack(10,NativeTheme.label("Thinking effort",16,FG,true),options,
                note("Auto uses the saved model setting. Off requests a direct reply."),
                note("Higher levels can take longer. Some models ignore this choice."));
        if(JOptionPane.showConfirmDialog(owner,body,"Thinking effort",JOptionPane.OK_CANCEL_OPTION,
                JOptionPane.PLAIN_MESSAGE)!=JOptionPane.OK_OPTION)return null;
        return String.valueOf(options.getSelectedItem()).toLowerCase(Locale.ROOT);
    }
}
