# Oracle v2.5.1

Oracle is your own private AI on your Windows PC, powered by llama.cpp. Version 2.5.1 makes sure
that after Oracle updates itself, only the new version's window is open. Version 2.5 lets Oracle
**work with files in folders on your PC**: read them, find things in them and, if you allow it,
change them, always asking you first and with Undo. It also has the **Context** button from 2.4.
Everything still runs on your own PC, with no account and nothing to pay for. Nothing has to be
set up again.

**Download**
* `Oracle-Setup-v2.5.1.exe`: the installer (recommended). Oracle isn't signed with a paid
  certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.5.1-portable.zip`: no installer; unzip anywhere and run `Oracle.exe`. The portable
  copy tells you about new versions but doesn't install them: download the new zip when it says
  so.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later? It installs this update by itself (**Settings → About →
Updates** shows it). From an older version, run the new installer over it: there is no need to
uninstall or quit Oracle first, and your chats, projects, models, settings and paired devices
are kept. If you built the native iPhone app, build it again from this release with Xcode.

**What's fixed in 2.5.1**

One window after an update
* **The window from before the update now loads the new version by itself**, also when it shows
  **Settings → About**, where **Install** is clicked. Before, it stayed on the old version's page
  (About still said the old number) while the new Oracle opened a second window next to it.
* **No second window.** The new Oracle waits a few seconds for the window from before to come back
  and opens a new one only if there was none. While an update installs, the window looks for Oracle
  every second, so it is back as soon as the new version runs.
* This takes effect from the next update after 2.5.1: the update *to* 2.5.1 may still leave the
  old window open one last time. Close it with the **×** in its corner.

**What's new in 2.5**

Folders on your PC
* **Settings → Folders** (on the PC): add a folder and choose **Read only** (Oracle can look at
  the files) or **Read and edit** (it can also make, change, move and delete files). Only the PC
  itself can add a folder or allow changes. Whole drives, your whole user folder and Windows'
  own folders can't be shared.
* **In a chat**, the **+** button has a switch for each folder, and a pill shows which are on.
  A project can link folders on its page, so every chat and thread in it can use them.
* Oracle can list a folder, search file names and text, and read text files, PDFs, Word,
  Excel, PowerPoint and EPUB files.
* **It asks first.** Before a change, the reply shows exactly what will change, with **Allow**,
  **Allow all in this reply** and **Don't allow** (also on your iPhone). No answer in 10
  minutes means no. In **Settings → Folders** you can choose to be asked only before deleting.
* **Undo.** Oracle keeps the old version of every change for 7 days; each change in a reply has
  an **Undo** button.
* Native iPhone app (build it again from this release with Xcode): answer Oracle's questions,
  see the change and undo it. Oracle for Android doesn't show these questions yet; there a
  change simply doesn't happen.

For apps that use Oracle's API (2.5)
* New: `"folders"` in `Status.features`, `Status.workFolders`, `/api/workfolders`,
  `POST /api/chats/{id}/steps/{step}/answer`, `folders` on chats and projects, the setting
  `folderAsk`, and folder steps (`kind` "folder", with `diff`, `change`, `undone`).

**New in 2.4** (if you skipped it)

Context size in the message box
* **The Context button** (next to **Council** and **Thinking**) shows how much of the chat the model can see at
  once, for example **16K**. Tap it to choose **Auto** (Oracle picks a size that fits your PC),
  8K, 16K, 32K, 64K, 128K, 256K or **Max**. Only the sizes the model takes are offered, and
  **Max** shows the model's own limit.
* Bigger remembers more of a long chat, a web search or a big file, but uses more memory and can
  be slower. A short help line under each size says what it is good for.
* The size belongs to the model, so it applies to every chat with it. Changing it reloads the
  model (a note says so, and another when it is ready, or if it couldn't load and a smaller size
  is needed). While a reply is being written, the change waits until the reply is finished.
* The same setting is still in **Settings → Models → (a model) → Context size**.

On your phones
* Home Screen app: the Context button too; on a phone it is **+ → Context size**.
* Native iPhone app (build it again from this release with Xcode): the Context button in the
  message box.
* Oracle for Android 1.1.0 (updates itself): **+ → For this model → Context size**.

For apps that use Oracle's API
* Nothing changed for existing apps. New: `"context"` in `Status.features`,
  `contextSetting` and `contextMax` on `Status.model`, and `POST /api/models/context`
  (`{"id", "contextSize"}`: 0 Auto, -1 Max, or tokens), which keeps the model's other settings.
  See the [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

**What's in it**
* Starts with Windows and opens the chat window straight away; type while the model loads.
* Updates itself, and installs and updates llama.cpp for you, picking the right build for your
  graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray, and the context size right next
  to it.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks, the model's "thinking", a Thinking level per chat, and message actions (copy,
  edit, retry, thumbs up or down, delete).
* The Council: several models answer together, in six styles, with the seats you choose.
* Voice typing, voice conversations and Read aloud, all on your PC.
* Web search, Projects with files and instructions, and screen control that asks before every
  action (PC only, off until you switch it on).
* Artifacts, a project chat that starts threads, and a memory Oracle keeps up to date itself.
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale. Every new device is paired with a short-lived code
  shown on the PC (valid for 10 minutes; it works up to three times, so the same code also
  connects the Home Screen app).
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
