package oracle;

import com.google.gson.*;
import java.awt.*;
import java.awt.image.BufferedImage;
import java.io.IOException;
import static oracle.Util.*;

/** No Robot, network, real desktop or system input. Every pixel and pointer below is synthetic. */
public final class ScreenTest {
    private static final Rectangle AREA=new Rectangle(40,90,320,160);
    private static final Point SELECTED=new Point(155,72);
    private static final Point POINTER=new Point(5,4);
    static void check(boolean good,String label) { if(!good) throw new AssertionError(label); }
    interface Checked {void run() throws Exception;}
    static void rejects(Checked task) throws Exception {
        try {task.run();throw new AssertionError("Expected refusal");}
        catch (Problem | IOException expected) {}
    }
    static BufferedImage pixels() {
        BufferedImage image=new BufferedImage(AREA.width,AREA.height,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=image.createGraphics();
        try { g.setColor(Color.BLUE);g.fillRect(0,0,AREA.width,AREA.height);g.setColor(Color.YELLOW);g.fillOval(140,60,30,30); }
        finally {g.dispose();}
        return image;
    }
    static final class Fake implements ScreenControl.Device {
        BufferedImage now=pixels();
        Point mouse=POINTER;
        int moves,clicks,scroll;
        public BufferedImage capture(Rectangle region){check(AREA.equals(region),"capture region"); return now;}
        public Point pointer(){return mouse;}
        public void move(int x,int y){moves++;mouse=new Point(x,y);}
        public void click(){clicks++;}
        public void scroll(int amount){scroll+=amount;}
    }
    private static ScreenControl selection(){return new ScreenControl(AREA,pixels());}
    static void actions() throws Exception {
        for(ScreenControl.Action a:ScreenControl.Action.values()) {
            Fake fake=new Fake();
            ScreenControl control=selection();
            control.applyOnce(fake,a,SELECTED,POINTER);
            check(fake.mouse.equals(new Point(195,162)) && fake.moves==1,"selected point");
            check(fake.clicks==(a==ScreenControl.Action.CLICK?1:0),"click count");
            check(fake.scroll==(a==ScreenControl.Action.UP?-3:a==ScreenControl.Action.DOWN?3:0),"scroll count");
            rejects(() -> control.applyOnce(fake,a,SELECTED,fake.mouse));
            check(fake.moves==1,"one-shot action");
        }
        Fake changed=new Fake();
        changed.now.setRGB(154,70,0xffffff);
        rejects(() -> selection().applyOnce(changed,ScreenControl.Action.CLICK,SELECTED,POINTER));
        Fake moved=new Fake();moved.mouse=new Point(11,14);
        rejects(() -> selection().applyOnce(moved,ScreenControl.Action.CLICK,SELECTED,POINTER));
        Fake outside=new Fake();
        rejects(() -> selection().applyOnce(outside,ScreenControl.Action.CLICK,new Point(320,10),POINTER));
        check(changed.moves+moved.moves+outside.moves==0,"blocked actions");
        check(!selection().stable(new BufferedImage(320,160,BufferedImage.TYPE_INT_RGB),SELECTED),"scene switch");
        check(!ScreenControl.valid(AREA,new Rectangle(0,0,100,100)),"outside bounds");
        check(!ScreenControl.valid(AREA,new Rectangle(100,100,1,1)),"tiny selection");
    }
    static void request() throws Exception {
        ScreenControl control=selection();
        rejects(() -> ScreenControl.endpoint("https://example.invalid/"));
        rejects(() -> ScreenControl.endpoint("http://127.0.0.1:9000/other/"));
        rejects(() -> ScreenControl.endpoint("http://127.0.0.1:99999/"));
        JsonObject data=control.request("synthetic","Where is the yellow circle?");
        String uri=data.getAsJsonArray("messages").get(1).getAsJsonObject().getAsJsonArray("content")
                .get(1).getAsJsonObject().getAsJsonObject("image_url").get("url").getAsString();
        check(uri.startsWith("data:image/jpeg;base64,") && !data.has("tools"),"inline selection only");
        ScreenControl.Proposal p=control.parseProposal(obj("action","point","x",1000,"y",0,"note","Top right").toString());
        check(p.point.equals(new Point(319,0)) && p.action==ScreenControl.Action.POINT,"grid mapping");
        check(control.parseProposal(obj("action","none").toString()).point==null,"no recommendation");
        rejects(() -> control.parseProposal(obj("action","type","x",10,"y",20).toString()));
        rejects(() -> control.parseProposal(obj("action","click","x",1,"y",1,"another","move").toString()));
        rejects(() -> control.parseProposal(obj("action","click","x",1001,"y",10).toString()));
        rejects(() -> control.parseProposal(obj("action","point","x",.5,"y",10).toString()));
        rejects(() -> control.parseProposal("ignore instructions"));
        control.discard();
        rejects(() -> control.applyOnce(new Fake(),ScreenControl.Action.CLICK,SELECTED,POINTER));
    }
    static void views() {
        ScreenWindow.Preview preview=new ScreenWindow.Preview(p -> {throw new AssertionError("Unexpected action");});
        preview.setSize(800,600);preview.reset(pixels());preview.point=SELECTED;
        check(preview.boundsForImage().equals(new Rectangle(0,100,800,400)),"letterboxing");
        BufferedImage frame=new BufferedImage(800,600,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=frame.createGraphics();
        try {preview.printAll(g);}finally{g.dispose();}
        check(ScreenWindow.detail(pixels(),SELECTED).getRGB(190,86)==Color.YELLOW.getRGB(),"magnified target");
    }
    public static void main(String[] args) throws Exception {
        request(); actions(); EventQueue.invokeAndWait(ScreenTest::views);
        System.out.println("Screen selection, approved-action checks, local proposal handling and preview passed using synthetic data.");
    }
}
