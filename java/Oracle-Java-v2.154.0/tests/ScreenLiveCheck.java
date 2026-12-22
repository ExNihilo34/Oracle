package oracle;

import java.awt.*;
import java.awt.image.BufferedImage;

/** Optional local vision check. Requires an already running Oracle with a vision model.
 * Sends a generated bitmap only. Never constructs a Robot, captures the screen or executes input.
 */
public final class ScreenLiveCheck {
    public static void main(String[] args) throws Exception {
        if(args.length!=1) throw new IllegalArgumentException("Specify Oracle's local http://127.0.0.1:PORT/ URL.");
        String local=args[0];
        ScreenControl.endpoint(local); // Validate even before building the synthetic image.
        BufferedImage test=new BufferedImage(800,480,BufferedImage.TYPE_INT_RGB);
        Graphics2D g=test.createGraphics();
        try {
            g.setRenderingHint(RenderingHints.KEY_ANTIALIASING,RenderingHints.VALUE_ANTIALIAS_ON);
            g.setColor(new Color(0x0b1a30)); g.fillRect(0,0,800,480);
            g.setColor(Color.RED); g.fillRect(60,65,125,125);
            g.setColor(Color.CYAN); g.fillOval(100,290,130,130);
            g.setColor(Color.GREEN); g.fillRect(565,290,125,125);
            g.setColor(Color.YELLOW); g.fillOval(505,40,170,170);
        } finally {g.dispose();}
        ScreenControl control=new ScreenControl(new Rectangle(0,0,800,480),test);
        try {
            ScreenControl.Proposal p=control.suggest(local,
                    "Suggest moving the pointer to the center of the yellow circle. Use action point only.");
            if(p.action!=ScreenControl.Action.POINT || p.point==null)
                throw new AssertionError("The model did not suggest a pointer move.");
            double distance=p.point.distance(590,125);
            if(distance>85) throw new AssertionError("Suggested point was outside the yellow circle.");
            System.out.println("Synthetic local vision check passed. Target distance from center was "+Math.round(distance)+" pixels. No action executed.");
        } finally {control.discard();}
    }
}
