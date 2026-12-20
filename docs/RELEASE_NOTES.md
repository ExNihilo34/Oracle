# Oracle v2.9.4

Two changes to how Oracle counts memory for models:

* **On a PC, Settings → Machines now shows all the memory a model can use**: the graphics card
  plus about 70% of the computer's memory (RAM), which llama.cpp uses once the card is full. A PC
  with an 8 GB card and 32 GB of RAM now shows about 30 GB (8 GB graphics card + 22 GB memory)
  instead of 8 GB. The part on the RAM runs slower than the part on the card.
* **Models that only just fit are no longer blocked.** When there isn't room for a model's usual
  conversation memory, but there is for the shortest one llama.cpp allows (16,000 tokens), Oracle
  now lets you pick it and says **Only just fits**: chats can't grow as long, and on a Mac there is
  little memory left for other apps while it runs, so close what you don't need.

**Download**
* `Oracle-Setup-v2.9.4.exe`: the Windows installer (recommended). Oracle isn't signed with a
  paid certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.9.4-portable.zip`: Windows without an installer; unzip anywhere and run
  `Oracle.exe`. The portable copy tells you about new versions but doesn't install them:
  download the new zip when it says so.
* `Oracle-v2.9.4-macOS.dmg`: the Mac app (Apple silicon, macOS 13 or newer). Drag Oracle to
  Applications (replace the old one). It isn't notarized by Apple (that needs a paid developer
  account), so the first time macOS may say it "could not verify" Oracle: click **Done**, then
  **System Settings → Privacy & Security → Open Anyway**. Step by step: the
  [Mac guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP-MAC.md).
* `Oracle-v2.9.4-macOS.zip`: the same Mac app, which Oracle on a Mac uses to update itself.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later on your PC? It installs this update by itself (**Settings →
About → Updates** shows it). A Mac that has 2.9.0 needs a newer version installed by hand once,
because 2.9.0 closes before it can update itself. Your chats, projects, models, settings and
paired devices are kept. The native iPhone app doesn't need to be built again for this version.
