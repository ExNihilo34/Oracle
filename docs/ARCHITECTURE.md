# Oracle architecture (v1.0.0)

Oracle is a Python app for Windows that makes llama.cpp feel like a polished chat app:

* **Prompt in under 60 seconds after turning the PC on.** Oracle starts at login, opens its chat
  window at once (you can type while the model is still loading) and loads the last model you used.
* **One-click model switching** from the chat window, the iPhone, or the tray icon.
* **Private access from anywhere** through Tailscale (a free private network between your own
  devices). Nothing is opened to the public internet. Every device other than the PC must be
  paired once with a code.
* **iPhone**: a Home Screen web app (free, works today) and a native SwiftUI app (Xcode project
  in `ios/`, needs a Mac to install).
* **Look and feel**: professional, modern and understated: a calm dark theme with a quiet
  phosphor-green accent as the Matrix nod (design tokens in docs/dev/WEB_UI.md), and a chat layout
  modeled on the Claude app (sidebar of chats, centered composer, model picker in the composer,
  rich markdown, collapsible "thinking"). Oracle uses its own name, logo and artwork.

## Big picture

```
 iPhone (web app or native app) ──Tailscale (HTTPS, private)──┐
                                                               │ tailscale serve
 PC: Edge app window / browser ────────────────────────────────┤ → 127.0.0.1:8484
                                                               ▼
                    ┌──────────────────── Oracle (Python, asyncio + aiohttp) ─────────────────┐
                    │ gateway: auth, pairing, /api/*, /v1/* proxy, web app (oracle/web)       │
                    │ chats: history on the PC + background generation, resumable streams    │
                    │ models: folder scan, GGUF metadata, catalog, presets                    │
                    │ engine: downloads the right llama.cpp build (CUDA / Vulkan / CPU ...)   │
                    │ llamasrv: runs llama-server in router mode, talks to it                 │
                    │ remote: Tailscale serve on/off, LAN option                              │
                    │ tray + winsys: tray icon, start at login, open window, single instance  │
                    └───────────────────────────────┬────────────────────────────────────────┘
                                                    │ http://127.0.0.1:<free port> + secret key
                                                    ▼
                    llama-server router (--models-preset presets.ini --models-max 1)
                    → one child llama-server per loaded model (killed with the router's Job Object)
```

* llama.cpp's own **Llama Chat** UI stays available on the PC at `http://127.0.0.1:8485`
  (a loopback-only proxy that adds the secret key).
* llama-server only listens on 127.0.0.1 and always requires a key only Oracle knows
  (`--api-key-file`).

## Why router mode

llama-server (b7218+, Dec 2025) has a router mode: started without `-m`, it lists models from a
preset INI (`--models-preset`) and the Hugging Face cache, loads/unloads them on request
(`POST /models/load|unload`), downloads new ones (`POST /models`), streams progress
(`GET /models/sse`) and routes each OpenAI request by its `"model"` field. `--fit` (on by
default) picks GPU layers and context to fit the GPU. Oracle writes the preset INI from what it
finds on disk plus your per-model settings. See `docs/dev/research/llamacpp-server.md`.

## Folders (Windows)

| What | Where |
|---|---|
| Program (installer) | `%LOCALAPPDATA%\Programs\Oracle\Oracle.exe` (PyInstaller one-folder build) |
| Data | `%LOCALAPPDATA%\Oracle\` (`config.json`, `devices.json`, `presets.ini`, `internal.key`, caches) |
| Chats | `%LOCALAPPDATA%\Oracle\chats\<id>.json` |
| Logs | `%LOCALAPPDATA%\Oracle\logs\` |
| llama.cpp builds | `%LOCALAPPDATA%\Oracle\engine\<tag>-<backend>\` |
| Downloaded models | llama.cpp's cache = Hugging Face hub cache (`%USERPROFILE%\.cache\huggingface\hub` unless `LLAMA_CACHE`/`HF_HOME` say otherwise) |
| Your own GGUF files | folders in Settings (defaults: `%USERPROFILE%\Models`, `%USERPROFILE%\.lmstudio\models`, `%USERPROFILE%\Downloads`) |

`ORACLE_HOME` overrides the data folder (tests, portable use). Linux/macOS run headless (no tray)
for development and CI.

## Startup sequence (the 60-second promise)

1. Windows login runs `Oracle.exe --autostart` (HKCU `Run` value `Oracle`).
2. Single-instance check (named mutex `Local\OracleLocalAI`). A second copy opens the window and exits.
3. Load `config.json`, start the gateway on 127.0.0.1:8484 **immediately**.
4. Open the chat window (Edge `--app` window, else the default browser). The page works at once;
   a message typed before the model is ready is queued and sent automatically.
5. Write `presets.ini` from the cached model list, start the llama-server router, wait for
   `/health`, then `POST /models/load` the last-used model.
6. In the background: refresh hardware info, rescan model folders (rewrite presets +
   `GET /models?reload=1` only if something changed), check Tailscale, check for llama.cpp
   updates (once a day).

## Security model

* Gateway listens on 127.0.0.1 only (plus 0.0.0.0 in the optional "Home network" mode).
* Remote access = `tailscale serve` (tailnet-only HTTPS). Never Tailscale Funnel.
* **Local trust**: a request counts as "this PC" only if it comes from a loopback address, its
  Host header is `127.0.0.1:<port>`, `localhost:<port>` or `[::1]:<port>`, and it has none of
  `X-Forwarded-For`, `X-Forwarded-Host`, `X-Forwarded-Proto`, `Forwarded`, `Tailscale-User-Login`.
  `tailscale serve` keeps the `.ts.net` Host and adds `X-Forwarded-For`, so its requests always
  need pairing.
* **Pairing**: the PC shows a code `ABCD-EFGH` (+ QR). Codes are random (40 bits), expire after
  10 minutes, can be redeemed at most 3 times (Safari + Home Screen app + native app), and
  failures are rate-limited (10 per IP per 10 minutes, 30 overall). Redeeming yields a device
  token (32 random bytes; only its SHA-256 is stored in `devices.json`), sent as an HttpOnly,
  SameSite=Strict cookie `oracle_token` (Secure on HTTPS) and returned in JSON for the native
  app (`Authorization: Bearer <token>`).
* Devices can be renamed or revoked in Settings.
* CSRF: unsafe methods authenticated by cookie or local trust must carry an `Origin` equal to
  the request's own origin, and a JSON content type.
* Headers: strict CSP (`default-src 'self'`), `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.

## Modules

| Module | Job |
|---|---|
| `oracle/schema.py` | JSON shapes (TypedDicts), `Backend` protocol, `UserError`. |
| `oracle/config.py` | Paths, `config.json` (atomic writes), defaults. |
| `oracle/procutil.py` | Hidden helper processes, Job Objects (kill process trees). |
| `oracle/hardware.py` | CPU / RAM / GPU / VRAM detection, backend recommendation. |
| `oracle/engine.py` | Find / download / install / update llama.cpp builds. |
| `oracle/gguf.py`, `oracle/models.py` | GGUF metadata, folder scan, names, catalog, fit verdicts. |
| `oracle/llamasrv.py` | Router supervisor, preset writer, router + chat streaming client. |
| `oracle/chats.py` | Chat files + background generation manager. |
| `oracle/remote.py` | Tailscale status / `serve`, LAN addresses. |
| `oracle/gateway/` | aiohttp server: auth, pairing, API, proxies, static web app. |
| `oracle/winsys.py`, `oracle/tray.py` | Start at login, window opening, single instance, tray icon. |
| `oracle/app.py` | Wires everything; implements `Backend`. |
| `oracle/main.py` | Command line + startup. |
| `oracle/web/` | The web app (plain HTML/CSS/JS, no build step). |
| `tools/mockllama.py` | Fake llama-server router for tests and UI work. |
| `packaging/` | PyInstaller spec, Inno Setup installer, icons. |
| `ios/` | Native SwiftUI iPhone app (Xcode project). |
