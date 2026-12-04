# Oracle v1.0.0

The first release of Oracle: your own private AI on your Windows PC, powered by llama.cpp.

**Download**
* `Oracle-Setup-v1.0.0.exe`: the installer (recommended). Windows may show "Windows protected
  your PC" because Oracle isn't signed with a paid certificate: click **More info → Run anyway**.
* `Oracle-v1.0.0-portable.zip`: no installation; unzip anywhere and run `Oracle.exe`.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

**What's in it**
* Starts with Windows and opens the chat window straight away; type while the model loads.
* Installs and updates llama.cpp for you, picking the right build for your graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks and the model's "thinking".
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale, with one-time pairing codes for every new device.
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
