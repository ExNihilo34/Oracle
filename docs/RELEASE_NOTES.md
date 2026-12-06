# Oracle v2.0.0

Oracle is your own private AI on your Windows PC, powered by llama.cpp. Version 2.0 gives the
model tools: it can search the web, work with your files in Projects and, if you allow it, use
the PC's mouse and keyboard. Everything still runs on your own PC, with no account and nothing
to pay for. Nothing has to be set up again.

**Download**
* `Oracle-Setup-v2.0.0.exe`: the installer (recommended). Oracle isn't signed with a paid
  certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.0.0-portable.zip`: no installer; unzip anywhere and run `Oracle.exe`. Like the
  installed app it starts with Windows and keeps your chats and settings in
  `%LOCALAPPDATA%\Oracle`, not in its own folder. Before you delete it, set **Settings → Remote
  access** to **Off**, switch off **Start with Windows** in **Settings → General** and quit
  Oracle from the tray icon
  ([details](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md#removing-a-portable-copy)).
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 1.0? Run the new installer over it: there is no need to uninstall or quit
Oracle first, and your chats, models, settings and paired devices are kept. The Home Screen app
on your iPhone updates itself. If you built the native iPhone app, build it again from this
release with Xcode to get the new features (see "On the iPhone" below).

**What's new in 2.0**

Tools for the model
* **Web search.** **+** in the message box → **Web search** lets the model look things up and
  read web pages, and its answer lists the pages it used. It needs no account and no key: it
  asks DuckDuckGo, Mojeek and Wikipedia, or your own SearXNG if you have one. Only the search
  words and the pages the model opens leave your PC, never your chat. **Settings → Tools** can
  switch it on for every new chat.
* **Projects.** **Projects** in the sidebar keeps files and instructions together, like a
  folder the model can read: PDF, Word, Excel, PowerPoint, e-books, web pages and text files.
  Chats started in a project know its files. The files stay on your PC. Projects work on the
  iPhone too.
* **Screen control (PC only, off until you switch it on).** The model can use the mouse and
  keyboard to do a task on the PC. It asks before every single action: a bar at the top of the
  screen shows what it wants to do, `F8` allows it, `F9` skips it and `Esc` stops everything. To
  switch it on, go to **Settings → Tools → Screen control**, run **Check this PC** and **Test
  this model**, then choose **+** → **Screen control** in a chat. A phone or any other device can
  never start it or say yes to an action. It is slow and works best with large models; don't use
  it for banking, shopping or passwords.

Chatting
* **Thinking level.** The **Thinking** button next to the model name chooses how much a model
  that can think does so before it answers: Auto, Off, Low, Medium or High.
* **Send while it answers.** Type your next message while a reply is being written: it waits
  above the message box and goes out by itself when the reply is done. **Send now** stops the
  reply and sends it at once; the pencil changes it and the **×** removes it. This works from
  the iPhone too.
* Replies appear letter by letter at a quick, even pace.
* **Use a model you already have.** First-run setup no longer insists on a download: choose
  **Use a model I already have** to point Oracle at the model files on your PC, or download a
  new one.

On the PC
* **Remote access keeps your other programs' Tailscale addresses.** If another program already
  uses the PC's Tailscale address, Oracle asks first: **Keep both** gives Oracle its own address
  ending in `:8443` and leaves the other program's alone; **Replace** gives the address to
  Oracle. Something another program shares publicly through Tailscale Funnel is never touched.
* **Save a test report** (**Settings → About**) checks what only your PC can tell: whether the
  loaded model can use tools and think, whether web search answers and whether screen control
  can work. After a few minutes a text file appears on your Desktop; it holds no chats. If the
  Desktop can't be written to, the message says where the file went instead.
* Web search checks a site's security certificate the way Windows itself does, so a site that
  opens in your browser also opens for the model.

On the iPhone
* Native app (build it again from this release with Xcode): web search, Projects, the Thinking
  button and sending while it answers, with the pages each answer used. It shows when the PC is
  using screen control and can stop it, but never sees the screen, what is typed or the model's
  thinking during it.
* The native app from 1.0 keeps working with Oracle 2.0. It only shows a message that waited
  above the message box after you open the chat again, so it is worth rebuilding.
* Home Screen app: everything above, with larger buttons and text fields on a phone.

For apps that use Oracle's API
* From another device (with an API key), pictures must be sent as the picture itself (a
  `data:` address), not as a web link. Apps on the PC itself are not affected. Oracle's API
  otherwise works as in 1.0 and only gained new parts; they are described in the
  [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

Security
* Text from the web, a file or the screen is marked as outside text, so a page can't pose as
  you or as Oracle.
* The model's tools can only reach the public internet, never your PC, your home network or
  your Tailscale devices.
* While the model controls the screen, Oracle accepts no changes from anywhere (only **Stop**),
  it refuses to type any address of this PC in any spelling, and it doesn't act if the window
  changed between its question and your yes.

**What's in it**
* Starts with Windows and opens the chat window straight away; type while the model loads.
* Installs and updates llama.cpp for you, picking the right build for your graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks and the model's "thinking".
* Web search, Projects and screen control, as above.
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale. Every new device is paired with a short-lived code
  shown on the PC (valid for 10 minutes; it works up to three times, so the same code also
  connects the Home Screen app).
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
