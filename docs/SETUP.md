# Setting up Oracle, step by step

This guide assumes no technical background. Each part takes a few minutes.

* [1. Install Oracle on your PC](#1-install-oracle-on-your-pc)
* [2. Use Oracle on your iPhone, at home or anywhere](#2-use-oracle-on-your-iphone-at-home-or-anywhere)
* [3. Optional: the native iPhone app](#3-optional-the-native-iphone-app)
* [4. Optional: use Oracle from other apps](#4-optional-use-oracle-from-other-apps)
* [5. Good to know](#5-good-to-know)

## 1. Install Oracle on your PC

1. Go to the [latest release](https://github.com/ExNihilo34/Oracle/releases/latest) and download
   **Oracle-Setup-v1.0.0.exe** (the number may be higher).
2. Open the file. Because Oracle is new and not signed with a paid certificate, Windows shows
   *"Windows protected your PC"*. Click **More info**, then **Run anyway**. Oracle installs just
   for you; it does not need administrator rights.
3. Oracle opens a welcome screen:
   * **Your PC**: Oracle shows the graphics card and memory it found.
   * **Install llama.cpp**: click **Install**. Oracle downloads the right version for your
     graphics card (about 1–2 minutes). If it asks for the *Microsoft Visual C++ runtime*, click
     the link it shows, install it, and click **Try again**.
   * **Choose a model**: Oracle lists models already on your PC (it looks in your Downloads,
     Models and LM Studio folders) and good models to download, each marked with how well it will
     run on your PC. Pick one marked **Fits your GPU** if you can.
4. That's it. From now on Oracle starts when you sign in to Windows and opens the chat window.
   You'll find its icon in the tray at the bottom-right of the screen (click **^** if it's hidden).

> **What "loading" means.** A model has to be copied into your graphics card's memory before it
> can answer. Oracle does this in the background while you start typing; the message box shows the
> progress. Switching models repeats this, which takes a few seconds to a minute depending on size.

## 2. Use Oracle on your iPhone, at home or anywhere

Your iPhone reaches the PC through **Tailscale**, a free app that links your own devices with a
private, encrypted connection. Nothing is opened to the public internet.

### 2a. Install Tailscale (once)

1. **On the PC**: download Tailscale from [tailscale.com/download/windows](https://tailscale.com/download/windows),
   install it, and sign in (a Google, Microsoft or Apple account works).
2. **On the iPhone**: install **Tailscale** from the App Store, open it, sign in with the **same
   account**, and allow it to add a VPN configuration when asked.
3. Both devices now appear in the Tailscale app. Leave Tailscale switched on.

### 2b. Turn on remote access in Oracle (once)

1. In Oracle on the PC, open **Settings → Remote access** and choose **Tailscale (recommended)**.
2. The first time, Tailscale needs your permission to give your PC a secure web address. Oracle
   shows an **Open Tailscale settings** button: click it, sign in if asked, and confirm. (Tailscale
   publishes the PC's name, such as `my-pc`, in a public list of web certificates; this is
   normal and reveals nothing else.)
3. Oracle now shows your PC's private address, something like
   `https://my-pc.tail1234.ts.net`. Only your own Tailscale devices can open it.

### 2c. Connect the iPhone (once per device)

1. In Oracle on the PC, open **Settings → Connect iPhone**. A QR code and a code like
   `ABCD-EFGH` appear (valid for 10 minutes).
2. On the iPhone, open the **Camera** and point it at the QR code. Tap the link that appears.
   Safari opens Oracle and connects automatically.
3. Tap the **Share** button (the square with an arrow), then **Add to Home Screen**, then **Add**.
4. Open Oracle from the Home Screen. It connects itself with the same code, so do this within the
   10 minutes. If the code has expired, make a new one on the PC and type it in.

You can now chat from anywhere with an internet connection, as long as the PC is on, Oracle is
running and Tailscale is on on both devices. Replies keep being written on the PC even if you
lock the phone; open the chat again to see the rest.

**No Tailscale?** At home you can choose **Home Wi-Fi only** in *Settings → Remote access*
instead. It works only on the same Wi-Fi network as the PC and uses a plain (unencrypted)
connection, so Tailscale is the better choice.

## 3. Optional: the native iPhone app

The folder [`ios/`](../ios/README.md) contains a native iPhone app with the same features as the
Home Screen app. Building it needs a Mac with Xcode (free from the Mac App Store). The full steps
are in [ios/README.md](../ios/README.md); in short:

* **Free**: sign in to Xcode with your Apple ID, plug in the iPhone, turn on *Developer Mode* on
  the iPhone, and press **Run**. Apps installed this way stop opening after **7 days**; plug in
  and press Run again to refresh them.
* **Paid** ($99 per year, Apple Developer Program): install through TestFlight and keep each build
  for 90 days. Not needed for personal use.

## 4. Optional: use Oracle from other apps

Many apps can talk to an AI through the "OpenAI API": code editors, scripts, and chat apps that
let you choose your own server. They can use the models on your PC too. You give each app its own
**API key**, a password just for that app.

1. In Oracle on the PC, open **Settings → Connect iPhone**. Under **Other apps**, click
   **Create an API key**.
2. Type a name you'll recognise later, such as the app's name, and click **Create key**.
3. Oracle shows the new key. Click **Copy** and paste it into the other app where it asks for an
   API key. **Oracle shows the key only this once.** If you lose it, remove it (see below) and
   create a new one.
4. In the other app, set the **base URL** (sometimes called "server address" or "endpoint") to
   the address Oracle shows under **Base URL**:
   * **On this PC**: `http://127.0.0.1:8484/v1`
   * **From your other devices**: your PC's Tailscale address followed by `/v1`, for example
     `https://my-pc.tail1234.ts.net/v1` (remote access must be on).
5. If the app asks for a model name, any name works: Oracle answers with the model you have
   selected.

An API key only works with this API. It can't read your chats, see your settings or connect
other devices. Your keys are listed with your other devices under **Paired devices**; remove a key
there and it stops working at once.

## 5. Good to know

* **Quitting**: right-click the tray icon → **Quit Oracle**. Closing the chat window keeps Oracle
  running so your phone can still reach it.
* **Gaming or video editing**: model picker → **Unload model** frees your graphics card's memory.
  Pick the model again when you're done.
* **More models**: model picker → **Get more models…**. You can also paste any model from
  Hugging Face in the form `user/repo:Q4_K_M`.
* **Starting with Windows**: on by default; switch it off in **Settings → General** or from the
  tray menu.
* **Paired devices**: listed in **Settings → Connect iPhone**, together with your API keys. Remove
  any device or key you no longer use; a device will need a new code to connect again.
* **Changes only the PC can make**: connecting new devices, creating API keys, changing remote
  access, installing llama.cpp and adding model folders. Your iPhone can still chat, switch
  models and change everyday settings.
* **Where things are kept**: chats and settings in `%LOCALAPPDATA%\Oracle`, downloaded models in
  `%USERPROFILE%\.cache\huggingface`. Uninstalling Oracle (Windows Settings → Apps) keeps both, so
  reinstalling picks up where you left off. Delete those folders to remove them for good.
* **Uninstalling and Tailscale**: uninstalling Oracle also turns off its Tailscale share, so your
  PC's private Oracle address stops working. Tailscale itself, and anything else you share with
  it, stays as it is.
* **Help**: **Settings → Logs** shows what Oracle and llama.cpp are doing. Copy it into an issue
  on GitHub if something goes wrong.
