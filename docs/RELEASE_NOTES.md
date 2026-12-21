# Oracle v3.3.0

**Oracle can work on your other machines: in their folders, and on their screens.**

## What's new in 3.3.0

Until now a chat could only read and change files on the machine that keeps your chats, and only
use that machine's own screen. Now a chat can reach the other machines you paired on the Machines
page, the way the Claude app works on a computer you are not sitting at.

### Folders on another machine

* **Share folders from the machine they are on.** On that machine: Settings → Machines → **Let my
  other machines work on this one** → switch on **Work in these folders** and add the folders
  (read only, or read and edit). Nothing is shared until you do this there; it can't be switched
  on from a phone or from another machine.
* **Use them in any chat.** They appear in the + menu as "Notes on Gaming PC". Oracle can list,
  search, open and (where you allowed it) create, change, move and delete files there.
* **Same safety as before.** Oracle asks in the chat before it changes or deletes a file, shows
  what changes, and every change can be undone for 7 days. The other machine itself checks every
  request against its own folder list, and keeps the old versions for Undo.
* A file can't be moved from one computer to another in one step: Oracle opens it on one and
  writes it on the other, and says so.

### The screen of another machine

* **Share the screen from the machine itself.** Same place: switch on **Use this screen**.
  Screen control must be on there and **Check this machine** must have passed there.
* **Switch it on in a chat.** + menu → **Screen of Gaming PC**. Any of your devices can do this,
  also a phone in the browser.
* **You approve every action in the chat.** Each click, key press and typed text is shown with
  **Allow** and **Skip** buttons in the chat, wherever you are. The bar on the other machine's
  own screen still works too, and Esc there still stops everything at once.
* The machine being controlled shows its bar the whole time and says which machine is using it.
  One run at a time; if the machine that started a run goes quiet for over a minute, the run ends.

### Setting it up

The machine that keeps your chats (your "home", for example the Mac mini) reaches the others. So:

1. On the machine you want to work on: Settings → Machines → **Let my other machines use this
   one** on, then make a pairing code.
2. On the home machine: Settings → Machines → add that machine with the code (skip this if it is
   already listed there).
3. On the machine you want to work on: switch on **Work in these folders** and/or **Use this
   screen**.
4. For screens: the model must have passed **Test this model** (Settings → Tools → Screen control)
   on the home machine, as for screen control before.

Every machine involved needs Oracle 3.3.

### Honest limits

* **Approving in the chat is a real change.** Until now an action on a screen could only be
  allowed with a key on that computer itself. For another machine's screen, any device paired
  with your Oracle can press Allow. That is what makes it usable from elsewhere, and it is why
  the switch is off until you turn it on at that machine.
* **Screenshots travel.** The pictures of a run on another machine's screen are kept with the
  chat on the home machine and can be seen on your other devices (pictures of a machine's own
  screen still never leave it). Typed text of such a run is shown in the chat as well.
* **The iPhone and Android apps** don't show the new switches or the Allow and Skip buttons for
  screens yet. Use Oracle in the phone's browser for those. Folder questions work in the apps.
* **Projects** can only link folders of the home machine. Folders on other machines are
  switched on per chat.
* A model that controls a screen over the network is slower than on its own machine: every
  step sends a screenshot across.
* This was tested with Oracle's own tests (two Oracles in one process, a real encrypted link,
  real files, a stand-in for the screen). It has not yet run on your real machines.

# What came in 3.1.1

**Oracle says when your model is unloaded, and models in a moved folder work again.**

* **The message box says when the model isn't loaded.** A line under it reads "Model unloaded ·
  loads when you send" with a **Load now** button, or "unloaded while idle" when llama.cpp freed
  the memory because the model wasn't used for a while. It also says when llama.cpp is starting,
  or has stopped (with **See why**). The model button shows a hollow dot meanwhile.
* **Model folders that are links work after an update.** If you moved models to another drive and
  left a folder link (a junction) behind, llama.cpp couldn't open it after Oracle had updated
  itself, and Oracle then listed no models at all. The cause was a Windows protection that the
  installer turned on and passed on to Oracle and llama.cpp. The installer no longer does that.
  If you updated from an earlier version, quit Oracle once (its icon next to the clock → Quit)
  and open it again.
* **Plain words instead of "exit code 1".** When Windows blocks such a link, Oracle names the
  folder and says how to fix it. Settings → Models and the model picker say "llama.cpp isn't
  running" instead of "No models yet", and that nothing was deleted.
* **No more stale copies of moved models.** A downloaded model whose files are gone (moved or
  deleted by hand) is no longer kept in llama.cpp's list, where loading it would have quietly
  downloaded it all again.
* **"Can't reach Oracle" no longer blames your PC on a Mac.** The screen now says to check the
  computer that runs Oracle (your PC or Mac).
* **Chats on every machine:** "Shown now on" (Settings → Machines) now lists only the machines
  that really show this machine's chats, not every machine that uses its memory or models. A
  machine that shows another one's chats lists that machine's models under its name, and its
  own under "This PC" or "This Mac" (before, the two were the wrong way round). Update both
  machines for these.
* **Honest limits.** The link fix was found on a real PC, but the installer change and the
  new message box were tested with Oracle's own tests only, not on your machines yet.

# What came in 3.1.0

**Big models across your machines use the fast memory first, and Oracle tells you when a
connection is slow.**

## Smart split

A model that runs across machines is a relay race: every word passes through each machine's
part of the model in turn. More machines hold a bigger model; they don't make it faster. So
the fewer machines and the less slow memory a model uses, the quicker it answers.

* **Only what the model needs.** Until now a model too big for one machine was spread over
  everything your other machines lend, in proportion to their free memory. A model that needed
  6 GB more than a Mac mini had would put about a quarter of itself into a PC's ordinary memory
  (RAM, worked by the processor: the slowest place there is), just because it was on offer.
  Now a model gets this machine first, then your other machines' graphics memory (one machine
  if one is enough), and a PC's ordinary memory only for what is still left, and then only
  about as much of it as that takes.
* **A machine on a cable before one on Wi-Fi.** When two machines could help, the one on the
  quicker connection is used first.
* **See what a model uses.** Settings → Models → a model → **Where it runs** names the machines
  it uses now ("Uses this machine first, then Gaming PC's graphics memory.").
* **On by default; one switch to go back.** Settings → Machines → **Use my other machines
  sparingly**. Off: a model spreads over everything that is lent, as in 3.0. If a model gets
  slower or stops loading with it on, switch it off: it then loads exactly as it did in 3.0.
* **Update every machine.** A PC still on 3.0 can only lend its graphics card and its memory
  together, so for it nothing changes until it has 3.1.
* **Honest limits.** This was built from reading how llama.cpp divides a model, and tested
  with Oracle's own tests and a stand-in for llama.cpp. It has not yet run on real machines,
  so no speed-up was measured. How much it helps depends on the model: the gain is where a
  model needed only a little more memory than one machine has. With the context on Auto,
  llama.cpp picks the largest context that fits in what the model is given, so a model that
  now leaves a PC's ordinary memory alone can get a shorter context than before; set a size
  with the Context button if you need more. A context set by hand above 32K (or to the model's
  maximum) needs room Oracle can't count, so such a model is still offered everything, only
  in the better order. A model that already runs keeps its split until it is loaded again
  (**Reload model**).

## Connection check

* **Settings → Machines** now shows, under each machine this one uses, how quick the connection
  to it is: "Quick connection (0.4 ms there and back)" or "Slow connection (6.2 ms there and
  back): this looks like Wi-Fi", with the advice to use a network cable.
* **A model that runs across a slow connection says so** in its details in the model list and
  under **Where it runs** in its settings.
* It is measured every 30 seconds with a bare connection (nothing is sent), and a connection is
  only called slow after a few measurements. "Slow" starts at 2.5 thousandths of a second: a
  cable at home answers in well under one, Wi-Fi rarely under two. Oracle can't see the cable
  itself, so a slow wired network (or a VPN) reads as "looks like Wi-Fi" too.

**Download**
* `Oracle-Setup-v3.3.0.exe`: the Windows installer (recommended). Oracle isn't signed with a
  paid certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v3.3.0-portable.zip`: Windows without an installer; unzip anywhere and run
  `Oracle.exe`. The portable copy tells you about new versions but doesn't install them:
  download the new zip when it says so.
* `Oracle-v3.3.0-macOS.dmg`: the Mac app (Apple silicon, macOS 13 or newer). Drag Oracle to
  Applications (replace the old one). It isn't notarized by Apple (that needs a paid developer
  account), so the first time macOS may say it "could not verify" Oracle: click **Done**, then
  **System Settings → Privacy & Security → Open Anyway**. Step by step: the
  [Mac guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP-MAC.md).
* `Oracle-v3.3.0-macOS.zip`: the same Mac app, which Oracle on a Mac uses to update itself.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later on your PC? It installs this update by itself (**Settings →
About → Updates** shows it). A Mac that has 2.9.0 needs a newer version installed by hand once,
because 2.9.0 closes before it can update itself. Your chats, projects, models, settings and
paired devices are kept. The native iPhone app doesn't need to be built again for this version.
