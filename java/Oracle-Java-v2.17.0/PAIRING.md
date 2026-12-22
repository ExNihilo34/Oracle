# Pair a device with Oracle Java desktop

1. Connect the Windows PC and your phone or laptop to your Tailscale network. Keep Oracle Java open on the PC.
2. Click **Pair devices** and **Share for 1 hour** on the PC. The panel displays an address on the PC’s Tailscale interface.
3. Type the full address in the other device’s browser. Request pairing and return to the PC. Check that the displayed name and Tailscale address match the device you intend to approve.
4. Select **Approve**. The device page checks again automatically. Start a text conversation. Select **Revoke** to disconnect one device or **Stop sharing** to end all sessions.

A request expires after two minutes. Approvals, messages and replies are held in memory only for that sharing session. Closing the pairing panel leaves the session running. Quitting Oracle ends it. Approval covers the device, so anyone using its browser could access that device’s session.

## What is shared

This is a separate text chat with the PC's local model. It retains at most ten recent exchanges per device. It cannot access desktop chats, notes, projects, files, voice, screen tools, model settings, desktop approvals, the general model API or Trinity. Device chat does not use public search. Do not type secrets in any chat.

The listener binds only to the PC's Tailscale IPv4 address on TCP 18486. The desktop service remains on 127.0.0.1. The device address uses HTTP inside Tailscale. Oracle checks the remote node using [the installed Tailscale CLI](https://tailscale.com/docs/reference/tailscale-cli#whois) before accepting each private request. It does not configure Serve, Funnel, port forwarding, firewall exceptions or public hosting.

If the page does not open, check that both machines are connected, the computer is awake and your network controls allow this connection. If the issuing computer changes its Tailscale identity, pair it again. Only the local Windows desktop can approve a new request.

The actual adapter and identity query were verified here. Protocol checks used simulated peers on loopback. A second physical device was not connected for the tests.
