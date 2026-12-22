package oracle;

import java.awt.*;
import java.awt.event.*;
import javax.swing.*;
import javax.swing.event.*;
import static oracle.NativeTheme.*;

/** Inline composer menu. Focus stays in the editor so a leading slash can still be a path. */
final class NativeTools {
    private final JTextArea draft;
    private final JButton plus,thinking;
    private final JCheckBox search;
    private final Runnable[] callbacks;
    private final JButton[] options=new JButton[6];
    private final InputMap bindings=new InputMap();
    final JPanel menu=surface(new GridLayout(7,1,0,1),PANEL,6);
    private static final String[] COMMANDS={"/image","/web","/think","/files","/model","/prompt"};
    private boolean trigger;
    private int selected=-1;

    NativeTools(JTextArea draft,JButton plus,JCheckBox search,JButton thinking,Runnable attach,Runnable prompts,Runnable files,Runnable models){
        this.draft=draft;this.plus=plus;this.search=search;this.thinking=thinking;
        callbacks=new Runnable[]{attach,()->search.doClick(0),()->thinking.doClick(0),files,models,prompts};
        menu.setVisible(false);
        menu.getAccessibleContext().setAccessibleName("Message tools");
        add(0,"Attach picture","photo",COMMANDS[0]);
        add(1,"Toggle web search","search",COMMANDS[1]);
        add(2,"Thinking effort","spark",COMMANDS[2]);
        add(3,"Browse files","folder",COMMANDS[3]);
        add(4,"Choose a model","cpu",COMMANDS[4]);
        add(5,"Prompt starters","edit",COMMANDS[5]);
        JLabel help=note("↑ ↓   Choose       Enter   Open       Esc   Close");
        help.setHorizontalAlignment(SwingConstants.CENTER);
        menu.add(help);

        bind("DOWN",()->move(1));bind("UP",()->move(-1));
        bind("ENTER",()->{if(selected<0){if(!trigger || "/".equals(draft.getText()))move(1);}else choose(selected);});
        bind("control ENTER",this::dismiss);
        bind("ESCAPE",this::dismiss);
        key(draft,JComponent.WHEN_FOCUSED,KeyStroke.getKeyStroke('/'),"Type slash",()->{
            if(!draft.isEditable() || !draft.isEnabled())return;
            boolean start=draft.getDocument().getLength()==0;
            draft.replaceSelection("/");
            if(start)open(true);
        });
        plus.setRequestFocusEnabled(false);
        plus.addActionListener(e->{if(menu.isVisible())dismiss();else open(false);});
        draft.addFocusListener(new FocusAdapter(){
            @Override public void focusLost(FocusEvent e){dismiss();}
        });
        draft.getDocument().addDocumentListener(new DocumentListener(){
            public void insertUpdate(DocumentEvent event){typed();}
            public void removeUpdate(DocumentEvent event){typed();}
            public void changedUpdate(DocumentEvent event){}
        });
        for(AbstractButton b:new AbstractButton[]{plus,search,thinking})
            b.addPropertyChangeListener("enabled",event->refresh());
        search.addItemListener(e->refresh());
    }
    private void typed(){
        if(!menu.isVisible())return;
        if(!trigger || draft.getDocument().getLength()>12){close(false);return;}
        String text=draft.getText().toLowerCase(java.util.Locale.ROOT);
        if(text.equals("/")){highlight(-1);return;}
        if(text.length()>1)for(int i=0;i<COMMANDS.length;i++)if(COMMANDS[i].startsWith(text)){
            highlight(options[i].isEnabled()?i:-1);return;
        }
        close(false);
    }
    private void add(int i,String title,String glyph,String accelerator){
        JButton b=button(title,false,()->choose(i));options[i]=b;
        b.setFont(font(14,false));b.setIcon(NativeTheme.glyph(glyph,17,INK));b.setIconTextGap(10);
        b.setHorizontalAlignment(SwingConstants.LEFT);b.putClientProperty("quiet",true);
        b.setFocusable(false);b.setRequestFocusEnabled(false);b.setBorder(inset(5,11));
        b.setLayout(new BorderLayout());
        if(!accelerator.isEmpty())b.add(note(accelerator),BorderLayout.EAST);
        b.addMouseListener(new MouseAdapter(){
            @Override public void mouseEntered(MouseEvent e){if(b.isEnabled())highlight(i);}
        });
        menu.add(b);
    }
    private void bind(String stroke,Runnable action){
        String name="Tools "+stroke;
        bindings.put(KeyStroke.getKeyStroke(stroke),name);
        draft.getActionMap().put(name,new AbstractAction(){
            @Override public void actionPerformed(ActionEvent event){if(menu.isVisible())action.run();}
        });
    }
    private void open(boolean slash){
        if(!draft.isEditable() || !draft.isEnabled() || menu.isVisible())return;
        trigger=slash;
        draft.requestFocusInWindow();
        bindings.setParent(draft.getInputMap());
        draft.setInputMap(JComponent.WHEN_FOCUSED,bindings);
        menu.setVisible(true);plus.setSelected(true);
        highlight(-1);refresh();redraw();
    }
    private void redraw(){
        Container parent=menu.getParent();
        if(parent!=null){parent.revalidate();parent.repaint();}
    }
    private void refresh(){
        if(!menu.isVisible())return;
        options[0].setEnabled(plus.isEnabled());
        options[1].setEnabled(search.isEnabled());
        options[1].setText(search.isEnabled()?(search.isSelected()?"Turn web search off":"Turn web search on"):"Web search unavailable");
        options[2].setEnabled(thinking.isEnabled());options[4].setEnabled(thinking.isEnabled());
        if(selected>=0 && !options[selected].isEnabled())highlight(-1);
    }
    private void highlight(int index){
        selected=index;
        for(int i=0;i<options.length;i++)options[i].setSelected(i==index);
        draft.getAccessibleContext().setAccessibleDescription(index<0?"Message tools. Use arrow keys to choose and Enter to open.":options[index].getText());
    }
    private void move(int delta){
        int count=options.length;
        int start=selected<0?(delta<0?0:-1):selected;
        for(int k=1;k<=count;k++){
            int i=Math.floorMod(start+delta*k,count);
            if(options[i].isEnabled()){highlight(i);return;}
        }
    }
    private void choose(int index){
        if(!menu.isVisible() || !draft.isEditable() || !options[index].isEnabled())return;
        boolean command=trigger;
        close(false);
        if(command)draft.setText("");
        callbacks[index].run();
        if(index!=3)draft.requestFocusInWindow();
    }
    void dismiss(){close(true);}
    private void close(boolean clear){
        if(!menu.isVisible())return;
        menu.setVisible(false);plus.setSelected(false);
        draft.setInputMap(JComponent.WHEN_FOCUSED,bindings.getParent());
        bindings.setParent(null);
        draft.getAccessibleContext().setAccessibleDescription(null);
        if(clear && trigger && "/".equals(draft.getText()))draft.setText("");
        trigger=false;redraw();
    }
}
