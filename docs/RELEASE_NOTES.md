# Oracle v2.2.1

Oracle is your own private AI on your Windows PC, powered by llama.cpp. Version 2.2.1 makes sure
Oracle never pulls the model out from under a reply that is still being written, and brings voice
conversations to a project's page. Nothing has to be set up again.

**Download**
* `Oracle-Setup-v2.2.1.exe`: the installer (recommended). Oracle isn't signed with a paid
  certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.2.1-portable.zip`: no installer; unzip anywhere and run `Oracle.exe`. The portable
  copy tells you about new versions but doesn't install them: download the new zip when it says
  so.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or 2.2.0? It installs this update by itself (**Settings → About → Updates**
shows it). From an older version, run the new installer over it: there is no need to uninstall
or quit Oracle first, and your chats, projects, models, settings and paired devices are kept.
If you built the native iPhone app, build it again from this release with Xcode (see "On the
iPhone" below).

**What's new in 2.2.1**

The model stays put while it works
* **No switching under a reply.** Picking another model, **Unload model**, changing a model's
  settings or **Free GPU memory when idle**, and installing a llama.cpp update now wait until the
  reply being written is finished. A note tells you so ("Oracle will switch to … as soon as the
  reply it is writing is finished"), and the change happens by itself right after. The same goes
  while screen control runs or another app is getting an answer through Oracle's API.
* **A model in use can't be deleted** until its reply is finished.
* **Updates wait for your voice conversation** too, as well as for replies, threads, downloads and
  screen control.
* **Free GPU memory when idle** was already safe: llama.cpp only lets the model sleep when nothing
  has been asked of it for that long, and wakes it by itself for the next message. A reply that is
  stopped or interrupted keeps everything written so far, as before.

Voice
* The message box on a project's page has the sound-wave button too. With **Project chat** chosen,
  the conversation happens in the project chat; with **New chat**, in a new chat of the project
  that is only made once you say something.
* Fixed: a voice conversation started on the new-chat screen kept the microphone on after you went
  to Projects.

Fixes
* A waiting message you were editing could close, or one you had just added could blink away, when
  updates from the PC arrived late.

For apps that use Oracle's API
* `POST /api/models/select` and `POST /api/models/unload` may answer with `"notice"`: the change
  waits until a reply is finished. See the
  [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

**What's in it**
* Starts with Windows and opens the chat window straight away; type while the model loads.
* Updates itself, and installs and updates llama.cpp for you, picking the right build for your
  graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks, the model's "thinking", a Thinking level per chat, and the message actions above.
* Voice typing, voice conversations and Read aloud, all on your PC.
* Web search, Projects with files and instructions, and screen control that asks before every
  action (PC only, off until you switch it on).
* Artifacts, a project chat that starts threads, and a memory Oracle keeps up to date itself.
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale. Every new device is paired with a short-lived code
  shown on the PC.
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
