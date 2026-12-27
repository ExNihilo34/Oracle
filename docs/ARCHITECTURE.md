# Oracle architecture

Oracle is a Python app for Windows that makes llama.cpp feel like a polished chat app:

* **Prompt in under 60 seconds after turning the PC on.** Oracle starts at login, opens its chat
  window at once (you can type while the model is still loading) and loads the last model you used.
* **One-click model switching** from the chat window, the iPhone, or the tray icon.
* **Private access from anywhere** through Tailscale (a free private network between your own
  devices). Nothing is opened to the public internet. Every device other than the PC must be
  paired once with a code.
* **iPhone**: a Home Screen web app (free, works today) and a native SwiftUI app (Xcode project
  in `ios/`, needs a Mac to install).
* **Tools (2.0)**: web search with sources, Projects (files + instructions), screen control on
  the PC (off by default, asks before every action), a Thinking level per chat, and messages that
  wait their turn while a reply is written. All local and free: no accounts, no keys.
* **Artifacts, memory and threads (2.1)**: a reply can make an artifact (a page, a document, code
  with a live preview); Oracle keeps a memory of its own and one per project; a project has a
  chat of its own that starts threads, which work by themselves.
* **The Council (2.3)**: several local models answer one message together, convened in one of
  six styles (Merge, Review, Debate, Route, the Triumvirate and the Magi), chosen per chat with
  the Council button. Every seat's work can be read while it is written.
* **Live information (3.4)**: in any ordinary chat the model can look up the weather, places
  nearby, directions, the time anywhere, money, scores and the news straight from free public
  services, and Oracle can know where the user is (found from the internet connection, typed
  in, or not at all).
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
                    │ chats: history on the PC + background generation, resumable streams     │
                    │ council: several models answer together (styles, seats, the votes)      │
                    │ toolkit + tools/: the tool loop (web search, project files, screen)     │
                    │ projects + extract: project files, read in a child process              │
                    │ websearch + netguard: search services, public-internet-only fetching    │
                    │ live + tools/live: weather, places, routes, money, scores, news; where  │
                    │ screen + winscreen: screen control (PC only, asks before each action)   │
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
  (`--api-key-file`). Before any request carries that key, Oracle checks that the program
  listening on the port is the llama-server it started itself (`llamasrv.listener_owner`: the
  port's owning process and Oracle's Job Object on Windows). If another program took the port,
  the key is never sent to it: Oracle moves to another port, or the start fails with a plain
  message. Requests with the key (Oracle's own and the ones it forwards for `/v1` and the
  classic page) are also held back while llama-server starts, restarts or stops, from the
  moment its process is gone.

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
| Reminders (2.6) | `%LOCALAPPDATA%\Oracle\reminders.json` |
| Programs a model ran (2.6) | `%LOCALAPPDATA%\Oracle\code\` is their working folder: files a program makes land here |
| Voice typing (2.2) | `%LOCALAPPDATA%\Oracle\voice\engine\<tag>-cuda\` or `<tag>-cpu\` (whisper.cpp) and `voice\models\` (Whisper models) |
| Oracle's voice (2.2) | `%LOCALAPPDATA%\Oracle\speech\<voice pack>\` (Kokoro, and Piper voices for other languages) |
| Downloaded models | llama.cpp's cache = Hugging Face hub cache (`%USERPROFILE%\.cache\huggingface\hub` unless `LLAMA_CACHE`/`HF_HOME` say otherwise) |
| Your own GGUF files | folders in Settings (defaults: `%USERPROFILE%\Models`, `%USERPROFILE%\.lmstudio\models`, `%USERPROFILE%\Downloads`) |

`ORACLE_LOCALAI_HOME` (or `--home`) overrides the data folder (tests, portable use). The old
name `ORACLE_HOME` still works, but only for a folder that doesn't exist yet or holds nothing but
Oracle's own files, because Oracle Database and Instant Client set `ORACLE_HOME` to their own
program folder. Linux/macOS run headless (no tray) for development and CI.

## Startup sequence (the 60-second promise)

1. Windows login runs `Oracle.exe --autostart` (HKCU `Run` value `Oracle`).
2. Single-instance check (named mutex `Local\OracleLocalAI`; a custom data folder gets its own
   name). A second copy opens the window and exits.
3. Load `config.json`, start the gateway on 127.0.0.1:8484 **immediately**.
4. Open the chat window (Edge `--app` window, else the default browser). The page works at once;
   a message typed before the model is ready is queued and sent automatically.
5. Write `presets.ini` from the cached model list, start the llama-server router, wait for
   `/health`, then `POST /models/load` the last-used model.
6. In the background: refresh hardware info, rescan model folders (rewrite presets +
   `GET /models?reload=1` only if something changed), check Tailscale, check for llama.cpp
   updates (once a day; a week after an install, the newest build out for a day is installed
   while Oracle has nothing to do, see docs/API.md, "llama.cpp updates itself").

Oracle also updates itself from its GitHub releases (docs/dev/SELF_UPDATE.md): on Windows its
Setup runs over the old copy, closes the running Oracle (`Oracle.exe --quit`, then
`taskkill`), removes the old `_internal` folder and copies the new files; the data folder is
not touched.

## Staying reachable

A phone can only reach a PC that is awake, and Windows counts only keyboard and mouse use as
activity. While remote access is on or the PC lends itself to the user's other machines
(`lendMachine`) and it runs on mains power, and while a reply is being written or another
machine is using it, Oracle therefore holds a power request (`winsys.KeepAwake`, decided by
`main.wants_awake`; `caffeinate` on a Mac) so the idle timer doesn't put the PC to sleep. The
remote-access and lending part can be switched off (Settings → Remote access → "Keep this PC awake", setting `keepAwake`, on by
default). It never overrides the user: Start → Sleep, the power button and a closed laptop lid
still put the PC to sleep. docs/SETUP.md, "Keeping the PC awake", tells owners what to change in
Windows for those cases.

The clients cope with the connection going away and coming back: the web app reads the chat list
again every 15 seconds while it is visible and whenever it gets focus or the device wakes (so a
chat changed from another device catches up), reconnects a reply stream that has been silent for
50 seconds (the PC sends at least a `: ping` every 20), and retries a settings save once after a
409 by loading the settings again.

## Security model

* Gateway listens on 127.0.0.1 only (plus 0.0.0.0 in the optional "Home Wi-Fi only" mode).
* Remote access = `tailscale serve` (tailnet-only HTTPS). Never Tailscale Funnel. The share
  outlives Oracle: Oracle removes it when remote access is turned off, and the uninstaller removes
  it too (`Oracle.exe --cleanup-remote`). Both only touch a share that points at Oracle's own port.
* **Local trust**: a request counts as "this PC" only if it comes from a loopback address, its
  Host header is `127.0.0.1:<port>`, `localhost:<port>` or `[::1]:<port>` (the port it arrived
  on), it has no proxy or forwarding header (`X-Forwarded-*`, `Forwarded`, `X-Real-IP`, `Via`,
  `Tailscale-*`), **and** the program that opened the connection runs as the same Windows user
  as Oracle. Loopback is shared by every account and service on the PC, so Oracle looks up the
  connecting process (`GetExtendedTcpTable`) and compares its user with its own; a program of
  another user or a service must pair like any other device. (Linux checks the socket's owner
  in `/proc/net/tcp`. Where the system can't be asked at all, such as on macOS, which is used only
  for development, the address rules alone decide and a warning is logged.)
  `tailscale serve` keeps the `.ts.net` Host and adds `X-Forwarded-For`, so its requests always
  need pairing. Settings → "Require pairing on this PC too" turns local trust off.
* **Pairing**: the PC shows a code `ABCD-EFGH` (+ QR). Codes are random (40 bits), expire after
  10 minutes, can be redeemed at most 3 times (Safari + Home Screen app + native app; a code
  for an API key only once), and at most 4 are open at once. Wrong codes are limited to 10 per IP address per 10 minutes. When
  300 wrong codes arrive within 10 minutes from all addresses together (someone guessing from
  many addresses), every open code is cancelled; pairing itself is never blocked, and a new code
  made on the PC works at once. Redeeming yields a device token (32 random bytes; only its
  SHA-256 is stored in `devices.json`), sent to a browser as an HttpOnly, SameSite=Strict cookie
  `oracle_token` (Secure on HTTPS) and returned in JSON for the native app
  (`Authorization: Bearer <token>`; the app and API keys are not handed the cookie).
  A browser paired on the PC itself (possible when "Require pairing on this PC too" is on) gets a
  token that is accepted only from this PC (`"localOnly": true` in `devices.json`), as a cookie
  or as a Bearer token: browsers send a cookie for 127.0.0.1 to every local port, so another
  account's web server on the PC could otherwise collect and reuse it. A browser paired on
  the PC by Oracle 1.0.0 is tied to the PC the first time its cookie arrives from the PC.
* **PC-only actions**: making pairing codes and API keys, renaming or removing other devices,
  remote access, installing llama.cpp, the llama.cpp program and version, "Start with Windows",
  "Require pairing on this PC too" and adding model folders can only be changed from the PC itself
  (a paired device gets 403). The same holds for everything that shows what is on the PC's disks:
  looking for models and the folder dialog. See docs/API.md, "PC-only actions".
* **API keys** for other apps are devices of kind `api`, made on the PC and shown once. They may
  only use `/v1/*`, `GET /api/models` and `POST /api/logout`.
* Devices and API keys can be renamed or revoked in Settings. Revoking ends that device's open
  streams too: `/v1` responses re-check access every 2 seconds and stop (dropping the connection
  to llama-server, which stops generating), and Oracle's own event streams stop at their next
  event or keep-alive ping (within 20 seconds).
* **DNS rebinding**: a request on loopback whose Host names Oracle's port under another name
  (a web page that pointed its own domain at 127.0.0.1) is refused with 403 on every route.
* **Cross-site requests**: requests authenticated by cookie or local trust are refused (403)
  when they carry a foreign `Origin` or the browser marks them as started by another site
  (`Sec-Fetch-Site: cross-site` or `same-site`), even a plain GET. Unsafe methods must also
  carry an `Origin` equal to the request's own origin and a JSON content type (programs on the
  PC may leave out `Origin` on `/v1/*`). Bearer requests can't be forged by a web page and pass.
* Headers: strict CSP (`default-src 'self'`), `X-Frame-Options: DENY`,
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.

## Tools (2.0)

A reply that may use tools is a short loop (`oracle/tools/loop.py`): Oracle sends the chat with
the tools the reply may use, llama.cpp's own tool-call parser turns the model's call into JSON,
Oracle runs the tool, adds its result and asks again, until the model answers in text or a limit
is reached (rounds, actions, time, context). `oracle/toolkit.py` decides per reply which tools are
offered (`RunPlan`), sized for local models of 27B to 35B: few tools, short descriptions, results
capped to the room left in the context.

* **Web search** (`websearch.py`, `tools/web.py`): the owner's own SearXNG if set, then the
  services made for programs (since 3.11: Parallel, Exa, Tavily; no account, one setting switches them
  off), then the search pages (Startpage, DuckDuckGo's two plain pages, Mojeek), and when none of
  them answers Bing News and Wikipedia together, marked as a limited search. Every service is
  asked under Oracle's own name; a page that refuses programs rests for half an hour. Pages are
  fetched by Oracle itself (one it can't read, found by a search, is asked for at those services),
  turned into text (`pagetext.py`) and cut to fit. `netguard.py` lets the tools reach the public
  internet only: never this PC, the home network or Tailscale (every resolved address and every
  redirect is checked, and the gateway refuses any request that carries the tools' User-Agent).
* **Projects** (`projects.py`, `extract.py`, `textindex.py`, `tools/files.py`): files are read
  into text in a child process with memory and time limits. A chat in a project gets the
  instructions and, when they fit (`Project.knowledge`), all files; otherwise a search over them.
* **Prompt injection**: everything from outside (pages, files, the screen) reaches the model only
  inside a wrapper with a fresh random mark, after `defang` has broken anything that could be
  read as one of the model's control tokens (checked against the real tokenizer by the test
  report). Tool results never go into the next reply's context again; only the answer does.
* **Screen control** (`screen.py`, `winscreen.py`; design 6): PC only, off until switched on in
  Settings after "Check this PC" and "Test this model". One action at a time, each checked
  against fixed rules (Oracle's own windows, administrator programs, password managers and the
  like are refused and blacked out in screenshots) and shown on a bar on the PC, where only the
  person at the PC allows it: a key press (`F8`) or a click on the bar's Allow. Neither the model's
  own input nor any API route can approve an action. (A program already running as the same
  Windows user could fake a key press; Oracle doesn't claim to stop that, as such a program could
  do anything that user can anyway.) While a run is active the API refuses every change with 423
  except Stop.
* **Thinking level**: per chat (`effort`), sent to llama.cpp as `enable_thinking` and a thinking
  budget, or the template's own trained levels (docs/API.md, "Thinking").
* **The queue**: messages sent while a reply is being written are stored in the chat
  (`Chat.queue`) and sent one by one when a reply ends well (not after Stop, an error or a
  restart). "Send now" stops the reply and sends at once.
* **Test report** (`diagnose.py`): Settings → About → "Save a test report" runs the checks only
  the owner's PC can answer and saves a text file without chat text to the Desktop.

## Artifacts, memory and threads (2.1)

Three additions, all kept as plain files on the PC and none tied to a model:

* **Artifacts** (`artifacts.py`): a reply makes one by writing a line `Artifact: <title>` and
  one fenced code block, so no tool calling is needed and an old client just shows the code.
  When a reply ends, `App._seal_reply` keeps what it made with its versions
  (`%LOCALAPPDATA%\Oracle\artifacts`). A preview is served as a document that may run its own
  scripts but has an origin of its own and can load or reach nothing (`ARTIFACT_CSP`).
* **Memory** (`memory.py`, `memkeeper.py`): Oracle's own memory and one memory per project,
  each a folder of Markdown notes with an index (`%LOCALAPPDATA%\Oracle\memory`). The notes
  are part of the system message of every reply. After a reply, when nothing else needs the
  model, the keeper asks the loaded model whether the person's own messages hold anything
  worth keeping, and records every change with the chat it came from. Only the person's own
  words are read, so a web page or a file cannot plant a memory.
* **Threads** (`threads.py`): a project has a chat of its own whose model can start threads:
  chats that work on one task by themselves. The `ThreadRunner` runs one at a time (one model
  is loaded at a time), sends each its task, says "go on" after every reply until the model
  calls `finish`, asks the person something or runs out of rounds, and then reports to the
  project chat, whose model answers the report. A reply the person asked for always comes
  first: it interrupts a thread's reply, which is written again afterwards. Every thread's
  state is in its chat file, so a restart loses nothing. Threads share what they learn through
  the project's memory, which is why it survives a switch of model.

## Voice typing (2.2)

`voice.py` turns speech into text on the PC with whisper.cpp. The microphone button of the web
app (any browser, the PC's or a phone's) and of the iPhone app records 16 kHz mono audio and sends
it about once a second (`POST /api/dictation/{id}/audio`, base64 in JSON like every other change);
the answer is the text so far, shown in the message box while the person talks.

* **The program**: `whisper-server` from the releases of ggml-org/whisper.cpp (the CUDA build on
  an NVIDIA card, else the CPU build with OpenBLAS), with a Whisper model from Hugging Face
  (large-v3-turbo on a graphics card, small or base on the processor). Both are downloaded once,
  when the person first presses the microphone or in Settings → Voice. Oracle starts it on
  127.0.0.1 when someone begins to speak, in the same kind of job object as llama-server, and
  stops it after 10 minutes without use so its graphics memory goes back to llama.cpp. When the
  card has no room for it, it starts again on the processor (`-ng`).
* **Long speech**: Whisper reads 30 seconds at most, so each dictation keeps its audio and a
  point up to which the text is fixed. Every piece of audio triggers a pass over the open part;
  once that is 12 seconds long, the audio up to the longest pause (by loudness) is written down
  for good and the rest stays open, so text appears within a second or two however long the
  person talks (up to 30 minutes). The fixed text is Whisper's prompt for what follows.
* **What it never does**: send silence to Whisper (it invents "Thank you."), keep its typical
  inventions and noise tags, or let one device add to or read another's dictation.

## Oracle's voice and voice conversations (2.2)

`speech.py` makes Oracle's speaking voice on the PC. A voice conversation is three parts that
already exist working together: voice typing hears the person (a dictation per turn), the chat
answers (the message carries `spoken: true`, and the reply is asked to sound natural read aloud),
and `speech.py` says the reply sentence by sentence while it is still being written.

* **The voice**: Kokoro (82M parameters) for English and Chinese, Piper voices for 22 other
  languages, run with sherpa-onnx 1.13.8 (a Python package inside Oracle; version 2.0 lacks the
  phonemizer Kokoro needs). Downloaded once from sherpa-onnx's GitHub releases; Kokoro is checked
  against a fixed checksum and, if the original was replaced, comes from a copy in Oracle's own releases. It runs on the processor and never takes graphics memory from the model.
* **A process of its own**: `Oracle.exe --speak-worker <port>` serves `POST /speak` on 127.0.0.1
  with a random token. A crash in the speech engine can't take Oracle down, and making a sentence
  doesn't hold up the rest. Started when a conversation begins (`/api/speech/warm`), stopped after
  10 minutes without use.
* **The apps do the timing**: the web app (`ui/talk.js`, `ui/speaker.js`) and the iPhone app
  (`TalkController`, `Speaker`) listen with one microphone for the whole conversation, decide when
  a turn starts and ends by loudness (`TurnDetector`, which learns the room's noise), cut the
  reply into sentences as it streams (code is never read), fetch the next sentences while one
  plays, and stop everything when the person talks over Oracle. The iPhone plays Oracle's voice
  through the same audio engine as its microphone with voice processing on, so the echo of
  Oracle's own voice is taken out of what the microphone hears.

## Message actions (2.2)

Edit, Retry of any reply, versions, delete and reactions live in `chats.py`. A place in a chat with
more than one version stores them on its first message (`alts`: each version is that message and
everything after it; `alt`: the one shown). The API never shows `alts`: a message there carries
`versionCount` and `version`, and the chat's `messages` are the version shown. At most 10 versions
are kept per place. A reaction (`reaction` on a reply) is saved with the chat; the next reply in
that chat is told about it, a reply written again after a thumbs down gets what was wrong
(`RETRY_GUIDE`), and the memory keeper looks at it like something the person said. Project chats
and threads refuse edits and deletes (they are the record of what Oracle did).

The apps keep the page steady while a reply is written: the person's message is placed at the top
of the screen and blank space below a short reply keeps it there, so the reply can be read from its
start; the page never follows the end of the reply.

## The Council (2.3)

`oracle/council.py` holds the rules and the deliberation; `ChatManager` runs it inside the
reply being written, and `App` (`_CouncilHooks`) lends it the ways to load a model, ask it and
size a prompt. A chat keeps its style (`Chat.council`, set by the Council button, by
`councilDefault` for new chats, and inherited by a project's threads from their project chat).

* **Two parts to a reply.** First the seats deliberate: each seat (a model, or "the chat's
  model", and a role) works on the newest message without tools, and what it writes is kept on
  the reply (`Message.council`) and streamed as it is written (`council` and `councilText`
  events). Then one model writes the reply the ordinary way, with the seats' work put in front
  of the person's message as working notes, so web search, project knowledge, memory,
  artifacts, threads, the thinking level and the queue all work as in any reply. A screen
  control reply skips the council, and so does the answer in a voice conversation, which has to
  come quickly. Retry and an edited message convene the chat's council again; each version of a
  reply keeps the council that wrote it.
* **Styles.** Merge, Review, Debate and Route take one to eight seats of free roles; the
  Triumvirate (Builder, Reviewer, Optimizer: contract, build, findings-only review and fixes,
  fresh-eyes optimization, a review of only the changes, each loop bounded) and the Magi (the
  chair proposes; a scientist, a protector and an intuitive vote; a majority carries it, all
  three when a judge calls the stakes critical; one amended proposal) have three set seats.
  Each style keeps its own lineup (`councilLineups`), edited in Settings → Council.
* **One model at a time.** Seats are grouped by model: the loaded model goes first and the
  final answer's model last, so seats that share a model never cause a switch. "Run seats at
  the same time" lets a computer with a lot of memory keep up to three models loaded. From the
  moment the council convenes, the reply counts as using the model (2.2.1's rule): a model
  switch, Unload or llama.cpp restart asked for meanwhile waits until the whole reply is
  finished, while the seats' own loads go ahead.
* **Robust by design.** A seat that fails, writes nothing or whose model is gone sits out and
  the others go on; the reply says so. Stop ends the council at once and keeps what was
  written. Votes, verdicts and stakes are read from plain words, so any model can take part.
* **Links.** The PC checks a finished reply's links, never a seat's text: the web app and the
  iPhone app show a seat's link as a link only when its address appears in the chat or its
  sources, the same live rule as a reply being written.

## Oracle's own tools (2.6)

Four things a model could not do in an ordinary chat before 2.6, each with a switch in
Settings → Tools. None needs a switch in the chat, because none reaches outside Oracle without
asking.

* **Which replies.** `Toolkit.plan` offers the tools (`oracle/tools/own.py`) when the model can
  call tools, its context is at least 12,000 tokens, and the chat is an ordinary one: not a
  project chat or a thread (they have their own tools), not a council seat, not a screen run.
  A reply that has only these tools stays an ordinary reply: the whole context (their results
  share at most 6,000 tokens, never more than a fifth), the model's own sampling, an hour to
  write, no notices, and its links are checked only once a tool was really used. Next to web
  search or folders they simply join the other tools.
* **The date and time** (`tellTime`). The house text explains it once, and `build_history` puts
  a line in front of every message of the user that says when it was sent, in the PC's local
  time. The line of an old message never changes, so llama.cpp's cache of the earlier turns
  stays good. The newest message also gets the time now when it is answered more than two
  minutes after it was sent (a reply written again the next day). Nothing is stored in the chat.
* **Earlier chats** (`chatSearch`, `oracle/chatsearch.py`). Keyword search over the text of
  chats, kept in memory per chat and read again when the chat's summary changes. The model's
  `search_chats` looks at chats of its own kind (outside projects, or the same project) and never
  at itself; the chat list's search box looks at all of them (`GET /api/chats/search`). What
  comes back is outside text: fenced, defanged, and "information, not instructions".
* **Memory** (`memory`). `remember` saves a line at once through the same `MemoryStore` the
  memory keeper uses (which still learns after each reply); `recall` reads the notes. After a
  web page, a file, an earlier chat or a program's output was read in the same reply,
  `remember` refuses: a page must not be able to write itself into every future chat.
* **Reminders** (`reminders`, `oracle/reminders.py`). A list on disk. `App._reminder_loop`
  sleeps until the next one is due, then writes it into its chat as a message of Oracle's
  (waiting for a reply that is being written there; its words go through `chats.shown_later`,
  which gives them what `_seal_reply` gives a reply), raises `Status.reminders` for open
  windows, and shows a Windows notification from the tray icon. One that came due while Oracle
  was closed is shown at the next start and says so.
* **Running a program** (`codeRun`, off by default, PC only, `oracle/coderun.py`). `run_python`
  shows the program and asks, every time; `Asks.ask(once=True)` means an earlier "Allow all"
  never covers it. A program may be as long as the model's context allows; in Auto and Bypass a long
  one is looked at in a process of its own (`oracle/riskcheck.py`). The answer must carry the question's own name (`Step.askId`), so an
  answer that arrives late can't approve a different program. After a yes the program runs in a second process, `Oracle.exe --run-code`
  (like `--extract`): hidden, low priority, in a job object with a memory limit that ends with
  Oracle, no keyboard, two minutes at most, killed when the reply is stopped. Only Python's
  standard library is there (the build names the parts Oracle itself never imports, and carries
  `tzdata` for time zones). It is **not a sandbox**: the program can do what the person can,
  which is exactly why it is shown first and why the setting can only be switched on at the PC.

* **Running a command** (3.7, the same setting, `oracle/commands.py`, `oracle/tools/shell.py`).
  `run_command` runs in the computer's own shell (PowerShell, zsh or bash), hidden, for ten minutes at
  most; stopping the reply ends it with everything it started. With `keep_running` it stays, for a
  server; `running_programs` and Settings → Tools list and stop those, and they end with Oracle. The
  question shows the whole command, the computer and the folder; there is no "Allow all". In the modes Auto
  and Bypass (`oracle/autopilot.py`) `oracle/risks.py` reads the command, and what it starts (`oracle/starts.py`), first.
  For another machine see docs/dev/REACH.md. A reply that can run nothing is told so
  (`tools/prompt.py` `NO_RUN_NOTE`), because a model may otherwise write that it did.

## Google (3.6)

Optional, and off until the owner sets it up (docs/GOOGLE.md). There is no server of Oracle's and
no Google project of Oracle's: the owner makes an OAuth client of their own, so nobody else is
between them and Google.

* **Signing in** (`oracle/google.py`): Google's flow for desktop apps. The PC's browser opens
  Google's page; the answer comes to a port on `127.0.0.1` that is open only while Oracle waits, and
  counts only with the `state` Oracle made; the code is worth nothing without the PKCE
  verifier. Oracle never sees the password.
* **What is kept**: `google.json` in Oracle's data folder: the client, the refresh token and the
  Maps key, encrypted with the person's Windows account (DPAPI) on Windows, readable by the
  owner's account only elsewhere. No route, step or log line carries them. A request
  goes to Google's own hosts only (`HOSTS`), checked before a token is attached.
* **The tools** (`oracle/tools/google.py`): reading is free, every change asks. What the person
  is shown is made from the same values as what is sent, with characters that can't be seen
  taken out first, and the answer is good for that one time. A mail, an event or a file is outside
  text: it reaches the model marked as such, and cannot send anything by itself, because the question
  goes to the person, not to the model.
* **Google Maps** (`oracle/live/gmaps.py`): with a key, places and routes are asked of Google first.
  Oracle counts its requests and stops for the month below the number Google gives for free.

## Live information (3.4)

A web search answers "what's the weather?" with whatever a result page happens to say, when
the search works at all. Since 3.4 Oracle asks the services that publish the facts and hands
the model the numbers. docs/LIVE.md is the user's guide and lists every service and what it is
sent; docs/API.md ("Live information (3.4)") has the settings, the routes and the step record.

* **Eight tools** (`oracle/tools/live.py`): `get_weather`, `find_places`, `get_news`,
  `get_time`, `get_directions`, `convert_currency`, `get_quote`, `get_scores`. `Toolkit.plan`
  offers them like Oracle's own tools: an ordinary chat, a model that can call tools, at least
  12,000 tokens of context (under 16,000 only the first four), and the setting `liveInfo`. No
  switch in the chat. A reply with only these tools stays an ordinary reply.
* **The services** (`oracle/live/`): Open-Meteo and the US National Weather Service (weather),
  OpenStreetMap's Nominatim and Photon (places and place names), Wikipedia (what a name by
  itself stands for: "Central Park", "Yosemite"), Zippopotam (a postal code's own point), OSRM
  (routes), Transitous (public transit, 3.6), Frankfurter, ExchangeRate-API, Coinbase, CoinGecko
  and Yahoo Finance (money), ESPN (scores), Bing News and Google News (headlines). None needs a key or an account. Each kind of
  lookup has a second service behind the first where one exists.
* **One door** (`oracle/live/net.py`): every request goes through one `Fetcher` with a pause
  between requests, an hourly limit per service, a rest after a refusal and a short memory of
  answers. It connects through `netguard`, so a service's answer can never send Oracle to this
  PC, the home network or Tailscale, and it carries Oracle's own User-Agent and nothing else
  that identifies the PC: no cookie, no account, no key.
* **Where the user is** (`oracle/live/geo.py`, `Locator`): by the setting `location`, the town
  of the PC's internet connection as a public service sees it (approximate; dropped when its
  time zone doesn't fit the PC's clock), a place the owner typed (exact), or nothing. One place
  serves every device, because the lookups are made by the computer that runs Oracle. The model
  is told the place in the system message, with how sure it is. Only the PC may change these
  settings: they decide what is asked on the internet.
* **What leaves the PC**: only what a lookup needs (a point rounded to about a kilometre for
  the weather and to about 100 metres for places nearby, the words of a place, two currency
  codes, a ticker symbol, a league or a team, a news topic). Never the chat. None of it is
  written to the log.
* **Outside text**: place names, headlines, team names and warnings reach the model inside the
  same wrapper as a web page (`wrap_untrusted`), after `defang`.
* **Failing honestly**: a lookup that the internet or its service did not answer says so in one
  sentence, tells the model that any number given without it would be a guess, and marks the
  reply ("Couldn't check the weather", and a quiet line under the reply).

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
| `oracle/chats.py` | Chat files + background generation manager, the queue. |
| `oracle/toolkit.py`, `oracle/tools/` | Which tools a reply gets; the tool loop; web, file and screen tools; `defang`. |
| `oracle/websearch.py`, `oracle/pagetext.py`, `oracle/netguard.py` | Search services, page text, public-internet-only connections. |
| `oracle/projects.py`, `oracle/extract.py`, `oracle/textindex.py` | Projects, reading files into text, searching them. |
| `oracle/screen.py`, `oracle/winscreen.py` | Screen control: rules, the bar, pictures; the Windows side. |
| `oracle/diagnose.py` | "Save a test report". |
| `oracle/artifacts.py` | Artifacts: finding them in a reply, keeping their versions, the preview document. |
| `oracle/memory.py`, `oracle/memkeeper.py` | Oracle's and each project's memory (Markdown notes); learning after a reply. |
| `oracle/threads.py` | The project chat's and the threads' tools; the runner that makes threads work by themselves. |
| `oracle/voice.py` | Voice typing: downloading whisper.cpp and its model, running `whisper-server`, dictations of any length. |
| `oracle/speech.py` | Oracle's voice: downloading Kokoro and Piper voices, the `--speak-worker` helper process, cleaning text to be said. |
| `oracle/council.py` | The Council: styles, roles, lineups, the words sent to each seat, the deliberation and its record. |
| `oracle/workfolders.py`, `oracle/tools/folders.py` | Folders on the PC the model may work in: the list, asking first, kept old versions and Undo; the seven folder tools. |
| `oracle/tools/own.py` | Oracle's own tools (2.6): `search_chats`, `remember`, `recall`, `run_python`, `set_reminder`, `list_reminders`, `cancel_reminder`. |
| `oracle/chatsearch.py`, `oracle/reminders.py`, `oracle/coderun.py` | What those tools stand on: searching the text of chats; the reminders on disk and reading a time; running a program in a process of its own. |
| `oracle/live/` | Live information (3.4): the one `Fetcher` (`net`), places and where the user is (`geo`), `weather`, `maps` (places nearby and routes), `money`, `sports`, `news`, `region`. |
| `oracle/tools/live.py`, `oracle/feeds.py` | The eight live tools the model sees; reading an RSS feed safely (headlines, and the web search's last resort). |
| `oracle/remote.py` | Tailscale status / `serve`, LAN addresses. |
| `oracle/gateway/` | aiohttp server: auth, pairing, API, proxies, static web app. |
| `oracle/winsys.py`, `oracle/tray.py` | Start at login, window opening, single instance, tray icon. |
| `oracle/app.py` | Wires everything; implements `Backend`. |
| `oracle/main.py` | Command line + startup. |
| `oracle/web/` | The web app (plain HTML/CSS/JS, no build step). |
| `tools/mockllama.py` | Fake llama-server router for tests and UI work. |
| `tools/mockwhisper.py` | Fake whisper-server for tests and UI work (it "hears" tone bursts as numbered words). |
| `tools/e2e_real.py` | What CI runs against the real thing: a real llama.cpp build and model (chat, the test report, the tool loop, a Thinking level, a project, the queue, 2.1's memory, artifacts and a thread, 2.2's voice typing with real speech, and 2.3's Merge council and Magi vote), llama.cpp's live release list (a download for every graphics card), the built Oracle.exe and the installer (install, upgrade, uninstall). |
| `packaging/` | PyInstaller spec, Inno Setup installer, icons. |
| `ios/` | Native SwiftUI iPhone app (Xcode project). |
