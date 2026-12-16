# Oracle on a Mac

Oracle runs on Macs with Apple silicon (M1 or newer) and macOS 13 or newer.

## Install

1. Download `Oracle-v<version>-macOS.zip` from the latest release and double-click it to unzip.
2. Drag **Oracle** into your **Applications** folder, then open it.
3. macOS says *"Apple could not verify Oracle is free of malware"*: Oracle isn't notarized
   (that needs a paid Apple developer account). Click **Done**, open **System Settings → Privacy &
   Security**, scroll down to the message about Oracle and click **Open Anyway**, then
   **Open Anyway** again. macOS only asks once.
4. Oracle's icon appears in the menu bar at the top right of the screen, and its chat window
   opens. It walks you through the same three steps as on Windows: check the Mac, install
   llama.cpp, pick a model.

## Permissions

macOS asks before an app may use some things. Oracle asks only when you use the feature:

* **Microphone**: voice typing and voice conversations.
* **Accessibility** and **Screen Recording**: screen control only (System Settings → Privacy &
  Security). Screen control stays off until you switch it on, and asks before every action.
* **Local Network**: talking to your other computers running Oracle (coming in the next
  version).

## Open at login

Settings → General → "Start Oracle when I sign in" adds Oracle to your login items (a
LaunchAgent in `~/Library/LaunchAgents`). You can also remove it in System Settings → General →
Login Items.

## Where things are

| What | Where |
|---|---|
| Program | `/Applications/Oracle.app` |
| Data (chats, settings, llama.cpp, voice) | `~/Library/Application Support/Oracle/` |
| Logs | `~/Library/Application Support/Oracle/logs/` |

## Removing Oracle

Quit it from the menu bar icon, drag `Oracle.app` to the Bin, and delete
`~/Library/Application Support/Oracle` and `~/Library/LaunchAgents/com.exnihilo34.oracle.plist`.
