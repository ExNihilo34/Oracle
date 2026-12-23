package oracle;

import java.awt.*;
import java.awt.event.*;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** Only actions actually bound in this window are offered. No executing user-entered commands. */
final class NativeActions {
    static final String[][] commands={
        {"Settings","Models, chat and reading settings","Ctrl+,"},
        {"New chat","Start a new chat","Ctrl+N"},{"Find","Find chats by title or preview","Ctrl+K"},
        {"Find in chat","Find a phrase in this chat","Ctrl+F"},{"Chat actions","Open chat actions","Alt+M"},
        {"Older match","Older match in this chat","F3"},{"Newer match","Newer match in this chat","Shift+F3"},
        {"Search messages","Search saved messages","Ctrl+Shift+F"},{"Toggle sidebar","Show or hide the sidebar","Ctrl+B"},
        {"Browse files","Browse saved files and documents","Ctrl+Shift+O"},
        {"Attach picture","Attach a picture to the next message","Ctrl+O"},
        {"Your library","Find chats, artifacts and documents","Ctrl+L"},
        {"Chat drafts","Show chats with unsent drafts","Ctrl+Shift+D"},
        {"Project library","Open this project's files and instructions","Ctrl+Shift+L"},
        {"Archive chat","Archive or restore the current chat","Ctrl+Shift+A"},
        {"Reply outline","Search headings in replies","Ctrl+Shift+H"},
        {"Copy reply","Copy a selection or the last reply on this page","Ctrl+Shift+C"},
        {"Quote reply","Quote a selection or the last reply on this page","Ctrl+Shift+Q"},
        {"Questions","Find your questions on the current page","Ctrl+Shift+J"},
        {"Previous question","Earlier question on this page","Alt+Up"},
        {"Next question","Later question on this page","Alt+Down"},
        {"Previous heading","Previous reply heading on this page","Alt+Shift+Up"},
        {"Next heading","Next reply heading on this page","Alt+Shift+Down"},
        {"Older messages","Read older messages","Alt+Page Up"},{"Newer messages","Read newer messages","Alt+Page Down"},
        {"Latest messages","Return to the latest page","Alt+End"},
        {"Previous chat","Back to the previous conversation","Alt+Left"},
        {"Forward chat","Go forward in conversation history","Alt+Right"},
        {"Pin chat","Pin or unpin the current chat","Ctrl+Shift+S"},
        {"Larger text","Larger messages and draft","Ctrl++"},{"Smaller text","Smaller messages and draft","Ctrl+-"},
        {"Reply font","Switch between Matrix, serif, sans serif and monospace","Ctrl+Shift+T"},
        {"Remember text size","Save reply font and size as defaults","Ctrl+Shift+0"},
        {"Reset text","Reset message text size","Ctrl+0"},
        {"Send key","Switch send key between Enter and Ctrl+Enter","Ctrl+Shift+E"},
        {"Expand draft","Expand or collapse the draft editor","Ctrl+Shift+M"},
        {"Prompt starters","Insert a prompt starter","Ctrl+Shift+P"},
        {"Create a project","Create a local project","Ctrl+Alt+P"},
        {"Projects","Browse projects","Ctrl+P"},{"Chat","Focus the message box","Ctrl+1"},
        {"Find model","Find a local model","Ctrl+M"},{"Thinking effort","Choose thinking effort","Ctrl+T"},{"Chat details","Rename, pin or set instructions","Ctrl+R"},
        {"Save conversation","Save this chat as text","Ctrl+S"},{"Council","Compare answers in Council","Ctrl+3"},
        {"Open Trinity","Open Trinity","Ctrl+2"},{"Voice","Open voice tools","Ctrl+4"},
        {"Monitor","Monitor CPU, memory and graphics usage","Ctrl+7"},
        {"Machines","Borrow models and pool memory with paired helpers","Ctrl+8"},
        {"Screen","Open screen tools","Ctrl+5"},{"Devices","Pair or check devices","Ctrl+6"}
    };
    private NativeActions(){}
    static DefaultListModel<String[]> matches(JComponent owner,String term){
        String[] search=NativeFind.normalized(term.trim()).split("\\s+");
        DefaultListModel<String[]> model=new DefaultListModel<>();
        for(String[] item:commands)if(owner.getActionMap().get(item[0])!=null &&
                NativeFind.matches(NativeFind.normalized(String.join(" ",item)),search))model.addElement(item);
        return model;
    }
    static void open(JComponent root){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(root),"Oracle actions",Dialog.ModalityType.APPLICATION_MODAL);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
        JTextField filter=new JTextField();inputFont(filter,font(16,false));filter.setCaretColor(MINT);
        filter.setForeground(FG);filter.setBackground(PANEL);filter.setBorder(inset(9,12));
        filter.getAccessibleContext().setAccessibleName("Find an action");
        JList<String[]> list=new JList<>();list.setFixedCellHeight(40);list.setBackground(SIDE);
        list.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        list.getAccessibleContext().setAccessibleName("Available actions");
        list.setCellRenderer((parent,item,index,selected,focus)->{
            JPanel row=line(label(item[1],14,selected?MINT:FG,selected),note(item[2]),10);
            row.getAccessibleContext().setAccessibleName(item[1]+", "+item[2]);
            row.setOpaque(true);row.setBackground(selected?SEL:SIDE);row.setBorder(inset(4,12));return row;
        });
        JLabel tip=note("Search by words or shortcut. Press Enter to open.");
        Runnable update=()->{
            list.setModel(matches(root,filter.getText()));
            if(list.getModel().getSize()>0){list.setSelectedIndex(0);list.ensureIndexIsVisible(0);tip.setText("Search by words or shortcut. Press Enter to open.");}
            else tip.setText("No actions match. Try a shorter word.");
        };
        filter.getDocument().addDocumentListener(new javax.swing.event.DocumentListener(){
            public void insertUpdate(javax.swing.event.DocumentEvent e){update.run();}
            public void removeUpdate(javax.swing.event.DocumentEvent e){update.run();}
            public void changedUpdate(javax.swing.event.DocumentEvent e){update.run();}
        });
        Runnable choose=()->{
            String[] item=list.getSelectedValue();if(item==null)return;
            Action action=root.getActionMap().get(item[0]);
            dialog.dispose();
            EventQueue.invokeLater(()->{if(action!=null && action.isEnabled())action.actionPerformed(new ActionEvent(root,0,item[0]));});
        };
        for(int d:new int[]{-1,1}){
            String name=d<0?"UP":"DOWN";
            key(filter,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke(name),name,()->{
                int i=list.getSelectedIndex()+d;
                if(i>=0 && i<list.getModel().getSize()){list.setSelectedIndex(i);list.ensureIndexIsVisible(i);}
            });
        }
        list.addMouseListener(new MouseAdapter(){
            public void mouseClicked(MouseEvent event){
                int i=list.locationToIndex(event.getPoint());
                if(SwingUtilities.isLeftMouseButton(event) && i>=0 && list.getCellBounds(i,i).contains(event.getPoint()))choose.run();
            }
        });
        filter.addActionListener(e->choose.run());
        key(list,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke("ENTER"),"Open",choose);
        JPanel body=surface(new BorderLayout(0,11),SIDE,16);
        key(body,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("ESCAPE"),"Close",dialog::dispose);
        body.add(stack(9,tip,filter),BorderLayout.NORTH);body.add(scroll(list,SIDE));
        body.setPreferredSize(new Dimension(480,448));update.run();
        dialog.setContentPane(body);dialog.pack();dialog.setLocationRelativeTo(root);dialog.setVisible(true);
    }
}
