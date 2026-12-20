# Oracle v3.0.0

**One set of chats on every machine, a live Monitor, and a quicker, tidier window.**

## One set of chats on every machine

* **Pick a home.** Choose the machine that is on most of the time (a Mac mini, say) as the home
  of your chats. On each of your other machines, open **Settings → Machines → Your chats on every
  machine → Show the chats of** and pick it. From then on, every machine, and every phone
  connected to any of them, shows the same chats and projects as they happen: a chat started on
  your laptop appears in Oracle on your PC at once, and you can watch its reply being written
  there.
* **Replies are written on the home**, with the models it can use: its own, and those of the
  machines it uses (for example your PC's, if the home is paired with the PC on the Machines
  page).
* **What a machine already has moves home** the first time: its chats and projects, with their
  files, artifacts and waiting reminders. A copy stays on the machine. Memory stays on each
  machine as well, and what it learns is added to the home's notes of the same name.
* **When the home can't be reached** (asleep, or you are away from home), a machine shows its own
  chats again, and the new ones move home when it is back.
* **No new codes.** It uses the pairing you already have on the Machines page. On the home,
  "Let my other machines use this one" must be on, and so is "Share this machine's chats" (on
  by default). Removing a machine there, or its device on the Devices page, stops sharing with
  it; switching "Share this machine's chats" off and on again shares with it again.
* **Honest limits.** Every machine needs Oracle 3.0 (a home that still runs 2.9 is named as
  such, with a reminder to update it). Settings stay per machine, so the personality, web
  search and the other settings used for a reply are the home's. Reminders pop up on the home.
  Screen control isn't offered on a machine that shows another one's chats. The iPhone and
  Android apps see a new chat within 20 seconds (Oracle's window and the browser page at once).
  Chats made offline on the iPhone (with the on-phone model) stay on the phone, and lessons
  stay on the machine that learned them. Switching a machine back to its own chats doesn't
  bring the moved ones back (their copies are kept). This was tested with two Oracles talking
  to each other on one computer, not yet across two real machines.

**Setting it up**, for example with a PC, a Mac mini and a laptop:
1. Update every machine to 3.0.0 (**Settings → About → Updates**).
2. On the PC: **Settings → Machines → Show the chats of → Mac mini**, then **Show them**. The
   PC's chats move to the Mac mini (a copy stays on the PC).
3. On the laptop: the same. If it isn't paired with the Mac mini yet, pair it first on the
   same page (**Add a machine**).
4. On the Mac mini: nothing to do.

## Monitor

* Switch it on in the sidebar to see the memory, processor and graphics use of this machine and
  of each machine it uses, with a graph of the last two minutes. It also shows what the models
  are doing (writing a reply and how fast, loading, answering for another machine), and it only
  measures while the panel is open. Graphics use is read on NVIDIA cards and Apple silicon;
  other cards show their name and size only.

## A quicker, tidier window

* **Quick jump:** Ctrl+K (⌘K on a Mac) finds any chat, also by the words inside it, plus
  projects, actions, models and Settings pages. **Ctrl+/** lists every keyboard shortcut;
  **Alt+↑/↓** opens the previous or next chat. (These need a keyboard; phones have no button
  for them.)
* **A draft per chat:** each chat keeps its own unsent text (before, it followed you into other
  chats), also after a reload. The text is kept on that device; an attached picture only while
  the page is open.
* **Settings → Appearance** sets the text size, the chat width and the wrapping of long code
  lines, on each device separately. The background animation moved there from General.
* Code blocks have a **Wrap** button.
* **Download as Markdown** from a chat's title menu. (In the iPhone's Home Screen app the file
  opens in a preview first: use Share → Save to Files.)
* Each reply shows when it was written, and new messages fade in gently.
* These are in Oracle's window and the browser page; the native iPhone and Android apps are
  unchanged.

**Download**
* `Oracle-Setup-v3.0.0.exe`: the Windows installer (recommended). Oracle isn't signed with a
  paid certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v3.0.0-portable.zip`: Windows without an installer; unzip anywhere and run
  `Oracle.exe`. The portable copy tells you about new versions but doesn't install them:
  download the new zip when it says so.
* `Oracle-v3.0.0-macOS.dmg`: the Mac app (Apple silicon, macOS 13 or newer). Drag Oracle to
  Applications (replace the old one). It isn't notarized by Apple (that needs a paid developer
  account), so the first time macOS may say it "could not verify" Oracle: click **Done**, then
  **System Settings → Privacy & Security → Open Anyway**. Step by step: the
  [Mac guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP-MAC.md).
* `Oracle-v3.0.0-macOS.zip`: the same Mac app, which Oracle on a Mac uses to update itself.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later on your PC? It installs this update by itself (**Settings →
About → Updates** shows it). A Mac that has 2.9.0 needs a newer version installed by hand once,
because 2.9.0 closes before it can update itself. Your chats, projects, models, settings and
paired devices are kept. The native iPhone app doesn't need to be built again for this version.
