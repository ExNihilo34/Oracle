package oracle;

import java.awt.*;
import java.awt.geom.RoundRectangle2D;
import java.awt.image.BufferedImage;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.Iterator;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import javax.imageio.ImageIO;
import javax.imageio.ImageReadParam;
import javax.imageio.ImageReader;
import javax.imageio.stream.MemoryCacheImageInputStream;
import javax.swing.ImageIcon;
import javax.swing.JPanel;
import javax.swing.Timer;
import static oracle.NativeTheme.*;

/** Fixed-size chat attachment. Only visible tiles request work, never on the event thread. */
final class NativeChatPhoto extends JPanel implements Runnable {
    private static final ThreadPoolExecutor DECODER = new ThreadPoolExecutor(1,1,20,TimeUnit.SECONDS,
            new ArrayBlockingQueue<Runnable>(24), task -> {
                Thread thread = new Thread(task,"Oracle thumbnail reader");
                thread.setDaemon(true);
                return thread;
            });
    static { DECODER.allowCoreThreadTimeOut(true); }
    private final int width, height;
    private volatile String source;
    private boolean requested;
    private BufferedImage picture;

    NativeChatPhoto(String url, boolean single) {
        width = single ? 224 : 108;
        height = single ? 154 : 84;
        setOpaque(false);
        setPreferredSize(new Dimension(width,height));
        getAccessibleContext().setAccessibleName("Attached image");
        source = url.length() <= (8 << 20) && format(url) != null ? url : null;
        if (source == null) unavailable();
    }

    /** Small square preview of the same snapshot that will be sent to the model. */
    static ImageIcon thumbnail(BufferedImage source) {
        int w = source.getWidth(), h = source.getHeight(), d = Math.min(w, h);
        BufferedImage out = new BufferedImage(42, 42, BufferedImage.TYPE_INT_ARGB);
        Graphics2D g = out.createGraphics();
        try {
            g.setClip(new RoundRectangle2D.Double(0, 0, 42, 42, 12, 12));
            g.setRenderingHint(RenderingHints.KEY_INTERPOLATION, RenderingHints.VALUE_INTERPOLATION_BILINEAR);
            g.drawImage(source, 0, 0, 42, 42, (w-d)/2, (h-d)/2, (w-d)/2+d, (h-d)/2+d, null);
        } finally { g.dispose(); }
        return new ImageIcon(out);
    }

    private static String format(String url) {
        if (url.startsWith("data:image/png;base64,")) return "png";
        if (url.startsWith("data:image/jpeg;base64,")) return "jpeg";
        if (url.startsWith("data:image/gif;base64,")) return "gif";
        return null;
    }

    // An in-memory stream avoids ImageIO's default temporary disk cache. Check the actual
    // format and dimensions before allocating the raster. GIFs show only the first frame.
    static BufferedImage decode(String url,int width,int height) throws IOException {
        String expected = format(url);
        if (expected == null || url.length() > (8 << 20)) return null;
        int start = url.indexOf(',') + 1;
        ByteBuffer bytes;
        try {
            bytes = Base64.getDecoder().decode(ByteBuffer.wrap(url.getBytes(StandardCharsets.ISO_8859_1),
                    start,url.length()-start));
        } catch (IllegalArgumentException invalid) { return null; }
        try (MemoryCacheImageInputStream in = new MemoryCacheImageInputStream(
                new ByteArrayInputStream(bytes.array(),bytes.arrayOffset()+bytes.position(),bytes.remaining()))) {
            Iterator<ImageReader> readers = ImageIO.getImageReaders(in);
            if (!readers.hasNext()) return null;
            ImageReader reader = readers.next();
            try {
                if (!expected.equalsIgnoreCase(reader.getFormatName())) return null;
                reader.setInput(in,true,true);
                int w = reader.getWidth(0), h = reader.getHeight(0);
                if (w<1 || h<1 || w>16000 || h>16000 || (long)w*h>25000000L) return null;
                double scale = Math.min((double)width/w,(double)height/h);
                int step = Math.max(1,(int)(.5 / scale));
                ImageReadParam options = reader.getDefaultReadParam();
                options.setSourceSubsampling(step,step,0,0);
                BufferedImage image = reader.read(0,options);
                int tw = Math.max(1,(int)Math.round(w*scale)), th = Math.max(1,(int)Math.round(h*scale));
                BufferedImage small = new BufferedImage(tw,th,BufferedImage.TYPE_INT_ARGB);
                Graphics2D g = small.createGraphics();
                try {
                    g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BICUBIC);
                    g.drawImage(image,0,0,tw,th,null);
                } finally { g.dispose(); }
                return small;
            } finally { reader.dispose(); }
        }
    }

    private void unavailable() {
        getAccessibleContext().setAccessibleName("Attached image, preview unavailable");
    }
    void discard() {
        source = null;
        picture = null;
        DECODER.remove(this);
    }
    @Override public void run() {
        String url = source;
        if (url == null) return;
        BufferedImage result;
        try { result = decode(url,width,height); }
        catch (IOException | RuntimeException invalid) { result = null; }
        final BufferedImage ready = result;
        EventQueue.invokeLater(() -> {
            if (source == null) return; // Switched conversations while reading.
            source = null;
            picture = ready;
            if (ready == null) unavailable();
            repaint();
        });
    }
    @Override protected void paintComponent(Graphics graphics) {
        if (!requested && source != null) {
            try {
                DECODER.execute(this);
                requested = true;
            } catch (RejectedExecutionException full) {
                requested = true;
                Timer retry = new Timer(200,e -> { requested = false; repaint(); });
                retry.setRepeats(false);
                retry.start();
            }
        }
        int w = getWidth(), h = getHeight();
        Graphics2D g = smooth(graphics);
        try {
            if (picture != null) {
                double fit = Math.min((double)w/picture.getWidth(),(double)h/picture.getHeight());
                int dw = Math.max(1,(int)Math.round(picture.getWidth()*fit));
                int dh = Math.max(1,(int)Math.round(picture.getHeight()*fit));
                g.clip(new RoundRectangle2D.Double((w-dw)/2,(h-dh)/2,dw,dh,15,15));
                g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,RenderingHints.VALUE_INTERPOLATION_BILINEAR);
                g.drawImage(picture,(w-dw)/2,(h-dh)/2,dw,dh,null);
            } else {
                g.setColor(SIDE);
                g.fillRoundRect(0,0,w,h,15,15);
                glyph("photo",20,SOFT).paintIcon(this,g,(w-20)/2,h/2-21);
                String label = source == null ? "No preview" : "Loading…";
                g.setColor(SOFT);
                g.setFont(font(12,false));
                int x = (w-g.getFontMetrics().stringWidth(label))/2;
                if (x>=0) g.drawString(label,x,h/2+17);
            }
        } finally { g.dispose(); }
    }
}
