# Oracle v2.1.1

Oracle is your own private AI on your Windows PC, powered by llama.cpp. Version 2.1.1 teaches
Oracle to **update itself**: from now on, new versions arrive on their own, without visiting
GitHub or running an installer by hand. Nothing else changes, and nothing has to be set up again.

**Download**
* `Oracle-Setup-v2.1.1.exe`: the installer (recommended). Oracle isn't signed with a paid
  certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.1.1-portable.zip`: no installer; unzip anywhere and run `Oracle.exe`. The portable
  copy tells you about new versions but doesn't install them (there is nothing installed to
  update): download the new zip when it says so.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle? Run the new installer over it one last time: there is no need to uninstall
or quit Oracle first, and your chats, projects, models, settings and paired devices are kept.
After this, Oracle installs its updates by itself.

**What's new in 2.1.1**

Oracle updates itself
* **Automatic updates.** A few minutes after it starts, and every few hours after that, Oracle
  asks GitHub whether a newer version is out. When one is, Oracle downloads it in the background
  and installs it the next time it has nothing to do for ten minutes: no reply being written, no
  thread at work, no download, no screen control. Oracle closes, updates and opens again by
  itself; that takes about half a minute. Your chats, projects, models and settings stay exactly
  as they are.
* **Checked before it runs.** Every download is checked three ways before Oracle runs it: its
  size, its checksum against the release's `SHA256SUMS.txt`, and the checksum GitHub itself
  records for the file. A file that doesn't match is deleted, never run. Oracle only downloads
  from GitHub.
* **You stay in charge.** **Settings → About → Updates** shows your version, what's new in the
  next one (the release notes), and a **Check now** button. Choose **Install updates:
  Automatically** (the default), **Ask me** (Oracle downloads the update and lets you pick the
  moment: **Install update**) or **Off**.
* **Safe to go back.** If something works less well after an update, **Go back to 2.x.x** in the
  same place reinstalls the version you had, and Oracle doesn't install the newer one again by
  itself until you say so. If an update ever fails half way, Windows Setup puts the old files
  back and Oracle opens again as it was.
* **Pages follow along.** An Oracle window that was open during an update loads the new version
  by itself (or offers **Reload** if you were typing). A note says "Oracle was updated to …"
  with a link to what's new.
* **On your iPhone**, Settings → About says when a new version is on its way to your PC.
  Installing is only ever started on the PC itself, because it restarts Oracle.

For apps that use Oracle's API
* New, and nothing changed: `GET /api/app-update` and `POST /api/app-update/check | install |
  rollback | skip`, and `appUpdate` in the status. See the
  [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

**What's in it**
* Starts with Windows and opens the chat window straight away; type while the model loads.
* Updates itself, and installs and updates llama.cpp for you, picking the right build for your
  graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks, the model's "thinking" and a Thinking level per chat.
* Web search, Projects with a project chat, threads, artifacts and memory, and screen control
  that asks before every action (PC only, off until you switch it on).
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale. Every new device is paired with a short-lived code
  shown on the PC.
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
