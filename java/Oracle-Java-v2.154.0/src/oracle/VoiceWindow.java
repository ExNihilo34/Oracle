package oracle;

import java.awt.*;
import java.awt.event.*;
import java.util.function.Consumer;
import javax.swing.*;
import static oracle.NativeTheme.*;

/** Explicit local read-aloud and reviewable dictation. Opening the panel does not start speech. */
final class VoiceWindow {
    static void open(Component parent,String text,Consumer<String> insertDraft) {
        if(!EventQueue.isDispatchThread()) { EventQueue.invokeLater(() -> open(parent,text,insertDraft)); return; }
        VoiceWindow voice=new VoiceWindow(text,insertDraft);
        JDialog dialog=new JDialog(SwingUtilities.getWindowAncestor(parent),"Oracle  ·  Voice",Dialog.ModalityType.APPLICATION_MODAL);
        voice.close=dialog::dispose;
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
        dialog.addWindowListener(new WindowAdapter() {
            @Override public void windowClosing(WindowEvent e) { voice.stop(); }
            @Override public void windowClosed(WindowEvent e) { voice.stop(); }
        });
        dialog.addWindowFocusListener(new WindowAdapter() {
            @Override public void windowLostFocus(WindowEvent e) { if(voice.listening) voice.stop(); }
        });
        dialog.setContentPane(voice.root);
        dialog.setMinimumSize(new Dimension(600,490));
        dialog.setSize(700,585);
        dialog.setLocationRelativeTo(parent);
        dialog.setVisible(true);
    }

    final JPanel root=new JPanel(new BorderLayout(0,17));
    private final JTextArea read=text("Paste text to hear it aloud",5);
    private final JTextArea draft=text("Your words will appear here for review",4);
    private final JComboBox<String> speed=choice("Reading pace",new String[]{"Slower","Normal","Faster"});
    private final JButton speak=button("Read aloud",false,() -> start(false));
    private final JButton dictate=button("Start dictation",false,() -> start(true));
    private final JButton stop=button("Stop",false,this::stop);
    private final JButton add=button("Add to draft",true,this::insert);
    private final JLabel status=note("Ready");
    private final Consumer<String> insertDraft;
    private final boolean installed=VoiceSession.executable()!=null;
    private VoiceSession active;
    private boolean listening;
    private Runnable close=() -> {};

    VoiceWindow(String value,Consumer<String> insertDraft) {
        this.insertDraft=insertDraft;
        root.setBorder(inset(20,22)); root.setBackground(BG);
        JLabel title=label("Voice",24,FG,true);
        title.setIcon(glyph("spark",24,MINT)); title.setIconTextGap(10);
        root.add(line(title,note("Windows speech   ·   On this PC"),10),BorderLayout.NORTH);
        String prepared=VoiceSession.speakable(value);
        read.setText(prepared); read.setCaretPosition(0);
        speak.setIcon(glyph("play",16,MINT));
        stop.setIcon(glyph("stop",16,WARN));
        speed.setSelectedIndex(1); speed.setPreferredSize(new Dimension(112,35));
        JPanel sections=panel(new GridLayout(2,1,0,12));
        sections.add(section("Listen",row(4,speed,speak),read,"Select a passage to read just that part."));
        sections.add(section("Dictate",dictate,draft,"Pause between phrases. Stop before switching windows. Nothing is sent automatically."));
        root.add(sections,BorderLayout.CENTER);
        root.add(line(status,row(6,stop,add),12),BorderLayout.SOUTH);
        key(root,JComponent.WHEN_IN_FOCUSED_WINDOW,KeyStroke.getKeyStroke("ESCAPE"),"Stop or close",() -> {
            if(active!=null) stop(); else close.run();
        });
        ready();
        if(!installed) report("Windows desktop speech is unavailable here.",true);
        else if(value!=null && value.length()>32000) report("Paste a shorter passage of up to 32,000 characters.",true);
        else if(value!=null && !VoiceSession.safe(value)) report("Sensitive text was left out.",true);
    }

    private JPanel section(String heading,JComponent controls,JTextArea field,String hint) {
        JPanel card=surface(new BorderLayout(0,8),PANEL,14);
        card.add(line(label(heading,17,FG,true),controls,8),BorderLayout.NORTH);
        card.add(scroll(field,PANEL),BorderLayout.CENTER);
        card.add(note(hint),BorderLayout.SOUTH);
        return card;
    }
    private void report(String message,boolean issue) {
        status.setForeground(issue?WARN:SOFT); status.setText(message);
        status.getAccessibleContext().setAccessibleDescription(message);
    }
    private void ready() {
        active=null; listening=false;
        speak.setEnabled(installed); dictate.setEnabled(installed); stop.setEnabled(false);
        read.setEditable(true); draft.setEditable(true); speed.setEnabled(true); add.setEnabled(true);
        report("Microphone off",false);
    }
    private void start(boolean input) {
        if(active!=null || !installed) return;
        String selection=read.getSelectedText();
        String words=input?null:VoiceSession.speakable(selection==null?read.getText():selection);
        if(!input && words.isEmpty()) { report("Choose a short passage without private details.",true); return; }
        listening=input;
        active=new VoiceSession(() -> report(input?"Listening   ·   Stops after 90 seconds":"Reading aloud",false),
                this::append,error -> { ready(); if(!error.isEmpty()) report(error,true); });
        speak.setEnabled(false); dictate.setEnabled(false); stop.setEnabled(true);
        read.setEditable(false); draft.setEditable(false); speed.setEnabled(false); add.setEnabled(false);
        report(input?"Starting the microphone…":"Starting Windows speech…",false);
        active.start(words,(speed.getSelectedIndex()-1)*3);
    }
    private void append(String words) {
        if(words.isEmpty() || !listening) return;
        if (draft.getDocument().getLength()+words.length()>32000) { stop(); return; }
        if(draft.getDocument().getLength()>0) draft.append(" ");
        draft.append(words); draft.setCaretPosition(draft.getDocument().getLength());
    }
    private void stop() {
        if(active==null) return;
        active.stop(); stop.setEnabled(false);
        report("Stopping…",false);
    }
    private void insert() {
        String value=draft.getText().trim();
        if(active!=null) return;
        if(value.isEmpty()) { report("Dictate or type a message first.",true); return; }
        if(!VoiceSession.safe(value)) { report("Remove sensitive details before continuing.",true); return; }
        insertDraft.accept(value); close.run();
    }
}
