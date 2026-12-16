# Oracle v0.1.0

Oracle is your own private AI on your own computers, powered by llama.cpp. It started as a
copy of Oracle and keeps every one of Oracle's features (chat, model switching, the iPhone app,
remote access through Tailscale, web search, Projects, memory, artifacts, threads, voice typing,
Oracle's voice, screen control, the OpenAI-style API). Version 0.1 adds the Mac: Oracle now
runs on **Windows and macOS** (Apple silicon). Joining several computers into one AI comes next.

Oracle uses its own data folder and its own ports (8484 and 8485), so it can run next to
Oracle on the same PC without either one noticing the other.

**Download**
* `Oracle-Setup-v0.1.0.exe`: the Windows installer. Oracle isn't signed with a paid
  certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**. If
  Windows shows "Windows protected your PC" when you open it, click **More info → Run anyway**.
* `Oracle-v0.1.0-portable.zip`: Windows without an installer; unzip anywhere and run
  `Oracle.exe`.
* `Oracle-v0.1.0-macOS.zip`: the Mac app. Unzip it, drag **Oracle** into **Applications**
  and open it. The first time, macOS says it can't check the app: open **System Settings →
  Privacy & Security**, scroll down and click **Open Anyway** (see docs/SETUP-MAC.md).
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

**On the Mac**
* Oracle lives in the menu bar (the icon at the top right), like the tray icon on Windows,
  and opens its chat window in Chrome, Edge or Brave as an app window, or in your default browser.
* llama.cpp's Mac build uses the Apple GPU (Metal) and the Mac's shared memory.
* Voice typing comes built in (whisper.cpp with Metal): nothing extra to download but the voice
  model.
* Screen control asks for two permissions the first time (Accessibility and Screen Recording) and
  maps Windows shortcuts to the Mac's: Ctrl becomes Command, Alt becomes Option.
* Automatic updates are Windows-only for now: on a Mac, download the new zip when Oracle says
  there is one.
