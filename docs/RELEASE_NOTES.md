# Oracle v2.1.0

Oracle is your own private AI on your Windows PC, powered by llama.cpp. Version 2.1 makes
Projects work by themselves: a project has a chat of its own that hands work to threads, the
model can write pages and documents that open beside the chat, and Oracle keeps a memory that it
updates itself. Everything still runs on your own PC, with no account and nothing to pay for.
Nothing has to be set up again.

**Download**
* `Oracle-Setup-v2.1.0.exe`: the installer (recommended). Oracle isn't signed with a paid
  certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.1.0-portable.zip`: no installer; unzip anywhere and run `Oracle.exe`. Like the
  installed app it starts with Windows and keeps your chats and settings in
  `%LOCALAPPDATA%\Oracle`, not in its own folder. Before you delete it, set **Settings → Remote
  access** to **Off**, switch off **Start with Windows** in **Settings → General** and quit
  Oracle from the tray icon
  ([details](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md#removing-a-portable-copy)).
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle? Run the new installer over it: there is no need to uninstall or quit
Oracle first, and your chats, projects, models, settings and paired devices are kept. The Home
Screen app on your iPhone updates itself. If you built the native iPhone app, build it again
from this release with Xcode (see "On the iPhone" below).

**What's new in 2.1**

Projects that work by themselves
* **A chat for the whole project.** Open a project and type what you need in the box at the top.
  The project chat answers, or splits the work into **threads** and starts them by itself.
* **Threads.** A thread is a chat that works through one task on its own: it keeps a checklist
  you can watch, saves what it finds, writes its results, and reports back to the project chat
  when it is done. If it needs a decision it asks, with buttons for the answers. Threads work
  one after another, because your PC runs one model at a time, and a message you send anywhere
  always goes first. The project page sorts them into **Needs you**, **At work** and
  **Finished**; **Stop**, **Run again**, **Mark as done** and **New thread** are there too.
  Closing Oracle loses nothing: threads go on where they were.
* **Library.** Everything a project's chats and threads made, in one list on the project page.
* This needs a model that can use tools. Large models (27B and up) plan and finish such work
  far better than small ones; a small model may need more of your help.

Artifacts
* When you ask for something to keep (a web page, a document, a small program, a drawing), the
  model writes it as an **artifact**. It opens beside the chat with a live **Preview** and its
  **Code**. You can edit it, copy it, download it as a file and go back through its versions;
  ask for a change and you get a new version.
* A preview runs closed off: it cannot reach Oracle, your files or the internet.
* **Settings → Tools → Artifacts** switches this off.

Memory
* **Oracle remembers.** It keeps notes about you and how you like things done, reads them
  before every answer, and updates them by itself after a chat while the PC is idle. The notes
  are Oracle's, not a model's: switch to another model and they are all still there.
* **Each project has a memory of its own** that all its chats and threads share, so a later
  thread knows what an earlier one found out, also after you changed the model.
* **You can read and change all of it.** **Settings → Memory → View and edit** shows every
  note; change, add or delete them, see what was learned lately and from which chat, save a
  copy, or clear everything. **Remember across chats** switches the memory off; **Learn from
  chats** only stops Oracle from adding to it by itself.
* Oracle learns only from what you wrote yourself, never from a web page or a file, and the
  notes are plain text files on your PC that never leave it.

Look
* **The Matrix animation is back in the app.** Falling green glyphs around the chat and on the
  new-chat screen, never behind text. **Settings → General → Background animation**: **Off**,
  **Quiet** or **Full**. It stays still if Windows is set to reduce motion.

On the iPhone
* Home Screen app: everything above, including the project chat, threads, artifacts and the
  memory window, laid out for a phone.
* Native app (build it again from this release with Xcode): a project shows its own chat and
  its threads with their state, and you can read them, answer their questions and write to
  them. Artifacts appear as their text; the side panel, the library and the memory window are
  in the Home Screen app.
* The native app from 2.0 keeps working. It lists project chats and threads among your other
  chats, so it is worth rebuilding.
* A phone can start and steer threads, but screen control stays on the PC only, and a thread or
  a project chat can never use the mouse and keyboard.

For apps that use Oracle's API
* Nothing changed for existing apps; 2.1 only added parts (artifacts, memory, threads). They are
  described in the [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

**What's in it**
* Starts with Windows and opens the chat window straight away; type while the model loads.
* Installs and updates llama.cpp for you, picking the right build for your graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks, the model's "thinking" and a Thinking level per chat.
* Web search, Projects with files and instructions, and screen control that asks before every
  action (PC only, off until you switch it on).
* Artifacts, threads and memory, as above.
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale. Every new device is paired with a short-lived code
  shown on the PC (valid for 10 minutes; it works up to three times, so the same code also
  connects the Home Screen app).
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
