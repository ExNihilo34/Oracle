package oracle;
import com.google.gson.*;
import java.awt.*;
import java.util.function.Consumer;
import javax.swing.*;
import static oracle.NativeTheme.*;
import static oracle.NativeClient.compact;
import static oracle.Util.*;

/** A draft belongs to one editor. Saving appends a revision against a known head. */
final class NativeArtifactEditor extends JPanel {
    final JTextArea body=text("Artifact text",12);
    final JLabel status=note(" ");
    final NativePageFind find=new NativePageFind(body);
    final JTextArea original=text("Original artifact text",12);
    final JComboBox<String> versions=choice("Compare with version",new String[0]);
    private int request;
    final JButton first=button("First change",false,this::firstChange);
    private final NativeLibrary.Entry entry;
    final JCheckBox compare=new JCheckBox("Compare");
    final JPanel columns=new JPanel(new GridLayout(1,1,14,8)){
        @Override public void doLayout(){
            ((GridLayout)getLayout()).setRows(getWidth()<640 && getComponentCount()>1?2:1);
            super.doLayout();
        }
    };
    final JButton save=button("Save new version",true,this::submit),cancel=button("Cancel",false,this::cancel);
    private final NativeClient client;
    private final String id,initial;
    private final int source,expected;
    private final NativeDrafts edits;
    private final Consumer<JsonObject> finish;
    private boolean saving;

    static void edit(Component parent,NativeClient client,NativeLibrary.Entry item,int source,int expected,String initial,String[] history,
                     Consumer<JsonObject> done){
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(parent),"Edit artifact",Dialog.ModalityType.APPLICATION_MODAL);
        NativeArtifactEditor form=new NativeArtifactEditor(client,item,source,expected,initial,saved->{
            dialog.dispose();done.accept(saved);
        });
        form.history(history);
        dialog.setContentPane(form);dialog.setDefaultCloseOperation(WindowConstants.DO_NOTHING_ON_CLOSE);
        dialog.addWindowListener(new java.awt.event.WindowAdapter(){public void windowClosing(java.awt.event.WindowEvent e){form.cancel();}});
        dialog.setMinimumSize(new Dimension(440,340));dialog.setSize(690,515);dialog.setLocationRelativeTo(parent);
        EventQueue.invokeLater(form.body::requestFocusInWindow);dialog.setVisible(true);
    }
    NativeArtifactEditor(NativeClient client,NativeLibrary.Entry item,int source,int expected,String initial,Consumer<JsonObject> done){
        super(new BorderLayout(0,14));this.client=client;entry=item;id=item.id;this.initial=initial;this.source=source;this.expected=expected;
        setBackground(BG);setBorder(inset(18,22));
        JLabel title=label(compact(item.title,65),22,FG,true);title.setFont(display(22,true));
        NativeWorkspace.toggle(compare);compare.setToolTipText("Show the original version beside your draft  (Ctrl+Shift+O)");
        add(stack(7,line(title,compare,12),note("From version "+source+"   ·   Oracle keeps the last 40 versions")),BorderLayout.NORTH);
        body.setText(initial);body.setCaretPosition(0);body.setBorder(inset(12,14));edits=new NativeDrafts(body);
        finish=result->{++request;edits.close();done.accept(result);};
        JPanel document=panel(new BorderLayout(0,8));
        document.add(find,BorderLayout.NORTH);document.add(scroll(body,PANEL));
        JPanel reference=panel(new BorderLayout(0,5)),working=panel(new BorderLayout(0,5));
        versions.setFont(font(14,false));versions.setPreferredSize(new Dimension(146,31));
        versions.setToolTipText("Choose a saved version to read beside the draft");
        versions.addActionListener(e->{if(compare.isSelected())reference();});
        history(new String[]{"Version "+source});
        reference.add(line(note("Compare with"),versions,6),BorderLayout.NORTH);
        original.setEditable(false);original.setBorder(inset(12,14));original.setBackground(BG);reference.add(scroll(original,BG));
        first.setFont(font(13,false));first.setBorder(inset(5,8));
        first.setToolTipText("Jump to the first difference without changing either text  (Alt+D)");
        JPanel draftLabel=line(note("Your draft"),first,4);draftLabel.setVisible(false);
        working.add(draftLabel,BorderLayout.NORTH);working.add(document);
        columns.setOpaque(false);columns.add(working);add(columns);
        compare.addItemListener(event->{
            boolean active=compare.isSelected();draftLabel.setVisible(active);
            if(active){
                reference();
                columns.add(reference,0);
            }else {++request;columns.remove(reference);}
            columns.revalidate();columns.repaint();body.requestFocusInWindow();
        });
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("alt D"),"First change",this::firstChange);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control shift O"),"Compare draft",()->compare.doClick(0));
        JButton search=button("Find",false,find::open);
        search.setToolTipText("Find in this draft  (Ctrl+F)");
        find.input.getAccessibleContext().setAccessibleName("Find in artifact draft");
        key(body,WHEN_FOCUSED,KeyStroke.getKeyStroke("control F"),"Find text",find::open);
        add(stack(10,status,line(row(0,search),row(7,cancel,save),8)),BorderLayout.SOUTH);
        body.getDocument().addDocumentListener(new javax.swing.event.DocumentListener(){
            public void insertUpdate(javax.swing.event.DocumentEvent e){validateDraft();}
            public void removeUpdate(javax.swing.event.DocumentEvent e){validateDraft();}
            public void changedUpdate(javax.swing.event.DocumentEvent e){}
        });
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("control S"),"Save version",this::submit);
        key(this,WHEN_ANCESTOR_OF_FOCUSED_COMPONENT,KeyStroke.getKeyStroke("ESCAPE"),"Cancel",()->{if(find.isVisible())find.dismiss();else cancel();});
        validateDraft();
    }
    void history(String[] labels){
        versions.setModel(new DefaultComboBoxModel<>(labels));
        versions.setSelectedItem("Version "+source);versions.setEnabled(labels.length>1);
    }
    private void reference(){
        int stamp=++request;
        int n=Integer.parseInt(versions.getSelectedItem().toString().substring(8));
        first.setEnabled(n==source);
        if(n==source){showReference(initial);return;}
        showReference("Loading version "+n+"…");
        client.async(()->NativeLibraryExport.collect(client,entry,n),value->{
            if(stamp!=request)return;
            first.setEnabled(value.codePointCount(0,value.length())<=200000);
            showReference(first.isEnabled()?value:"Open this longer version in Full text.");
        },error->{if(stamp==request)showReference(error);});
    }
    static int firstChange(String a,String b){
        int i=0,limit=Math.min(a.length(),b.length());
        while(i<limit){
            int cp=a.codePointAt(i);
            if(cp!=b.codePointAt(i))return i;
            i+=Character.charCount(cp);
        }
        return a.length()==b.length()?-1:i;
    }
    private void firstChange(){
        if(!compare.isSelected() || !first.isEnabled() || saving)return;
        String value=body.getText();
        int i=firstChange(original.getText(),value);
        if(i<0){message("This draft matches the selected version.",false);return;}
        if(find.isVisible())find.clear();
        original.setCaretPosition(i);body.setCaretPosition(i);body.requestFocusInWindow();
        try{
            for(JTextArea view:new JTextArea[]{body,original}){
                Rectangle match=view.modelToView(i);if(match!=null)view.scrollRectToVisible(match);
            }
            message("First change on line "+(1+body.getLineOfOffset(i))+"   ·   Character "+(1+value.codePointCount(0,i)),false);
        }catch(javax.swing.text.BadLocationException invalid){validateDraft();}
    }
    private void showReference(String content){
        original.setText(content);original.setCaretPosition(0);
    }
    private void message(String text,boolean error){
        status.setText(text);status.setToolTipText(text);status.setForeground(error?WARN:SOFT);
    }
    private void validateDraft(){
        if(find.isVisible())find.clear();
        String draft=body.getText();
        int n=draft.codePointCount(0,draft.length());
        String error=n>200000?"Use up to 200,000 characters.":draft.trim().isEmpty()?"Enter text to save a new version.":
            Chats.CREDENTIAL.matcher(draft).find()?"Remove credentials before saving.":"";
        save.setEnabled(!saving && error.isEmpty() && (source!=expected || !draft.equals(initial)));
        message(!error.isEmpty()?error:String.format(java.util.Locale.ROOT,"%,d characters    ·    Ctrl+S to save",n),!error.isEmpty());
    }
    private void cancel(){
        if(!saving && (body.getText().equals(initial) || JOptionPane.showConfirmDialog(this,"Discard your changes?","Edit artifact",
                JOptionPane.YES_NO_OPTION,JOptionPane.QUESTION_MESSAGE)==JOptionPane.YES_OPTION))finish.accept(null);
    }
    private void submit(){
        if(saving || !save.isEnabled())return;
        String content=body.getText();saving=true;body.setEditable(false);cancel.setEnabled(false);save.setEnabled(false);
        message("Saving new version…",false);
        client.async(()->client.post("api/artifacts/"+id+"/versions",obj("expectedVersion",expected,"content",content)),
                finish,error->{saving=false;body.setEditable(true);cancel.setEnabled(true);validateDraft();message(error,true);});
    }
}
