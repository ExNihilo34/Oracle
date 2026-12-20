# Oracle v2.9.5

Two fixes to how Oracle learns from your thumbs up and down (Settings → Learning):

* **Nothing you rate is skipped any more.** Oracle looks at no more than 10 rated replies at a
  time. When you had given more thumbs down (or retries or corrections) than that since its last
  look, the extra ones were quietly passed over and never learned from. Now the oldest go first,
  the rest wait, and Oracle looks at them the next time it is quiet instead of hours later.
* **"Suggest, I decide" really lets you decide.** With Learning set to "Suggest, I decide", new
  lessons already waited for you to keep them, but Oracle could still throw out a lesson you were
  following without asking.
  Now it only ever drops its own suggestions that you haven't kept; the lessons you follow stay
  until you pause or delete them.

**Download**
* `Oracle-Setup-v2.9.5.exe`: the Windows installer (recommended). Oracle isn't signed with a
  paid certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.9.5-portable.zip`: Windows without an installer; unzip anywhere and run
  `Oracle.exe`. The portable copy tells you about new versions but doesn't install them:
  download the new zip when it says so.
* `Oracle-v2.9.5-macOS.dmg`: the Mac app (Apple silicon, macOS 13 or newer). Drag Oracle to
  Applications (replace the old one). It isn't notarized by Apple (that needs a paid developer
  account), so the first time macOS may say it "could not verify" Oracle: click **Done**, then
  **System Settings → Privacy & Security → Open Anyway**. Step by step: the
  [Mac guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP-MAC.md).
* `Oracle-v2.9.5-macOS.zip`: the same Mac app, which Oracle on a Mac uses to update itself.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later on your PC? It installs this update by itself (**Settings →
About → Updates** shows it). A Mac that has 2.9.0 needs a newer version installed by hand once,
because 2.9.0 closes before it can update itself. Your chats, projects, models, settings and
paired devices are kept. The native iPhone app doesn't need to be built again for this version.
