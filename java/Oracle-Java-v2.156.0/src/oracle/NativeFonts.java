package oracle;

import java.awt.Font;
import java.awt.FontFormatException;
import java.awt.GraphicsEnvironment;
import java.io.IOException;
import java.io.InputStream;
import javax.swing.event.DocumentEvent;
import javax.swing.event.DocumentListener;
import javax.swing.text.BadLocationException;
import javax.swing.text.Document;
import javax.swing.text.JTextComponent;

/** Private to this JVM. The browser receives the same three files from the JAR. */
final class NativeFonts {
    private NativeFonts() {}
    private static final Font REGULAR=load("ChakraPetch-Regular",Font.SANS_SERIF,Font.PLAIN);
    private static final Font STRONG=load("ChakraPetch-SemiBold",Font.SANS_SERIF,Font.BOLD);
    private static final Font TERMINAL=load("ShareTechMono-Regular",Font.MONOSPACED,Font.PLAIN);

    private static Font load(String name,String fallback,int style){
        try(InputStream in=NativeFonts.class.getResourceAsStream("/web/assets/fonts/"+name+".ttf")){
            if(in==null)throw new IOException("Missing font");
            Font font=Font.createFont(Font.TRUETYPE_FONT,in);
            // StyledDocuments resolve family names rather than Font instances.
            GraphicsEnvironment.getLocalGraphicsEnvironment().registerFont(font);
            return font;
        }catch(IOException | FontFormatException | SecurityException failure){
            System.err.println("Oracle could not load "+name+". Using "+fallback+".");
            return new Font(fallback,style,1);
        }
    }

    static Font matrix(int size,boolean strong){
        return (strong?STRONG:REGULAR).deriveFont((float)size);
    }

    static Font terminal(int size,boolean bold){
        return TERMINAL.deriveFont(bold?Font.BOLD:Font.PLAIN,(float)size);
    }

    static Font forText(Font preferred,String text){
        if(preferred==null || text==null || text.isEmpty() || preferred.canDisplayUpTo(text)<0)
            return preferred;
        return logical(preferred);
    }

    private static Font logical(Font preferred){
        int style=preferred.getStyle();
        if(preferred.getName().equals(STRONG.getName()))style|=Font.BOLD;
        String family=preferred.getName().equals(TERMINAL.getName())?Font.MONOSPACED:Font.DIALOG;
        return new Font(family,style,preferred.getSize());
    }

    // Reuse one listener during zoom and reading-face changes. Only scan inserted
    // text in the normal typing path, even when a long draft is already present.
    static void input(JTextComponent field,Font preferred){
        Input binding=(Input)field.getClientProperty(Input.class);
        if(binding==null){
            binding=new Input(field);
            field.putClientProperty(Input.class,binding);
        }
        binding.prefer(preferred);
    }

    private static final class Input implements DocumentListener {
        final JTextComponent field;
        Font preferred;
        boolean applying,usingFallback,refreshPending;

        Input(JTextComponent field){
            this.field=field;
            field.getDocument().addDocumentListener(this);
            field.addPropertyChangeListener("document",e->{
                if(e.getOldValue()!=null)((Document)e.getOldValue()).removeDocumentListener(this);
                if(e.getNewValue()!=null){
                    ((Document)e.getNewValue()).addDocumentListener(this);
                    refresh();
                }
            });
            field.addPropertyChangeListener("font",e->{
                if(!applying && e.getNewValue()!=null)prefer((Font)e.getNewValue());
            });
        }
        void prefer(Font font){preferred=font;refresh();}
        void refresh(){apply(preferred.canDisplayUpTo(field.getText())>=0);}
        void apply(boolean fallback){
            usingFallback=fallback;
            Font font=fallback?logical(preferred):preferred;
            if(font.equals(field.getFont()))return;
            applying=true;
            try{field.setFont(font);}finally{applying=false;}
        }
        // Swing must finish notifying the existing text view before a font
        // switch rebuilds it. A replacement can fire both remove and insert.
        void scheduleRefresh(){
            if(refreshPending)return;
            refreshPending=true;
            java.awt.EventQueue.invokeLater(()->{
                refreshPending=false;
                refresh();
            });
        }
        public void insertUpdate(DocumentEvent event){
            if(usingFallback)return;
            try{
                String added=event.getDocument().getText(event.getOffset(),event.getLength());
                if(preferred.canDisplayUpTo(added)>=0)scheduleRefresh();
            }catch(BadLocationException ignored){scheduleRefresh();}
        }
        public void removeUpdate(DocumentEvent event){if(usingFallback)scheduleRefresh();}
        public void changedUpdate(DocumentEvent event){}
    }
}
