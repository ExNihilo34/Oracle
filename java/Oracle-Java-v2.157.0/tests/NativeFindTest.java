package oracle;
import java.awt.*;
import java.nio.file.*;
import javax.swing.*;
import com.google.gson.*;
import static oracle.Util.*;
public final class NativeFindTest {
    private static void arrange(Container c){
        c.doLayout();for(Component child:c.getComponents())if(child instanceof Container && child.isVisible())arrange((Container)child);
    }
    public static void main(String[] args)throws Exception{
        EventQueue.invokeAndWait(()->{
            if(NativeFind.normalized("की").equals(NativeFind.normalized("क")))throw new AssertionError("Vowel mark lost");
            JsonArray hits=new JsonArray();
            hits.add(obj("title","Coastal notes","inTitle",false,"createdAt","2025-12-04T09:00:00Z","role","assistant","snippet","When does low tide arrive?"));
            hits.add(obj("title","Getting to the coast","inTitle",false,"createdAt","2025-12-06T09:00:00Z","role","user","snippet","Plan the ferry crossing."));
            hits.add(obj("title","Field research","inTitle",true,"updatedAt","2025-12-08T09:00:00Z","snippet","Sampling water along a river."));
            JsonObject[] opened={null};
            NativeFind view=new NativeFind(hits,"Search saved messages","Filter by title or excerpt.",row->opened[0]=row);
            view.setSize(598,464);for(int i=0;i<3;i++)arrange(view);
            if(args.length>0){
                java.awt.image.BufferedImage img=new java.awt.image.BufferedImage(598,464,java.awt.image.BufferedImage.TYPE_INT_RGB);
                Graphics2D g=img.createGraphics();
                try{view.printAll(g);javax.imageio.ImageIO.write(img,"png",Paths.get(args[0],"find.png").toFile());}
                catch(Exception e){throw new AssertionError(e);}finally{g.dispose();}
            }
            view.filter.getActionMap().get("Last result").actionPerformed(null);
            if(view.list.getSelectedIndex()!=2 || !view.filter.getAccessibleContext().getAccessibleDescription().contains("Field research"))
                throw new AssertionError("Keyboard jump and spoken match");
            view.filter.getActionMap().get("First result").actionPerformed(null);
            if(view.list.getSelectedIndex()!=0)throw new AssertionError("First match");
            view.filter.getActionMap().get("Page down").actionPerformed(null);
            if(view.list.getSelectedIndex()==0)throw new AssertionError("Search page");
            view.filter.setText("Oracle coast");
            if(view.list.getModel().getSize()!=1 || !"You".equals(NativeFind.origin(obj("inTitle",false,"role","user","createdAt","invalid"))))
                throw new AssertionError("Saved message sender, date and legacy date fallback");
            view.filter.setText("Tidé   COAST");if(view.list.getModel().getSize()!=1)throw new AssertionError("Across title and excerpt");
            view.filter.setText("CoAsT");
            if(view.list.getModel().getSize()!=2 || view.filter.getHeight()<20)throw new AssertionError();
            view.filter.getActionMap().get("DOWN").actionPerformed(null);view.filter.postActionEvent();
            if(opened[0]!=hits.get(1))throw new AssertionError("Wrong search hit");
            view.filter.setText("tide");view.open.doClick(0);
            if(opened[0]!=hits.get(0))throw new AssertionError("Snippet not found");
            view.filter.setText("missing");
            if(view.open.isEnabled())throw new AssertionError();
            view.getActionMap().get("Cancel").actionPerformed(null);
            if(opened[0]!=null)throw new AssertionError();
            NativeTranscript transcript=new NativeTranscript(null);
            transcript.display(obj("id","outline","messages",new JsonObject[]{obj("role","assistant","content",
                "# A walk along the shore\n## What to bring\n### Field notes\n## Reading the tide chart\n## Field notes")}));
            NativeFind outline=NativeFind.outline(transcript.headings(),row->opened[0]=row);
            outline.setSize(512,447);arrange(outline);arrange(outline);
            if(outline.open.getWidth()<108 || outline.list.getModel().getSize()!=5)throw new AssertionError("Outline layout");
            if(args.length>0){
                java.awt.image.BufferedImage img=new java.awt.image.BufferedImage(512,447,1);
                Graphics2D g=img.createGraphics();
                try{outline.printAll(g);javax.imageio.ImageIO.write(img,"png",Paths.get(args[0],"outline.png").toFile());}
                catch(Exception e){throw new AssertionError(e);}finally{g.dispose();}
            }
            outline.filter.setText("FIELD");
            outline.filter.getActionMap().get("DOWN").actionPerformed(null);outline.filter.postActionEvent();
            if(num(opened[0],"index",-1)!=4)throw new AssertionError("Repeated heading identity");
            JsonArray models=new JsonArray();
            models.add(obj("id","a","context",2048,"bytes",2200000000L,"title","Example small","snippet","2.1 GiB"));
            models.add(obj("id","b","context",8192,"bytes",6300000000L,"title","Example large","vision",true,"current",true,"snippet","5.9 GiB   ·   Vision"));
            NativeFind menu=new NativeFind(models,"Choose a model","Filter by a feature.",result->opened[0]=result,true);
            if(menu.list.getSelectedIndex()!=1)throw new AssertionError("Active model");
            if(NativeDesktop.visionEnabled(obj("vision",true,"settings",obj("vision",false))))throw new AssertionError("Disabled vision");
            menu.getActionMap().get("Vision only").actionPerformed(null);
            if(menu.list.getModel().getSize()!=1 || menu.list.getSelectedValue()!=models.get(1))throw new AssertionError("Vision filter");
            menu.vision.doClick(0);
            for(int i=1;i<=3;i++){
                menu.sort.setSelectedIndex(i);
                if(menu.list.getModel().getElementAt(0)!=models.get(i==2?0:1) ||
                   menu.list.getSelectedValue()!=models.get(1))throw new AssertionError("Model sort order");
            }
            menu.setSize(510,383);arrange(menu);arrange(menu);
            if(menu.sort.getWidth()<145 || menu.open.getWidth()<95)throw new AssertionError("Model sort layout");
            if(args.length>0){
                java.awt.image.BufferedImage image=new java.awt.image.BufferedImage(510,383,1);
                Graphics2D g=image.createGraphics();
                try{menu.printAll(g);javax.imageio.ImageIO.write(image,"png",Paths.get(args[0],"models-510.png").toFile());}
                catch(Exception e){throw new AssertionError(e);}finally{g.dispose();}
            }
            menu.filter.setText("vision example");menu.filter.postActionEvent();
            if(opened[0]!=models.get(1) || !"Select model".equals(menu.open.getText()))throw new AssertionError("Capability filter");
        });
        System.out.println("Refining local search and project results by title or excerpt, empty state and keyboard selection passed.");
    }
}
