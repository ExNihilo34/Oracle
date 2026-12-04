<p align="center">
  <img src="oracle/web/icons/icon-192.png" width="96" height="96" alt="Oracle logo">
</p>

<h1 align="center">Oracle</h1>

<p align="center">Your own private AI, running on your PC. Chat from the PC, your iPhone, or anywhere.</p>

<p align="center">
  <img src="docs/images/desktop.png" width="640" alt="Oracle on the PC">
  &nbsp;
  <img src="docs/images/phone.png" width="180" alt="Oracle on an iPhone">
</p>

Oracle makes [llama.cpp](https://github.com/ggml-org/llama.cpp) effortless on Windows. It installs
and updates llama.cpp for you, finds the AI models already on your PC (or downloads good ones that
fit your hardware), and gives you a calm, modern chat app that opens by itself when you sign in.
Everything runs on your own computer: nothing you type is sent to an AI company.

* **Chatting within a minute of turning on your PC.** Oracle starts with Windows, opens the chat
  window right away and loads your last model in the background. You can type immediately; your
  first message is answered as soon as the model is ready.
* **Switch models in one click**, from the model picker in the message box or the tray icon. Oracle
  unloads the old model and loads the new one for you, and remembers your choice.
* **Your iPhone too.** Add Oracle to your iPhone's Home Screen in a few taps, or build the native
  iPhone app with Xcode. Chats are stored on the PC, so every device sees the same history.
* **From anywhere, safely.** With the free [Tailscale](https://tailscale.com) app, your phone
  reaches your PC over a private encrypted network. Oracle is never exposed to the open internet,
  and every new device has to be paired with a one-time code.
* **Works with other apps.** Oracle offers the standard OpenAI-style API, so other chat apps, code
  editors and scripts can use your local models too, each with its own API key.

## Install (Windows 10 or 11)

1. Download **Oracle-Setup-v1.0.0.exe** from the [latest release](https://github.com/ExNihilo34/Oracle/releases/latest).
2. Open it. Windows may say *"Windows protected your PC"* because Oracle is new and not signed by
   a paid certificate: click **More info**, then **Run anyway**.
3. Oracle opens and walks you through three steps: it checks your PC, installs llama.cpp (one
   click; the right version for your graphics card is chosen for you) and helps you pick a model.

Prefer not to install? Use **Oracle-v1.0.0-portable.zip**: unzip it anywhere and run `Oracle.exe`.

## Use it on your iPhone

The step-by-step guide is in **[docs/SETUP.md](docs/SETUP.md)**. In short:

1. Install **Tailscale** on the PC and the iPhone and sign in to both with the same account.
2. In Oracle, open **Settings → Remote access** and choose **Tailscale**.
3. Open **Settings → Connect iPhone** and scan the code with the iPhone's camera.
4. In Safari, tap **Share → Add to Home Screen**. Oracle now opens like an app.

There is also a native iPhone app in [`ios/`](ios/README.md), built with Xcode on a Mac. It is
free to install on your own phone (it needs re-installing every 7 days with a free Apple account).

## Use Oracle from other apps

Many apps can talk to an AI through the "OpenAI API": code editors, scripts, and chat apps that
let you choose your own server. They can use the models on your PC too. Each app gets its own
API key, a password just for that app.

1. On the PC, open **Settings → Connect iPhone**. Under **Other apps**, click **Create an API key**.
2. Give the key a name you'll recognise (for example the app's name) and click **Create key**.
3. Click **Copy** and paste the key into the other app where it asks for an API key. Oracle shows
   the key only once; if you lose it, remove it and create a new one.
4. In the other app, set the **base URL** to the address Oracle shows: `http://127.0.0.1:8484/v1`
   for apps on this PC, or your PC's Tailscale address followed by `/v1` (for example
   `https://my-pc.tail1234.ts.net/v1`) for your other devices. If the app asks for a model
   name, any name works: Oracle uses the model you have selected.

An API key only works with this API: it can't read your chats or change your settings. Your keys
are listed under **Paired devices**, where you can remove one at any time.

## Everyday use

| You want to… | Do this |
| --- | --- |
| Start a new chat | **New chat** at the top of the sidebar, or `Ctrl+Shift+O` |
| Switch models | Click the model name in the message box |
| Free your graphics card (e.g. for a game) | Model picker → **Unload model**, or right-click the tray icon |
| Get more models | Model picker → **Get more models…** |
| Stop a reply | The square button, or `Esc` |
| Quit Oracle | Right-click the tray icon (bottom-right of the screen) → **Quit Oracle** |

## Privacy and security

* The AI runs entirely on your PC. Oracle never sends your chats anywhere.
* llama.cpp only listens on your own PC, protected by a secret key that Oracle keeps to itself.
* Other devices must be paired with a one-time code (valid for 10 minutes). You can see and
  remove paired devices and API keys in **Settings → Connect iPhone**.
* Some things can only be done on the PC itself: connecting new devices, creating API keys,
  changing remote access, installing llama.cpp and adding model folders.
* Remote access uses Tailscale's private network (never "Funnel", which would make it public).

## Troubleshooting

* **"Windows protected your PC" when installing**: click **More info → Run anyway** (see above).
* **The model is slow**: pick a smaller model, or one marked *"Fits your GPU"*.
* **The iPhone can't connect**: make sure Tailscale is switched on on both devices and Oracle is
  running on the PC (look for its icon in the tray).
* **Something else**: **Settings → Logs** shows what Oracle and llama.cpp are doing. Copy the log
  into an issue on this repository.

Your chats and settings are kept in `%LOCALAPPDATA%\Oracle`; uninstalling Oracle leaves them in
place, so reinstalling keeps everything. Uninstalling does turn off Oracle's Tailscale share (the
private address your other devices used to reach it). Tailscale itself, and anything else you share
with it, stays as it is.

## For developers

Oracle is written in Python 3.12 (asyncio + aiohttp) with a plain HTML/CSS/JS web app (no build
step) and a SwiftUI iPhone app.

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m oracle                                   # run from source (tray + window)
python -m oracle --headless --home ./dev-data      # servers only, separate data folder
pytest -q && ruff check .                          # tests and lint
python tools/ui_preview.py --port 8600             # web app with a fake backend (no llama.cpp needed)
python tools/ui_preview.py --remote                # ...as a paired device (or open the page with ?as=device)
python tools/ui_preview.py --unauth                # ...as this PC with "Require pairing on this PC" on
node --test tests/web/*.test.mjs                   # web app unit tests (Node 22)
node tests/web/smoke.mjs                           # web app smoke test (needs Playwright)
python tools/e2e_real.py                           # end-to-end with a real llama.cpp build
```

* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md): how the pieces fit together, the startup path and
  the security model.
* [docs/API.md](docs/API.md): the HTTP API used by the web app and the iPhone app.
* [docs/dev/](docs/dev/): module contracts, the design system and research notes.
* Releases are built by GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)):
  pushing a tag like `v1.0.1` builds and publishes `Oracle-Setup-v1.0.1.exe` and
  `Oracle-v1.0.1-portable.zip`.

Oracle is an independent project. llama.cpp is © the ggml authors (MIT License).
