package oracle;

import java.awt.datatransfer.*;
import java.io.File;
import java.nio.file.Path;
import java.util.List;
import java.util.function.Consumer;
import javax.swing.*;

/** Accept an explicit single local file. Keep Swing's original text transfer behavior intact. */
final class NativeDrop extends TransferHandler {
    private final TransferHandler prior;
    private final Consumer<Path> attach;
    private final Consumer<java.awt.image.BufferedImage> paste;
    private final Consumer<String> failure;
    NativeDrop(JComponent component,Consumer<Path> attach,Consumer<java.awt.image.BufferedImage> paste,Consumer<String> failure){
        this.prior=component.getTransferHandler();this.attach=attach;this.paste=paste;this.failure=failure;
        component.setTransferHandler(this);
    }
    private static boolean file(DataFlavor[] flavors){
        for(DataFlavor type:flavors)if(DataFlavor.javaFileListFlavor.equals(type) || DataFlavor.imageFlavor.equals(type))return true;
        return false;
    }
    @Override public boolean canImport(TransferSupport info){
        if(!file(info.getDataFlavors()))
            return prior!=null && prior.canImport(info);
        if(info.isDrop()){
            if((info.getSourceDropActions()&COPY)==0)return false;
            info.setDropAction(COPY);
        }
        return true;
    }
    @Override public boolean canImport(JComponent c,DataFlavor[] flavors){
        return file(flavors) || prior!=null && prior.canImport(c,flavors);
    }
    @Override public boolean importData(TransferSupport info){
        if(file(info.getDataFlavors()))
            return canImport(info) && read(info.getTransferable());
        return prior!=null && prior.importData(info);
    }
    @Override public boolean importData(JComponent c,Transferable value){
        if(file(value.getTransferDataFlavors()))return read(value);
        return prior!=null && prior.importData(c,value);
    }
    private boolean read(Transferable value){
        try{
            if(!value.isDataFlavorSupported(DataFlavor.javaFileListFlavor) && value.isDataFlavorSupported(DataFlavor.imageFlavor)){
                Object bitmap=value.getTransferData(DataFlavor.imageFlavor);
                if(!(bitmap instanceof java.awt.image.BufferedImage))throw new Problem(415,"Save the picture as a PNG and attach the file.");
                paste.accept((java.awt.image.BufferedImage)bitmap);return true;
            }
            Object data=value.getTransferData(DataFlavor.javaFileListFlavor);
            if(!(data instanceof List) || ((List<?>)data).size()!=1 || !(((List<?>)data).get(0) instanceof File))
                throw new Problem(400,"Choose one local PNG or JPEG picture.");
            Path path=((File)((List<?>)data).get(0)).toPath();
            if(!path.isAbsolute() || path.getFileName()==null)throw new Problem(400,"Choose a file on this computer.");
            NativeClient.fileType(path);attach.accept(path);return true;
        }catch(Problem problem){failure.accept(problem.getMessage());}
        catch(Exception unavailable){failure.accept("Could not read the dropped file.");}
        return false;
    }
    @Override public void exportToClipboard(JComponent c,Clipboard board,int action){
        if(prior!=null)prior.exportToClipboard(c,board,action);
    }
    @Override public int getSourceActions(JComponent c){return prior==null?NONE:prior.getSourceActions(c);}
}
