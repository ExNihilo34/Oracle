# Oracle v2.9.6

**A Reload model button, and no more "Compute error" from a model too big for the machine.**

* **Reload model.** In the model picker (under the list) and in Settings → Models → Memory. It
  unloads the model and loads it again, fresh. Use it after you pair a machine in Settings →
  Machines, so a big model spreads over the machines now paired. A model you use from another
  machine reloads there. While a reply is being written, the reload waits until it's finished.
* **Pairing now counts at the next load from another machine too.** When the MacBook Air used
  the Mac mini's model, the mini kept the model list it had before the PC was paired, so the
  model still ran on the mini alone. The mini now brings it up to date before it loads a model
  for another machine.

* **Too big? Oracle says so before it starts.** A model that needs more memory than the machine
  has for models (with what your other machines lend it) used to load anyway, start answering,
  and stop partway with "The model stopped with an error: Compute error." Now Oracle refuses to
  load it and says why, how much memory it needs, and what to do: pick a smaller model, or pair
  your other machines so they lend their memory (Settings → Machines). This also holds when
  another machine asks for the model through Machines. To try anyway, set **Where it runs** to
  **This machine** in Settings → Models.
* **"Compute error" in plain words.** If llama.cpp still stops partway, Oracle now explains that
  the machine most likely ran out of memory (or a machine lending memory dropped off the
  network), and what to try.

**Download**
* `Oracle-Setup-v2.9.6.exe`: the Windows installer (recommended). Oracle isn't signed with a
  paid certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.9.6-portable.zip`: Windows without an installer; unzip anywhere and run
  `Oracle.exe`. The portable copy tells you about new versions but doesn't install them:
  download the new zip when it says so.
* `Oracle-v2.9.6-macOS.dmg`: the Mac app (Apple silicon, macOS 13 or newer). Drag Oracle to
  Applications (replace the old one). It isn't notarized by Apple (that needs a paid developer
  account), so the first time macOS may say it "could not verify" Oracle: click **Done**, then
  **System Settings → Privacy & Security → Open Anyway**. Step by step: the
  [Mac guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP-MAC.md).
* `Oracle-v2.9.6-macOS.zip`: the same Mac app, which Oracle on a Mac uses to update itself.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later on your PC? It installs this update by itself (**Settings →
About → Updates** shows it). A Mac that has 2.9.0 needs a newer version installed by hand once,
because 2.9.0 closes before it can update itself. Your chats, projects, models, settings and
paired devices are kept. The native iPhone app doesn't need to be built again for this version.
