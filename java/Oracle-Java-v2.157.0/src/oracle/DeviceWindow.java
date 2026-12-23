package oracle;

import java.awt.*;
import java.awt.event.*;
import javax.swing.*;
import static oracle.NativeTheme.*;

final class DeviceWindow {
    private final RemoteAccess service;
    private final JDialog dialog;
    private final JButton toggle=button("Start sharing",true,this::toggle);
    private final JLabel title=label("Sharing is off",21,FG,true);
    private final JLabel note=note("Only text chat is shared. Approve each device here.");
    private final JTextField address=new JTextField();
    private final JPanel devices=panel(new BorderLayout());
    private final Timer timer=new Timer(1000,e->update());
    private boolean connecting;
    private String previous="";
    private static DeviceWindow active;
    static void open(Component parent,RemoteAccess service){
        if(active==null||!active.dialog.isDisplayable())active=new DeviceWindow(parent,service);
        active.dialog.setVisible(true);active.dialog.toFront();
    }
    private DeviceWindow(Component parent,RemoteAccess service){
        this.service=service;
        dialog=new JDialog(SwingUtilities.getWindowAncestor(parent),"Oracle  ·  Pair devices",Dialog.ModalityType.MODELESS);
        dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
        dialog.addWindowListener(new WindowAdapter(){
            @Override public void windowClosed(WindowEvent event){timer.stop();}
            @Override public void windowClosing(WindowEvent event){if(connecting)dialog.setDefaultCloseOperation(WindowConstants.DO_NOTHING_ON_CLOSE);}
        });
        JPanel root=panel(new BorderLayout(0,18));root.setOpaque(true);root.setBackground(BG);root.setBorder(inset(21,23));
        address.setEditable(false);address.setForeground(MINT);address.setBackground(PANEL);
        address.setBorder(inset(9,10));address.setFont(font(17,true));
        address.getAccessibleContext().setAccessibleName("Private chat address");
        title.setIcon(glyph("devices",24,MINT));title.setIconTextGap(12);
        root.add(stack(12,line(title,toggle,10),
                label("1    Connect both devices to Tailscale. Start a one-hour session here.",14,FG,false),
                label("2    Open this address on your phone or laptop, then request pairing.",14,FG,false),
                address,label("3    Check the name and address before you approve the device.",14,FG,false),
                note),BorderLayout.NORTH);
        root.add(devices);
        root.add(stack(6,note("Approval covers the whole device. Other users on it can open the same conversation."),
                note("Stopping sharing clears every paired conversation. Desktop history stays private.")),BorderLayout.SOUTH);
        dialog.setContentPane(root);dialog.setSize(660,532);dialog.setMinimumSize(new Dimension(630,485));
        dialog.setLocationRelativeTo(parent);update();timer.start();
    }
    private void toggle(){
        if(connecting)return;
        if(!service.address().isEmpty()){
            service.stop();note.setForeground(SOFT);note.setText("Sharing stopped. Device sessions cleared.");update();return;
        }
        connecting=true;toggle.setEnabled(false);note.setForeground(SOFT);note.setText("Checking your Tailscale connection…");
        new SwingWorker<Void,Void>(){
            protected Void doInBackground()throws Exception{service.enable();return null;}
            protected void done(){
                connecting=false;toggle.setEnabled(true);dialog.setDefaultCloseOperation(WindowConstants.DISPOSE_ON_CLOSE);
                try{get();note.setText("Leave Oracle open. Closing this panel keeps sharing active.");}
                catch(Exception e){note.setForeground(WARN);note.setText("Check Tailscale is connected and port 18486 is free. Sharing remains off.");}
                update();
            }
        }.execute();
    }
    private void update(){
        String url=service.address();boolean on=!url.isEmpty();
        title.setText(on?"Sharing  ·  "+service.minutes()+" min left":"Sharing is off");
        toggle.setText(on?"Stop sharing":"Share for 1 hour");
        String shown=on?url:"Address available after you start sharing";
        if(!shown.equals(address.getText()))address.setText(shown);
        java.util.List<RemoteAccess.Device> list=service.list();
        StringBuilder key=new StringBuilder(url);
        for(RemoteAccess.Device d:list)key.append(System.identityHashCode(d)).append(d.paired());
        if(key.toString().equals(previous)&&devices.getComponentCount()>0)return;
        previous=key.toString();
        devices.removeAll();
        if(list.isEmpty()){
            JLabel empty=note(on?"Waiting for a request…":"No devices connected");empty.setHorizontalAlignment(SwingConstants.CENTER);devices.add(empty);
        }else{
            JPanel rows=panel(new GridLayout(0,1,0,7));
            for(RemoteAccess.Device d:list){
                boolean paired=d.paired();
                JButton deny=button(paired?"Revoke":"Decline",false,()->{service.revoke(d);update();});
                JButton allow=button("Approve",true,()->{service.approve(d);update();});
                JPanel card=surface(new BorderLayout(6,0),SIDE,10);
                card.add(stack(3,label(d.label(),15,FG,true),note(paired?"Paired for this session":"Approval requested  ·  expires in 2 min")));
                card.add(paired?row(5,deny):row(5,allow,deny),BorderLayout.EAST);
                rows.add(card);
            }
            JPanel wrap=panel(new BorderLayout());wrap.add(rows,BorderLayout.NORTH);devices.add(scroll(wrap,BG));
        }
        devices.revalidate();devices.repaint();
    }
}
