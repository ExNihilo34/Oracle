package oracle;

import com.google.gson.JsonObject;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.nio.file.*;
import java.util.Comparator;
import java.util.concurrent.*;
import javax.swing.*;
import javax.imageio.ImageIO;
import static oracle.Util.*;

public final class NativeInstructionsTest {
    private static NativeInstructions form;
    private static final CountDownLatch saved=new CountDownLatch(1);
    private static void check(boolean ok){if(!ok)throw new AssertionError();}
    private static void layout(Container c){
        c.doLayout();for(Component child:c.getComponents())if(child instanceof Container)layout((Container)child);
    }
    private static void capture(String[] args){
        if(args.length==0)return;
        form.setSize(558,445);layout(form);layout(form);
        BufferedImage canvas=new BufferedImage(558,445,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=canvas.createGraphics();form.printAll(g);g.dispose();
        try{ImageIO.write(canvas,"png",Paths.get(args[0],"instructions.png").toFile());}
        catch(Exception e){throw new AssertionError(e);}
    }
    public static void main(String[] args)throws Exception{
        Path dir=Files.createTempDirectory("project-instructions-");
        try(Oracle app=new Oracle(dir,0);NativeClient client=new NativeClient(app.url())){
            app.start();
            JsonObject before=client.post("api/chats",obj());
            String chat="api/chats/"+NativeClient.chatId(before);
            CompletableFuture<JsonObject> completed=new CompletableFuture<>();
            EventQueue.invokeAndWait(()->{
                NativeChatDetails details=new NativeChatDetails(client,before,completed::complete);
                check(!details.save.isEnabled());details.title.setText("Field journal");details.rules.setText("Use metric units.");
                details.star.doClick(0);check(details.save.isEnabled());
                details.getActionMap().get("Save chat").actionPerformed(null);check(!details.save.isEnabled());
            });
            JsonObject editedChat=completed.get(10,TimeUnit.SECONDS);
            check(str(editedChat,"title","").equals("Field journal") && bool(editedChat,"starred",false));
            check(str(client.get(chat).getAsJsonObject(),"systemPrompt","").equals("Use metric units."));
            NativeChatDetails[] conflictView=new NativeChatDetails[1];
            EventQueue.invokeAndWait(()->{
                NativeChatDetails details=conflictView[0]=new NativeChatDetails(client,before,unused->{throw new AssertionError();});
                details.title.setText("Local draft");details.save.doClick(0);
            });
            long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(10);
            while(true){
                FutureTask<Boolean> ready=new FutureTask<>(()->conflictView[0].title.isEditable());
                EventQueue.invokeAndWait(ready);if(ready.get())break;
                check(System.nanoTime()<deadline);Thread.sleep(20);
            }
            EventQueue.invokeAndWait(()->{
                check(conflictView[0].title.getText().equals("Local draft") && conflictView[0].status.getText().contains("changed"));
            });
            CompletableFuture<String> first=new CompletableFuture<>();
            EventQueue.invokeAndWait(()->{
                NativeProjectDetails created=new NativeProjectDetails(client,new JsonObject(),first::complete);
                check(!created.save.isEnabled());
                created.name.setText("Fieldwork");created.description.setText("Coastal survey");
                created.save.doClick(0);check(!created.save.isEnabled());
            });
            String createdId=first.get(10,TimeUnit.SECONDS);
            JsonObject initial=client.get("api/projects/"+createdId).getAsJsonObject();
            check(str(initial,"description","").equals("Coastal survey"));
            EventQueue.invokeAndWait(()->{
                NativeDocument.Destination review=new NativeDocument.Destination(
                        Util.GSON.toJsonTree(new JsonObject[]{initial}).getAsJsonArray(),createdId,"Survey.txt",210,()->{});
                check(review.confirm.isEnabled() && review.accepted.isEmpty());
                review.confirm.doClick(0);check(review.accepted.equals(createdId));
            });
            CompletableFuture<JsonObject> moved=new CompletableFuture<>();
            JsonObject latest=client.get(chat).getAsJsonObject();
            EventQueue.invokeAndWait(()->{
                NativeChatDetails move=new NativeChatDetails(client,latest,moved::complete);
                move.projects(GSON.toJsonTree(new JsonObject[]{initial}).getAsJsonArray());
                check(!move.save.isEnabled() && move.project.getSelectedIndex()==0);
                move.project.setSelectedIndex(1);check(move.save.isEnabled() && move.status.getText().contains("web search off"));
                for(int width:new int[]{468,545}){
                    move.setSize(width,460);layout(move);layout(move);
                    check(move.rules.getHeight()>55 && move.project.getWidth()>300 && move.status.getHeight()>12);
                    if(args.length>0){
                        BufferedImage img=new BufferedImage(width,460,1);Graphics2D g=img.createGraphics();
                        try{move.printAll(g);ImageIO.write(img,"png",Paths.get(args[0],"chat-details-"+width+".png").toFile());}
                        catch(Exception problem){throw new AssertionError(problem);}finally{g.dispose();}
                    }
                }
                move.save.doClick(0);
            });
            check(str(moved.get(10,TimeUnit.SECONDS),"projectId","").equals(createdId));
            JsonObject joined=client.get(chat).getAsJsonObject();
            check(!bool(joined.getAsJsonObject("tools"),"web",true) && str(joined,"systemPrompt","").equals("Use metric units."));
            String route="api/projects/"+NativeClient.chatId(initial);
            String guidance="Keep field notes concise. Use Celsius for temperatures.";
            EventQueue.invokeAndWait(()->{
                form=new NativeInstructions(client,initial,saved::countDown);
                check(!form.save.isEnabled());
                form.editor.setText(guidance);check(form.save.isEnabled());capture(args);
                form.getActionMap().get("Save project instructions").actionPerformed(null);
                check(!form.editor.isEditable() && !form.save.isEnabled());
            });
            check(saved.await(10,TimeUnit.SECONDS));
            JsonObject project=client.get(route).getAsJsonObject();
            check(str(project,"instructions","").equals(guidance));
            check(str(project,"description","").equals("Coastal survey"));
            EventQueue.invokeAndWait(()->{
                form=new NativeInstructions(client,initial,()->{throw new AssertionError();});
                form.editor.setText("Preserve this local draft");form.save.doClick(0);
            });
            long until=System.nanoTime()+TimeUnit.SECONDS.toNanos(10);
            while(true){
                FutureTask<Boolean> done=new FutureTask<>(()->form.editor.isEditable());
                EventQueue.invokeAndWait(done);if(done.get())break;
                check(System.nanoTime()<until);Thread.sleep(20);
            }
            EventQueue.invokeAndWait(()->{
                check(form.status.getText().contains("changed elsewhere"));
                check(form.editor.getText().equals("Preserve this local draft"));
            });
            CountDownLatch edited=new CountDownLatch(1);
            EventQueue.invokeAndWait(()->{
                NativeProjectDetails form=new NativeProjectDetails(client,project,id->edited.countDown());
                check(!form.save.isEnabled());
                form.name.setText("  ");check(!form.save.isEnabled());
                form.name.setText("North coast");form.pin.setSelected(true);check(form.save.isEnabled());
                form.getActionMap().get("Save project").actionPerformed(null);
                check(!form.name.isEditable());
            });
            check(edited.await(10,TimeUnit.SECONDS));
            check(str(client.get(route).getAsJsonObject(),"name","").equals("North coast"));
            JsonObject change=obj("name","Survey","description","Southern shore","starred",true,
                    "expected_name","North coast","expected_description","Coastal survey","expected_starred",true,
                    "instructions","unexpected change");
            JsonObject updated=client.post(route+"/details",change);
            check(bool(updated,"starred",false) && str(updated,"name","").equals("Survey"));
            check(str(client.get(route).getAsJsonObject(),"instructions","").equals(guidance));
            change.addProperty("name","Stale");
            try{client.post(route+"/details",change);throw new AssertionError("Rejected stale project details");}
            catch(Exception conflict){check(conflict.getMessage().contains("changed elsewhere"));}
            check(str(client.get(route).getAsJsonObject(),"name","").equals("Survey"));
            client.post(route+"/instructions",obj("expected",guidance,"instructions",""));
            check(str(client.get(route).getAsJsonObject(),"instructions","missing").isEmpty());
        }finally{
            try(java.util.stream.Stream<Path> files=Files.walk(dir)){
                for(Path path:files.sorted(Comparator.reverseOrder()).toArray(Path[]::new))Files.deleteIfExists(path);
            }
        }
        System.out.println("Native project instructions, keyboard save, conflict recovery and clearing passed.");
    }
}
