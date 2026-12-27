# Oracle on a Mac

Oracle runs on Macs with Apple silicon (M1 or newer) and macOS 13 or newer.

## Install

1. Download `Oracle-v<version>-macOS.dmg` from the latest release and double-click it.
2. In the window that opens, drag **Oracle** onto **Applications**. Then eject the disk
   image (the ⏏ next to "Oracle" in Finder's sidebar) and open Oracle from Applications.
   (Oracle can only update itself from there.)
3. macOS says *"Apple could not verify Oracle is free of malware"*: Oracle isn't notarized
   (that needs a paid Apple developer account). Click **Done**, open **System Settings → Privacy &
   Security**, scroll down to the message about Oracle and click **Open Anyway**, then
   **Open Anyway** again. macOS only asks once.
4. Oracle's icon appears in the menu bar at the top right of the screen, and its chat window
   opens. It walks you through the same three steps as on Windows: check the Mac, install
   llama.cpp, pick a model.

## Use this Mac as your PC's engine

To chat on your PC while the Mac does the work (see [MACHINES.md](MACHINES.md) for more):

1. On the Mac, download a model or two in Oracle (**Settings → Models**). Models run where they
   are kept, so the Mac needs its own copies.
2. Still on the Mac: **Settings → Machines** → switch on **Let my other machines use this one**
   → **Show pairing code**.
3. On the PC: **Settings → Machines** → **Add a machine** → pick the Mac → type the code →
   **Pair**.

The Mac's models now appear in the PC's model list under the Mac's name. While the Mac lends
itself and is plugged in, Oracle keeps it from going to sleep by itself (**Settings → Remote
access → Keep this Mac awake**). Choosing Sleep from the Apple menu still puts it to sleep, and
then the PC can't reach it.

## Permissions

macOS asks before an app may use some things. Oracle asks only when you use the feature:

* **Microphone**: voice typing and voice conversations.
* **Accessibility** and **Screen Recording**: screen control only (System Settings → Privacy &
  Security). Screen control stays off until you switch it on, and asks before it uses a program.
* **Local Network**: talking to your other computers running Oracle (Settings → Machines,
  see [MACHINES.md](MACHINES.md)). macOS may also ask whether Oracle may accept incoming
  network connections when you let your other machines use this Mac: allow it.

## Open at login

Settings → General → **Open at login** (or **Open at Login** in the menu bar icon's menu) starts
Oracle quietly when you log in (a LaunchAgent in `~/Library/LaunchAgents`). You can also
remove it in System Settings → General → Login Items.

## Updates

Oracle updates itself from its GitHub releases, as on Windows (Settings → About → Updates:
automatically, ask me, or off). On a Mac it downloads the new `Oracle.app`, checks it, quits,
puts the new app in place of the old one, and opens again; your chats, settings and models stay
where they are. It only does this from the Applications folder: an Oracle opened straight
from the disk image or from Downloads says so in Settings → About. llama.cpp updates itself too,
about once a week, while Oracle has nothing to do (Settings → llama.cpp → Install updates by
itself).

## Where things are

| What | Where |
|---|---|
| Program | `/Applications/Oracle.app` |
| Data (chats, settings, llama.cpp, voice) | `~/Library/Application Support/Oracle/` |
| Logs | `~/Library/Application Support/Oracle/logs/` |

## Removing Oracle

Quit it from the menu bar icon, drag `Oracle.app` to the Bin, and delete
`~/Library/Application Support/Oracle` and `~/Library/LaunchAgents/com.exnihilo34.oracle.plist`.
