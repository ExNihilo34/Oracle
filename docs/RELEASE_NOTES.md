# Oracle v1.0.1

Oracle is your own private AI on your Windows PC, powered by llama.cpp. This release fixes the
problems found in 1.0.0; nothing has to be set up again.

**Download**
* `Oracle-Setup-v1.0.1.exe`: the installer (recommended). Oracle isn't signed with a paid
  certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v1.0.1-portable.zip`: no installer; unzip anywhere and run `Oracle.exe`. Like the
  installed app it starts with Windows and keeps your chats and settings in
  `%LOCALAPPDATA%\Oracle`, not in its own folder. Before you delete it, set **Settings → Remote
  access** to **Off**, switch off **Start with Windows** in **Settings → General** and quit
  Oracle from the tray icon
  ([details](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md#removing-a-portable-copy)).
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 1.0.0? Run the new installer over it: there is no need to uninstall or
quit Oracle first, and your chats, models, settings and paired devices are kept. If you built
the native iPhone app, build it again from this release with Xcode to get its fixes.

**What's new in 1.0.1**

Chatting and models
* Switching models is dependable: Oracle waits until the old model has left memory before it
  loads the new one, and when you pick two models in a row you end up with the last one. A model
  you stopped while it was loading is no longer shown as failed.
* A chat that contains a picture can be continued with a model that can't see pictures.
* When a chat has grown past what the model can keep in view, the reply that was cut short now
  says so and tells you what to do.
* Stop works in the very moment a reply starts, and a chat no longer gets stuck "writing".
* A message sent while a chat is still opening is no longer lost, and attached pictures come
  back into the message box when sending fails.
* A reply keeps arriving after a connection that went quiet (a phone changing networks, a PC
  that was asleep), and an open chat catches up with what you wrote on another device.
* A model download that stops shows why, with **Continue download** and **Delete partial files**.
* Oracle recognises the newest llama.cpp builds, and starts llama.cpp on another port when a
  different program has taken the one it picked.

On the PC
* Quitting Oracle no longer ends with an error message.
* While remote access is on, Oracle keeps a plugged-in PC from going to sleep by itself, so your
  iPhone can still reach it (**Settings → Remote access → Keep this PC awake**).
* Setup and the uninstaller close a running Oracle themselves instead of stopping with "Oracle
  is currently running".
* Uninstalling Oracle and installing the same version again no longer switches **Start with
  Windows** off.
* When Oracle can't start, the message says why and what to do; a settings file that got damaged
  is set aside instead of keeping Oracle from starting.
* First-run setup explains an install problem, links to Microsoft's download when the Visual C++
  runtime is missing, and can show the log. When llama.cpp is installed but couldn't start,
  **Try again** starts it once you have put the cause right.
* The small tray and taskbar icons are sharper.

On the iPhone
* Home Screen app: buttons are easier to hit, setup fits the screen, and a notice no longer
  covers the message box.
* Native app: a reply with unusual line-break characters no longer hangs, the progress bar moves
  while a model loads, VoiceOver can close the chat list, and the keyboard goes away after you
  choose a search result.
* Native app: signing out while the PC can't be reached now tells you to remove the iPhone on the
  PC, and the app no longer keeps a second copy of its sign-in.

Security
* A browser paired on the PC itself gets a sign-in that only works from that PC.
* Oracle makes sure it is talking to its own llama.cpp before it sends llama.cpp's secret key.

Also: keyboard and screen-reader improvements in Settings, a longer **Undo** after deleting a
chat, a note about what a log can contain before you share it, and a guide to updating and
removing Oracle in the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).

**What's in it**
* Starts with Windows and opens the chat window straight away; type while the model loads.
* Installs and updates llama.cpp for you, picking the right build for your graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks and the model's "thinking".
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale. Every new device is paired with a short-lived code
  shown on the PC (valid for 10 minutes; it works up to three times, so the same code also
  connects the Home Screen app).
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
