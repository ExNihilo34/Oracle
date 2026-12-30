# Oracle HTTP API (v1)

Base URL: `http://127.0.0.1:8484` on the PC, or the Tailscale HTTPS URL
(`https://<pc-name>.<tailnet>.ts.net`) from other devices. Types are defined in
`oracle/schema.py`; JSON keys below match the TypedDicts there exactly.

Errors: non-2xx with body `{"error": "plain English message"}`.

Everything added in Oracle 2.0 (tools in chats, web search, Projects, screen control) is additive:
new keys, new routes, one new stream event type (`step`) and one new status code (`423`, only
while Oracle controls the screen). A client shows the new parts only when
[`Status.features`](#status-and-events) lists them, never by comparing version numbers. A route of
a part this PC's Oracle doesn't have answers `501 {"error":"This isn't available yet."}`.

## Authentication

* PC browser: trusted automatically (see ARCHITECTURE.md "Local trust") unless
  Settings → "Require pairing on this PC too" (`requireLoginOnPC`) is on. Local trust needs the
  connecting program to run as the same Windows user as Oracle.
* Other devices: pair once, then send the cookie `oracle_token` (web) or the header
  `Authorization: Bearer <token>` (native app).
* Other apps (editors, scripts, OpenAI-compatible chat apps): create an API key (see
  [API keys](#api-keys)) and send it as `Authorization: Bearer <key>`.
* Unauthenticated requests to protected routes get `401 {"error":"pairing required"}`.

### Request rules

* **Same-origin.** Requests authenticated by the cookie or by local trust must not come from
  another site: an `Origin` that isn't the request's own origin, or `Sec-Fetch-Site: cross-site`
  / `same-site`, gets 403. `POST`, `PUT`, `PATCH` and `DELETE` must also carry the same-origin
  `Origin` header (403 without it) and `Content-Type: application/json` (415 without it), even
  when there is no data to send (send `{}`).
* **Programs on the PC** may leave out `Origin` on `/v1/*` (local trust only; the JSON content
  type is still required on `POST`).
* **Bearer** requests (native app, API keys) need no `Origin`.
* **Host check.** A request that reaches `127.0.0.1:<port>` with a `Host` naming that port under
  another name (`evil.example:8484`, DNS rebinding) gets 403 on every route, the web app
  included. Use `127.0.0.1`, `localhost` or `[::1]`.
* **Revoked access ends streams.** When a device or API key is removed or signs out (or
  "Require pairing on this PC too" is turned on while the PC browser streams), its `/v1` responses
  stop within about 2 seconds and its event streams (`/api/events`, chat streams) at their next
  event or `: ping`. Oracle then drops the connection to llama-server, which stops generating.
* **Oracle's own page reader is refused.** The web tools fetch pages as a program of the owner's
  Windows user, which local trust would accept. Every request whose `User-Agent` contains
  `OracleLocalAI/` (the page reader's honest name) gets `403 Oracle's page reader can't open Oracle
  itself.` on every route of both ports, the web app included, whatever else it carries.
* **While Oracle controls the screen** (`Status.screen.active`), every `POST`, `PUT`, `PATCH` and
  `DELETE` gets `423`, with four exceptions. See [423 Locked](#423-locked).

### PC-only actions

Paired devices (browsers, the native app) get `403` with a plain-English reason for:

| Action | Notes |
|---|---|
| `POST /api/devices/pair-code` | pairing codes and API keys are made on the PC only |
| `PATCH` / `DELETE /api/devices?id=...` for another device | a device may rename or remove itself |
| `POST /api/engine/install` | installing or updating llama.cpp |
| `POST /api/app-update/install`, `/rollback`, `/skip` | installing (or going back to) a version of Oracle restarts it; looking (`/check`) is fine |
| `POST /api/remote` with a different mode | sending the current mode again is fine |
| `POST /api/remote` with `resolve` or `target` | always, also when the mode stays the same: it changes what Tailscale shares |
| `PUT /api/settings` changing `enginePath`, `engineBackend`, `remoteMode`, `requireLoginOnPC`, `startAtLogin`, `appUpdates` or `engineAutoUpdate` | values sent back unchanged are fine |
| `PUT /api/settings` changing `webSearch`, `webSearchDefault`, `searxngUrl`, `searchServices`, `screenControl`, `screenConfirm`, `screenMaxActions`, `screenMaxMinutes` or `screenKeepDays` | what leaves the PC, and what may act on it; values sent back unchanged are fine |
| `PUT /api/settings` adding to `modelFolders` | removing folders is fine |
| `POST /api/models/find`, `POST /api/models/find/cancel` | looking for models on the PC's disks |
| `POST /api/folders/list` | the names of the PC's folders are shown on the PC only |
| `POST` / `PATCH /api/chats…` with `"tools": {"screen": true}` | `Screen control can only be switched on at the PC itself.` Switching it off is fine. |
| `POST /api/web/test` | a live query to every search service |
| `GET /api/server-start/state`, `POST /api/server-start` | how the user's always-on Mac starts Oracle |
| `GET /api/screen/search-state`, `POST /api/screen/check`, `POST /api/screen/test`, `DELETE /api/screen/shots` | local search and screen switches, checks and screenshot deletion |
| `GET /api/chats/{id}/shots/{run}/{n}.jpg` | screenshots show whatever was on the PC's screen |
| `POST /api/diagnose` | the test report |
| `PUT /api/settings` changing `voiceDevice` | where voice typing runs (graphics card or processor) |
| `DELETE /api/voice` | removing voice typing's downloads |
| `POST /api/workfolders` | folders the model may work in are added on the PC only |
| `PATCH /api/workfolders/{id}` with `"access": "edit"` | `For your security, Oracle can only be allowed to change files on the PC itself. …` Lowering to `read`, renaming and `DELETE` are fine. |
| `PUT /api/settings` changing `folderAsk` | when Oracle asks before it changes a file |
| `PUT /api/settings` changing `codeRun` | whether a model may run programs (2.6) and commands (3.7) on the PC |
| `PUT /api/settings` changing `liveInfo`, `location` or `locationPlace` | what is asked on the internet, and where the user is (3.4). `units` may be changed by any device. |
| `POST /api/live/locate` | `Your location can only be looked up from the PC itself.` (3.4) |
| `PUT /api/settings` changing `lendMachine`, `machineName` or `lendMemory` | what this machine lends to the user's other machines |
| `POST /api/machines`, `POST /api/machines/search`, `POST` / `DELETE /api/machines/pairing`, `PATCH` / `DELETE /api/machines/{id}`, `DELETE /api/machines/users/{id}`, `DELETE /api/machines/cache` | `For your security, machines can only be added, removed or switched on and off on the machine itself.` Reading (`GET /api/machines`) is fine. |

The settings list is `PC_ONLY_SETTINGS` in `oracle/gateway/server.py`, and the web app keeps the
same list in `assets/ui/access.js` (a test compares them).

API keys get `403` on every route they may not use (see [API keys](#api-keys)); that includes every
route added in Oracle 2.0.

A paired device also never receives two things, although it may read the chats they belong to:
screenshots of a screen run, and text that was typed during one. See
[What a paired device is not sent](#what-a-paired-device-is-not-sent).

### Public routes (no auth)

| Method | Path | Notes |
|---|---|---|
| GET | `/`, `/index.html`, `/assets/*`, `/manifest.webmanifest`, `/icons/*`, `/sw.js` | the web app |
| GET | `/api/ping` | `{"app":"oracle","version":"2.2.0"}` |
| GET | `/api/auth` | `{"authenticated":bool,"local":bool,"device":Device?,"pairingRequired":bool}` |
| POST | `/api/pair` | body `{"code":"ABCD-EFGH","name":"Alex's iPhone","kind":"browser"\|"app"\|"api"}` → `{"token":"...","device":Device}` and, for a `browser`, sets the cookie (the native app and API keys send the token themselves and get no cookie). A `browser` device paired from the PC itself (also the default when `kind` is left out) gets a token that only works from this PC; from anywhere else it gets 401. Programs that need a token for use elsewhere pair as `app` or use an API key. Codes are case-insensitive; dash and spaces optional. A code made for API keys always makes an API key. 400 bad code, 409 too many devices (100), 429 rate-limited, 503 while the device list can't be read. |

### Session

| Method | Path | Notes |
|---|---|---|
| POST | `/api/logout` | forgets this device (revokes its token) and clears the cookie |
| GET | `/api/devices` | `[]Device` (API keys are listed with `kind:"api"`; 503 while the device list can't be read) |
| PATCH | `/api/devices?id=...` | `{"name":"..."}` (503 while the device list can't be read) |
| DELETE | `/api/devices?id=...` | revoke (503 while the device list can't be read) |
| POST | `/api/devices/pair-code` | PC only. Body `{}` or `{"kind":"browser"\|"app"\|"api"}` → `PairCode` (new code; QR encodes `URL`, which is `<best remote URL>/#pair=ABCD-EFGH`). `"api"` makes a code that pairs an API key; it works once. 503 while the device list can't be read (restart Oracle). While screen control is switched on, the request first waits for a Yes on the PC (see [Confirmed on the PC](#confirmed-on-the-pc)). |

## Status and events

| Method | Path | Notes |
|---|---|---|
| GET | `/api/status` | `Status` |
| GET | `/api/events` | Server-Sent Events. `event: status` with `data: <Status JSON>` immediately, then on every change; `: ping` comment every 20 s. |
| GET | `/api/hardware` | `Hardware` |
| GET | `/api/monitor` | Oracle 3.0, `features` has `"monitor"`. The live monitor: `{"machines": [{"id", "name", "os", "self"?, "state": "ok"\|"offline"\|"paused"\|"old"\|"failed", "text"?, "live"?}]}`, this machine first. `live`: `{"at", "ram": {"totalBytes", "usedBytes"}, "cpu": {"percent"\|null, "threads"}, "gpus": [{"name", "vendor", "shared", "totalBytes", "usedBytes"\|null, "percent"\|null}], "models": {"loaded": [{"id", "name", "state", "progress"?}], "replies": [{"model", "name", "machine", "phase": "reading"\|"writing", "tokens", "seconds", "tokensPerSecond"\|null}], "forOthers", "lentTo": [names], "last": {"model", "name", "tokensPerSecond", "at"}\|null}}`. Measured only when asked; readings are reused for 1 s. Paired machines are asked over `POST /cluster/live` (signed, like `/cluster/status`). |
| GET | `/api/jobs` | Oracle 3.5. The replies being written now: `{"jobs": [{"chatId", "title", "model", "modelName", "machine", "state": "waiting"\|"writing", "seconds", "council", "routedFrom", "routedFromMachine"}], "shareWork", "machine"}`. `routedFrom`: the chat's own model when a free machine wrote the reply (docs/dev/CLUSTER.md). A machine that shows another one's chats passes this to the home. |
| GET | `/api/agents` | Oracle 3.13. Settings → Agents: `{"share", "failover", "modes": {id: "any"\|"off"}, "agents": [{"id", "name", "lastSeen"}], "here", "machines": [{"name", "state": "free"\|"busy"\|"away"\|"down", "models": [{"name", "same"}]}], "recent": [{"at", "agent", "machine", "model", "same", "why": "busy"\|"down", "state": "running"\|"done"\|"failed"}]}`. The settings `agentShare`, `agentFailover` and `agentModes` change it (this computer only) |
| GET | `/api/shared` | Oracle 3.5. The shared folder here: `{"on", "shareWork", "path", "default", "custom", "maxGb", "role": "off"\|"home"\|"copy"}`; `home` adds `files`, `bytes`, `copiedBy: [{"name", "seconds"}]` (or `missing`); `copy` adds `mirror: {"state": "off"\|"alone"\|"syncing"\|"ok"\|"offline"\|"homeoff"\|"old"\|"problem", "text", "lastSync", "files", "bytes", "conflicts", "moved", "waiting", "home"}`. |
| POST | `/api/shared/sync` | Oracle 3.5. `{}`: compare the copy with the home's now. Answers like `GET /api/shared`. |
| GET | `/api/shared/index` | Oracle 3.5. Every shared file: `{"files": {"<path with />": {"size", "mtime", "sha"}}, "name"}`. 404 `{"code": "off"}` while the folder is off here, `missing` when it is gone. Since 3.12 also `"folder"` (an id that changes when the folder is another one), and what `files` leaves out though it is there: `"unread": ["<path>", "<folder>/"]`, `"tooBig": ["<path>"]`, `"tooMany"`. |
| GET | `/api/shared/file?path=` | Oracle 3.5. One file's bytes (`application/octet-stream`). 400 for a path outside the folder. |
| POST | `/api/shared/upload` | Oracle 3.5. `{"path", "base", "size", "sha"}` → 201 `{"upload"}`. `base`: the SHA-256 of the version it replaces ("" = none); 409 `{"code": "changed"}` when the file here isn't that version any more. Then `POST /api/shared/upload/{upload}` `{"offset", "data"}` (base64, at most 8 MB a piece, in order) and `POST /api/shared/upload/{upload}/done` `{}` → `{"sha"}` (422 `broken` when the bytes don't match `sha`). |
| POST | `/api/shared/delete` | Oracle 3.5. `{"path", "base"}`: into Oracle's trash, if the file is still `base` (409 `changed` otherwise). |
| GET | `/api/logs?source=server\|app\|voice&tail=500` | `text/plain` (`voice`: whisper.cpp's output, 2.2) |

New in `Status` with Oracle 2.0 (all absent on a 1.0.x PC):

```json
"features": ["tools", "projects", "screen", "effort", "queue"],
"model":  { "...": "...", "tools": true, "contextSize": 16384, "thinking": true,
            "effort": ["off", "low", "medium", "high"] },
"screen": { "enabled": false, "available": "", "checked": false, "model": "", "active": false,
            "chatId": "", "action": 0, "maxActions": 15, "state": "", "phase": "", "seconds": 0, "ask": "" }
```

* `features`: what this PC's Oracle can do. Show the tools menu and sources only with `"tools"`,
  Projects only with `"projects"`, the screen-control banner and its Stop only with `"screen"`. No
  `features` means none. `"screen"` says that the banner and Stop exist, not that screen control is
  switched on. The Thinking button of the message box only with `"effort"` (see
  [Thinking](#thinking)), and lining up messages while a reply is written only with `"queue"`
  (see [Waiting messages](#waiting-messages-the-queue)). Oracle 2.2 adds `"voice"` (the
  microphone, [Voice typing](#voice-typing-22)), `"talk"` (voice conversations and Read aloud,
  [Oracle's voice](#oracles-voice-and-voice-conversations-22)) and `"messages"` (edit, delete,
  versions and reactions, [Message actions](#message-actions-22)). Oracle 2.3 adds `"council"`
  (the Council button and a reply's council, [The council](#the-council-23)). Oracle 2.4 adds
  `"context"` (the Context button, [Context size](#context-size-24)). Oracle 2.6 adds
  `"ownTools"` (searching the text of chats, reminders, running programs and the date and time,
  [Oracle's own tools](#oracles-own-tools-26)). Oracle 2.9 adds `"machines"`
  ([Machines](#machines-29)). Oracle 3.12 adds `"screenAnywhere"`: a reply in any chat uses the screen
  when it is asked to, so no chat needs a switch for it (`tools.screen` still works, for older apps).
* `model.tools`: present once the loaded model was asked whether it can use tools; absent = not
  known yet (leave the switches usable; the PC decides when a message is sent).
  `model.contextSize`: the real context size of the loaded model. `model.contextSetting` (2.4):
  the size chosen for the model (0 Auto, -1 Max, else tokens); `model.contextMax` (2.4): the most
  the model takes, absent when not known.
  `model.thinking` / `model.effort`: whether the current model can think before it answers, and the
  levels it offers; see [Thinking](#thinking).
* `screen` (absent when this PC has no screen control): `enabled` = the setting `screenControl`;
  `available` = `""` or the reason it can't run on this PC right now; `checked` = "Check this PC"
  has passed; `model` = `""` (not tested), `"pass"` or `"fail"` for the loaded model; `active` = a
  run is going on (unsafe requests get 423); `chatId` = its chat; `action` of `maxActions`; `state`
  = `""`, `"running"`, `"waiting"` or `"paused"`; `phase` = `""`, `"looking"`, `"deciding"`,
  `"asking"` or `"acting"`; `seconds` = how long the current phase has lasted; `ask` = the question
  on the PC's bar (without typed text for a reader that is not the PC).
  Also, for the PC's own page only (other readers never get them): `armed` = the ids of the chats that have
  screen control switched on right now (it follows the 30 idle minutes, a restart and a switch from
  another device); `checkMessage` = the result line of the last "Check this PC" (`""` before one);
  `test` = `{"message":"...","secondsPerStep":14}` once the loaded model has been tested (absent
  before), for the line `About 14 seconds per step with <model>.` in Settings.

## Models

| Method | Path | Notes |
|---|---|---|
| GET | `/api/models` | `{"current":"<id>","models":[]Model}` sorted: current first, then by name. Each model has `tools` (true or false) once Oracle has seen it loaded; absent = never loaded, not known. `thinking` (true or false) likewise: whether it can think before it answers. |
| POST | `/api/models/select` | `{"id":"..."}` → 202. Unloads the old model, loads this one, remembers it. While a reply (also a council at work, 2.3; or screen control, or a `/v1` request) is using the model, the switch waits until it is finished; the answer then carries `"notice"`, a sentence for the person. |
| GET, POST, DELETE | `/api/models/speed` | Oracle 3.10, `features` has `"speed"`. The comparison of the speed modes: POST `{"id"}` starts it (202), DELETE stops it, and all answer `{"running", "modelId", "mode", "step", "steps", "rows": [{"mode", "tokensPerSecond", "firstMs", "gain", "faster"}], "fastest", "message", "supported"}`. A mode is `standard`, `eco`, `fast` or `turbo`; the chosen one is `speed` in the model's settings (`""` is standard). |
| POST | `/api/models/unload` | → 202. Frees GPU memory (e.g. before gaming). Like select, it waits for a reply in progress and then answers with `"notice"`. |
| POST | `/api/models/settings` | `{"id":"...","settings":ModelSettings}` → `Model`. Reloads the model if it is loaded (once no reply is using it). |
| POST | `/api/models/rescan` | → 202 |
| POST | `/api/models/find` | PC only. Body `{}` → `ModelSearch`: folders with models (`.gguf`) that Oracle doesn't read yet, see below. Answers when the search is done: up to about 15 seconds. |
| POST | `/api/models/find/cancel` | PC only. Body `{}` → `{"ok":true}`. Ends a running search early; the waiting `find` request answers with what was found so far (`complete:false`). |
| POST | `/api/folders/list` | PC only. `{"path":"D:\\AI"}` → `FolderListing`: the sub-folders of that folder, by name. `{"path":""}` lists the user's folders and the drives. 400 when `path` is not the full path of a folder. |
| GET | `/api/catalog` | `[]CatalogEntry` |
| POST | `/api/models/download` | `{"id":"user/repo:QUANT"}` → 202. Progress appears in `Status.downloads`. |
| POST | `/api/models/download/cancel` | `{"id":"..."}` |
| DELETE | `/api/models?id=...` | deletes a downloaded (cache) model; never touches your own folders |

### Models that are already on the PC

The first-run setup and Settings → Models use these to find models the owner already has. Both only
work from the PC itself (a paired device gets 403, an API key too), and neither changes anything:
a folder is used by adding it to `modelFolders` with `PUT /api/settings` (which reads it).

`POST /api/models/find` looks in the model folders of other local-AI apps (LM Studio, Jan, GPT4All and
others), in Desktop, Documents and Downloads, in the user's own folder and in the top levels of
every fixed drive. It never follows links or junctions, skips Windows, program, hidden and system
folders, the recycle bin and online-only cloud files, reads only the first bytes of each `.gguf`
file, and stops after about 12 seconds. One search runs at a time: a second request waits for the
same answer.

```json
{"folders":[{"path":"D:\\LM Studio\\models","name":"models","app":"LM Studio",
             "models":2,"sizeBytes":24700000000,"names":["Phi 5 Mini","Qwen 3.6 35B A3B"]}],
 "complete":true,"ollama":false}
```

* `folders`: at most 12, other apps' folders first. Folders that `modelFolders` already covers are
  left out. `app` is `""` for a folder that belongs to no known app; `names` holds up to 3 model
  names.
* `complete`: `false` when time ran out (or the search was cancelled) before everything was looked
  at.
* `ollama`: `true` when models from Ollama are on the PC. They are kept in Ollama's own format,
  which Oracle can't read, so they are never in `folders`.
* 503 when too many searches and listings are still waiting for a disk to answer.

`POST /api/folders/list` gives the names of the folders in one folder. No file is listed or opened.

```json
{"path":"D:\\AI","name":"AI","parent":"D:\\",
 "folders":[{"name":"Models","path":"D:\\AI\\Models","models":3}],
 "models":3,"truncated":false,"usable":true,"error":""}
```

* `path` in the request: a full path (`D:\AI`, `\\nas\share\models`), at most 1024 characters;
  `""` for the top list. Relative paths, device paths (`\\?\`) and control characters get 400.
* `parent`: the folder above; `""` for a drive (the top list is above it) and `null` for the top
  list itself.
* `folders[].models`: how many models lie in that folder and the folders inside it, by file name.
  Left out when there was no time to count. In the top list each entry has `kind`: `"place"` (one
  of the user's folders) or `"drive"`. Hidden and system folders are not listed; at most 400
  folders are given (`truncated:true` when there were more).
* `usable`: whether this folder can be added as a model folder.
* `error`: `""`, or a plain-English reason why the folder can't be shown (it doesn't exist, it is
  protected, its drive is not connected or didn't answer within about 5 seconds). The answer is
  still 200. Folders on other computers (`\\computer\share`) are never opened by this route: they
  come back with `usable:true` and a reason in `error`.

## Chats (stored on the PC; every device sees the same history)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/chats` | `[]ChatSummary`, newest first. A chat in a project has `projectId`. `asking: true` (Oracle 3.9; absent otherwise): its reply waits for the person's answer to a question, for more than three seconds now. |
| POST | `/api/chats` | `{"title":"","systemPrompt":""}` → `Chat`. May carry `"projectId":"<id>"` and `"tools":{"web":bool,"screen":bool}`. With a `tools` object that has no `web` the chat gets the setting `webSearchDefault`; without `tools` (apps from before 2.0, which can't show web search) web search stays off, so a 2.0 app always sends `tools`, `{}` at least. 404 `That project doesn't exist any more.` |
| POST | `/api/chats/{id}/keep` | Oracle 3.10, `features` has `"temporary"`. Makes a temporary chat an ordinary one → `Chat`. A temporary chat is made with `"temporary": true` in `POST /api/chats` (not together with `projectId`): it is held in memory only, is in no list, and nothing in it is remembered or becomes an artifact. Whoever made it deletes it with `DELETE`; one that nobody used for a day goes by itself. |
| POST | `/api/chats/{id}/messages/{message}/branch` | Oracle 3.10, `features` has `"branch"`. A new chat with the messages up to this reply → 201 `Chat`. |
| GET | `/api/chats/{id}` | `Chat` (an in-progress reply is included with `pending:true`; a reply that was cut off because the model's context filled up while it was written has `truncated:true` and no `error`: its text is a normal reply, and clients show a note under it) |
| PATCH | `/api/chats/{id}` | any of `{"title":"...","systemPrompt":"...","starred":true,"projectId":"<id>","tools":{...},"effort":"low"}` → `Chat`. Absent keys are left as they are; `"projectId":""` takes the chat out of its project; in `tools` only the keys given change. `tools.screen: true` is for the PC only (403) and gets 409 with a plain reason when screen control can't be switched on in this chat. |
| DELETE | `/api/chats/{id}` | |
| POST | `/api/chats/{id}/send` | `{"content":"...","images":["data:image/jpeg;base64,..."]}` → `{"message":Message,"assistantId":"..."}`; 409 if already generating. Pictures are PNG, JPEG or GIF data URLs; anything else, WebP included, gets 400 with a message that names the picture (the web app converts WebP to PNG before sending). The reply is generated on the PC even if the phone disconnects. May carry `"force":"web_search"`: the reply's first step is a web search (400 for any other value; 409 `Web search is off in this chat.` or another plain reason when it can't be). May carry `"effort"`, the chat's [thinking level](#thinking) from now on. |
| POST | `/api/pictures` | `{"data":"<base64>"}` of a picture browsers can't show (HEIC as iPhones take it, TIFF; at most 20 MB) → `{"image":"data:image/jpeg;base64,..."}`, upright, at most 1600 pixels, ready for `images`. Read in a process of its own; one at a time. 400 `Oracle couldn't read this picture. Try a PNG or JPEG.`, 413 too large. |
| POST | `/api/chats/{id}/regenerate` | → `{"assistantId":"..."}` replaces the last reply. The body is optional: none, `{}`, `{"force":"web_search"}` and/or `{"effort":"low"}` as for send. |
| POST | `/api/chats/{id}/stop` | stops the reply in progress (keeps what was written). A stop that arrives while a send or regenerate is still being saved waits for it and stops that reply. Also stops the tools the reply is using. Never answered 423. |
| GET | `/api/chats/{id}/stream` | SSE, each `data:` is a `StreamEvent`: first `snapshot` (or `idle` when no reply is being written; it carries the chat's last reply as `message`, if there is one), then `delta`s and `step`s, then `done` or `error`. `done` and `error` carry the finished `message` (with `truncated:true` when the reply was cut off by a full context). Each event is one line: line-break characters inside the JSON (U+0085, U+2028, U+2029) are sent as `\u` escapes. Reconnect at any time to resume. A `snapshot` can also come in the middle (a slow reader, or since 3.8.1 text the reply took back because nothing had been checked for it): it replaces everything shown so far, and its text can be shorter. |

### Tools in a chat

Three facts keep older apps working: they ignore unknown keys, they ignore unknown stream event
types, and they stop following a reply at the first `done` or `error`. So a reply that uses tools
is still one assistant message with one `done`; `content` is always a string and `images` a list
of strings; there are no new message roles.

New keys of a `Chat`:

| Key | Type | Meaning | Absent means |
|---|---|---|---|
| `projectId` | string | The project this chat belongs to. | No project. |
| `tools` | `{"web": bool, "webBy": string}` | The chat's switches. `webBy`: who last changed web search, `"pc"` or a device id. The PC also gets `"screen": bool` (screen control is switched on for this chat; kept in memory only, so a restart switches it off) and, once it was switched off by a write from another device, `"screenWhy"`: the line saying so (`Switched off: this chat was changed from Alex's iPhone.`). | Web search off. |
| `systemPromptBy` | string | Who last changed `systemPrompt`: `"pc"` or a device id. | Not known (a chat from 1.0.x). |

New keys of a `Message`:

| Key | On | Type | Meaning |
|---|---|---|---|
| `via` | user | string | Where the message was sent from: `"pc"` or a device id. |
| `steps` | assistant | `[]Step`, at most 300 (80 before 3.12) | What the tools did in this reply, in order. A reply that took more keeps the newest (of the older half, steps that changed a file or went ahead without asking stay longer); the web page and the iPhone app go on showing the earlier ones they already have until the chat is opened again. Oracle adds two kinds of step itself (3.12): `tool: "work_time"` (id `w0`), how long the person asked it to work, and `tool: "progress_note"`, the notes that took the place of older steps in the model's context, whole in `note`. |
| `sources` | assistant | `[]Source`, at most 40 | What the reply could cite. Numbers start at 1 in every reply. |
| `notices` | assistant | list of at most 5 strings of at most 300 characters | Quiet lines under the reply (`Web search was skipped: this model can't use tools.`). |
| `stepsSummary` | assistant | string, at most 200 characters | The one-line summary of the work, written by the PC: `Thought for 9 s · Searched the web · Read a page`. |
| `stats.steps` | assistant | integer | Model calls in this reply (absent or 1 = a plain reply). |

```json
{"id": "m8c1...", "role": "assistant", "content": "The router mode was added in ... [1]",
 "modelId": "...", "modelName": "Gemma 4 12B", "createdAt": "2026-12-05T10:00:00.000Z",
 "steps": [
   {"id": "s1", "kind": "search", "tool": "web_search", "status": "done", "title": "Searched the web",
    "detail": "llama.cpp router mode", "result": "5 results · DuckDuckGo", "ms": 1240, "at": 412},
   {"id": "s2", "kind": "page", "tool": "read_page", "status": "done", "title": "Read a page",
    "detail": "example.org · Router mode explained", "result": "Part 1 of 3", "ms": 2110, "at": 655}],
 "sources": [
   {"n": 1, "kind": "web", "title": "Router mode explained", "url": "https://example.org/blog/router",
    "site": "example.org", "read": true, "cited": true},
   {"n": 2, "kind": "web", "title": "...", "url": "https://...", "site": "...", "read": false}],
 "notices": [],
 "stepsSummary": "Thought for 9 s · Searched the web · Read a page",
 "stats": {"promptTokens": 5210, "completionTokens": 640, "tokensPerSecond": 31.5, "durationMs": 41200, "steps": 3}}
```

`Step`: `id` (`"s1"`, `"s2"`, … within one message), `kind` (`"search"`, `"page"`, `"files"` or
`"screen"`; picks the icon, anything else is shown as a generic step), `tool` (its name), `status`
(`"running"`, `"waiting"`, `"done"`, `"error"`, `"refused"` or `"stopped"`), `title`, `detail`
(the query, site, file name or screen action), `result`, `error` (a plain sentence for `"error"`
and `"refused"`), `ms`, `at` (the length of the reply's `reasoning` when the step began: its place
among the thinking), `ask` (the question on the PC's bar while `"waiting"`), and for screen steps
`shot` (`"<run>/<n>"` of the screenshot, see [Screen control](#screen-control-and-the-test-report))
and `acted: true` (the action was carried out). `"refused"` also stands for a call that was not run
because a limit of the reply was reached, the model repeated itself, or no room was left. A call to
a tool that does not exist has the kind `"other"` and the title `Tried to use a tool`.

`Source`: `n`, `kind` (`"web"` or `"file"`), `title`, `read` (the model got its text) and `cited`
(the finished reply contains `[n]`); for the web `url`, `site` and `found` (a public search or news feed gave the
address; only then may Oracle ask a search service for a page it can't read itself); for a file `fileId`, `where`
(`"page 3"`, `"sheet Costs"`) and `quote` (the first 200 characters of the passage).

Tool result texts (page text, passages) and screenshots are not part of a message.

One new stream event:

```json
{"type": "step", "messageId": "m8c1...", "step": { ...the whole Step... }, "sources": [ ...new or changed Source entries, optional... ]}
```

It is sent when a step starts and at every change of it: insert the step, or replace the one with
the same `id`. Add the `sources` to the reply's: one whose `n` the reply already has replaces that
entry (a search result that was then opened with `read_page` comes again with `read: true`), any
other is appended. `snapshot`, `done` and `error` carry the whole message with
`steps`, `sources`, `notices` and `stepsSummary`, so a reader that reconnects needs nothing else.
`cited` and `stepsSummary` are only set in the finished message, and so is the notice that every
web search of the reply failed.
The text in `done` can differ from the streamed deltas (tool-call markup and links to addresses
that are neither a source nor typed by the user are taken out): show the `done` text.

A write by a caller that is not the PC to a chat that has screen control switched on (a message,
the system prompt, `projectId`, the web switch), or to that chat's project, works as usual and
switches screen control off for the chat.

### Waiting messages (the queue)

Listed in `Status.features` as `"queue"`. While a reply is being written, the message box stays
usable: a message sent then waits in the chat's queue and goes out by itself when the reply
finishes well. Each waiting message can be changed, removed, or sent at once ("Send now", which
stops the reply in progress, keeping what was written, like Stop).

| Method | Path | Notes |
|---|---|---|
| POST | `/api/chats/{id}/queue` | Body as for `send` (`content`, `images`, `effort`; no `force`) → `{"queue":[]QueuedMessage}`. When no reply is being written and nothing waits (the reply ended just before the message arrived) the message is sent at once instead: `{"queue":[],"sent":{"message":Message,"assistantId":"..."}}`. 409 `You can line up to 10 messages. ...` |
| PATCH | `/api/chats/{id}/queue/{item}` | `{"content":"..."}` → `{"queue":[...]}`. 404 when the message isn't waiting any more (it may have been sent). |
| DELETE | `/api/chats/{id}/queue/{item}` | → `{"queue":[...]}` (also when it was gone already). |
| POST | `/api/chats/{id}/queue/{item}/send` | "Send now" → `{"message":Message,"assistantId":"..."}`, as `send`. Stops the reply in progress first. The rest of the queue goes on as usual after the new reply. 404 when gone; on any other error the message stays where it was. Pressed on a device that is not the PC, the message goes out as sent from that device. |

`QueuedMessage`: `{"id":"...","content":"...","images":["data:..."],"via":"pc","createdAt":"...","effort":"low"}`
(`images` and `effort` only when given). `Chat.queue` holds the waiting messages, oldest first
(absent: none). They are stored on the PC, so they survive a reload and a restart.

The rules:

* The oldest waiting message is sent when a reply finishes **without an error**. After Stop, an
  error or a restart of Oracle, the messages wait (each with its Send now) until a reply finishes
  well again or someone presses Send now. A message sent while nothing runs and something waits
  joins the end of the queue.
* When a reply fails because no model could be loaded, the waiting messages would fail the same
  way: they are removed, and the reply gets the notice `The 2 waiting messages were removed
  because they couldn't be answered either. Fix the problem above, then send them again.`
* While screen control runs (every send would get 423) nothing is sent by itself; the oldest
  message goes out as soon as the run has ended.

Stream events: a `queue` event `{"type":"queue","queue":[...]}` whenever the queue changes while a
reply is being written; `snapshot`, `idle`, `done` and `error` carry `queue` when something waits
(absent: nothing). A `done` after which the next message was sent carries
`"next":{"messageId":"<the user message>","assistantId":"<its reply>"}`: open the chat's stream
again to follow that reply. Older apps ignore all of this and see the sent message the next time
they load the chat.

### What a paired device is not sent

In chats (`GET`, and the answers to `POST` and `PATCH`), in the `snapshot`, `step`, `delta`,
`done` and `error` events and in `Status.screen`, a reader that is not the PC gets:

* no `shot` in a step;
* `Type (12 characters)` in place of typed text in a step's `detail` and `ask` and in
  `screen.ask`: typed text can be something the model read on the screen;
* no `screen` key in `Chat.tools`;
* an empty `reasoning` in a reply in which screen control acted (it has a step of kind
  `screen`), and in its `delta` events from the first screen step on: the model thinks about
  what it sees on the screen.

A step of a run on *another* machine's screen (Oracle 3.3, `"remote": "<machine name>"`) is the
exception: it is sent whole to every device, with its picture, and such a reply keeps its
`reasoning`. The person follows and answers that run from the device they hold.

(For implementers of the backend: a step, or `Status.screen`, says that it shows typed text with
`"typed": <number of characters>`, and may give the wording for other readers in
`"public": {"detail": "...", "ask": "..."}`. The gateway removes `public`, and replaces lines that
begin `Type: ` or `after typing: ` in a screen step even when neither is given.)

## Oracle's own updates (2.1.1)

Oracle updates itself from its GitHub releases (`oracle/selfupdate.py`; the whole path is
described at the top of that file). `Status.appUpdate` (absent before 2.1.1, and `"appUpdate"`
in `features`):

```json
"appUpdate": { "state": "ready", "current": "2.1.1", "latest": "2.2.0", "canInstall": true,
               "mode": "auto", "checkedAt": "2026-12-09T03:00:00Z" }
```

* `state`: `"current"` (nothing newer), `"checking"`, `"available"` (a newer version is out),
  `"downloading"` (with `progress` 0..1), `"ready"` (downloaded and checked) or `"installing"`
  (Windows: Setup has started; it closes Oracle and starts the new version. Mac, 0.2: the
  update helper has started and Oracle quits a second later; the helper puts the new
  Oracle.app in place and opens it).
* `latest`: the newer version, when there is one. `skipped`: true when the owner went back from
  it (or skipped it): it is then not installed automatically.
* `canInstall`: false for Oracle run from source and for the portable copy, and on a Mac for an
  Oracle.app that can't change its own files (on the disk image, not yet moved to Applications,
  or an account that may not change Applications); they only say that a new version is out
  (`message` says what to do instead).
* `mode`: the setting `appUpdates`: `"auto"` (download, and install once Oracle has had nothing to
  do for 10 minutes), `"ask"` (download; install when asked) or `"off"` (no automatic checks).
* `message`: the last problem in plain English (GitHub unreachable, a damaged download that was
  deleted, an update that didn't finish, or (2.9) GitHub not showing the releases because the
  project is private).
* `updatedFrom`, `updatedAt`, `updateKind` (`"update"` or `"rollback"`): set after Oracle was
  updated (or went back), so a page can say so once and offer to go back.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/app-update` | The status above plus `notes` (the new version's release notes, Markdown), `url` (its page on GitHub), `publishedAt`, `size` (bytes) and `releasesUrl`. |
| POST | `/api/app-update/check` | `{}` → as GET, after asking GitHub now. |
| POST | `/api/app-update/install` | PC only. `{}` → 202 once Setup (Mac: the update helper) has started (it downloads and checks the file first if needed: `Oracle-Setup-v<version>.exe`, or `Oracle-v<version>-macOS.zip` on a Mac). 409 when there is nothing to install or this Oracle can't install updates. |
| POST | `/api/app-update/rollback` | PC only. `{}` → 202 `{"ok":true,"version":"2.1.1"}`: installs the version Oracle was updated from; the version left is skipped. |
| POST | `/api/app-update/skip` | PC only. `{"version":"2.2.0"}` → as GET: that version isn't installed automatically. Installing it by hand undoes this. |

## Settings, engine, remote

| Method | Path | Notes |
|---|---|---|
| GET | `/api/settings` | `Settings`, including `revision` (a number that changes whenever the settings change, on any device, the tray icon or Oracle itself) |
| PUT | `/api/settings` | `Settings` → `Settings` (applies start-at-login, remote mode, folders, etc.). See below. 503 while Oracle can't read its settings file (another program has it open): it runs on default settings until it can, and saves nothing over the file. |
| GET | `/api/engine` | `EngineInfo`. `classicUrl` is the address of llama.cpp's own chat page on the PC (`http://127.0.0.1:8485/`), or `""` when Oracle isn't serving it (its port is taken by another program). |
| POST | `/api/engine/install` | `{"backend":"auto"}` → 202 (also used to update). The build type asked for is remembered: automatic updates keep it. |
| POST | `/api/server/restart` | → 202 |
| GET | `/api/remote` | `RemoteStatus` |
| POST | `/api/remote` | `{"mode":"off"\|"tailscale"\|"lan"}` → `RemoteStatus`. A change of mode waits for a Yes on the PC while screen control is switched on ([Confirmed on the PC](#confirmed-on-the-pc)). |
| POST | `/api/remote` | PC only. `{"mode":"tailscale","resolve":"replace","target":"<conflict.target>"}` or `{"mode":"tailscale","resolve":"keep-both"}` → `RemoteStatus`. Settles a Tailscale conflict, see below. Can take up to 25 seconds. |

**llama.cpp updates itself (2.9).** With `checkUpdates` (look once a day) and `engineAutoUpdate` (PC only, default `true`) both on, a llama.cpp that Oracle installed (not one chosen with `engineBackend` `"custom"` or `--server`) is replaced once it is a week old: Oracle installs the newest build that has been out for a day, after it has had nothing to do for 10 minutes (no reply, thread, screen run or model download). While it works, `EngineStatus.state` is `"installing"`. If the new build doesn't start, Oracle uses the build from before again, doesn't install that one automatically again, waits a week before the next try, and `EngineStatus.message` says so. Machines lending their memory get the same build by themselves. Switched off by the environment variable `ORACLE_NO_SELF_UPDATE` (as Oracle's own updates).

**Settings revisions.** A page sends the whole `Settings` object back with the `revision` it
loaded. Only the fields that differ from the settings at that revision are applied, so a page
that loaded the settings a while ago doesn't undo changes made since somewhere else. Without
`revision` (or with the current one) every field sent is applied. A revision Oracle doesn't know
(never handed out, or too old) gets `409` "These settings were changed somewhere else … Reload the
page and try again." The response always carries the new `revision`. A paired device whose page
still lists a model folder that was removed on the PC after the page loaded also gets that `409`
(adding a folder it never had is a `403`).

**When the PC's Tailscale address is already in use.** Turning on Tailscale mode never overwrites
what Tailscale Serve already shares on the PC's address. `RemoteStatus` then has `state: "error"`,
a `message` that explains it in plain words (all an older page or the iPhone app needs), and next
to it `conflict` (absent otherwise):

| Field | |
|---|---|
| `target` | what is shared there now: an address (`"http://127.0.0.1:8765"`), a folder's path, or a few words (`"a text page"`). At most 200 characters. Send it back unchanged with `resolve: "replace"`. |
| `listening` | `true`: a program on the PC answers at `target` right now; `false`: nothing does (probably a leftover); `null`: can't be told (not an address on this PC) |
| `program` | the file name of that program (`"notes.exe"`) when Windows tells, else `""` |
| `summary` | one or two plain sentences on what is there (`message` is this plus where to settle it) |
| `address` | the address Oracle gets after "replace", e.g. `"https://pc.tail1234.ts.net"` |
| `canReplace` | `false` when Oracle can't remove it itself (a program holds it in its own `tailscale serve` window, or it is not something Oracle knows how to remove) |
| `keepBothUrl` | the address Oracle gets after "keep-both", e.g. `"https://pc.tail1234.ts.net:8443"`; `""` when no other port of the address is free |
| `command` | the terminal command that removes the other share by hand, or `""` |

The person at the PC then chooses, with `POST /api/remote` (`mode` must be `"tailscale"`):

* `"resolve": "replace"` with `"target"` exactly as the status showed it: removes that share and
  shares Oracle at `address` instead. Oracle reads Tailscale's configuration again first and
  removes the share only if it is still that `target`; otherwise nothing is removed and the answer
  is the status as it is now (usually the conflict again, with the new `target`).
* `"resolve": "keep-both"` (no `target`): leaves the other share alone and shares Oracle on another
  HTTPS port of the same address (8443, else 10000). `url` then carries the port
  (`https://pc.tail1234.ts.net:8443`), and so do pairing links and QR codes. Oracle keeps using
  that port from then on.

Neither touches other ports or paths of Tailscale Serve, and neither turns on Funnel. `400` for
anything else (`resolve` without `mode: "tailscale"`, an unknown `resolve`, `replace` without
`target`, `keep-both` with one, a `target` over 300 characters or not a string) and when Tailscale
refuses (the reason is in `error`); `403` for a paired device, always. When there is nothing to
settle any more the request simply turns Tailscale mode on.

`keepAwake` (on by default; any device may change it): while remote access is on, or the PC
lends itself to the user's other machines (`lendMachine`), and it runs on mains power, Oracle
keeps the system from putting it to sleep by itself. While a reply is being written, or another
machine is using this one, it does so whatever the setting says.

**Settings of web search and screen control** (all only changeable on the PC itself):

| Key | Type, default | Allowed | Notes |
|---|---|---|---|
| `webSearch` | bool, `true` | | Master switch. Off: no chat can search. |
| `webSearchDefault` | bool, `false` | | Web search switched on in new chats (it decides that new chats send words to a search service). |
| `searxngUrl` | string, `""` | `""`, or an `http://` / `https://` address of at most 300 characters without a user name or password | The owner's own search service. It may point at this PC or the home network on purpose. Changing it waits for a Yes on the PC while screen control is switched on. |
| `searchServices` | bool, `true` | | Oracle 3.11: search the whole web with Parallel, Exa and Tavily, services made for programs that need no account. Off: only the search pages and the last resort are asked. |
| `screenControl` | bool, `false` | | Master switch of screen control. Turning it on asks on the PC and needs "Check this PC" to have passed (403 `Screen control stays off.`, 409 `Check this PC first.`); turning it off stops a running screen run. |
| `screenConfirm` | `"each"` | only `"each"` | When to ask. Anything else: 400 `Oracle 2.0 asks before every action.` |
| `screenMaxActions` | int, `15` | 5 to 30 | |
| `screenMaxMinutes` | int, `10` | 2 to 30 | |
| `screenKeepDays` | int, `1` | 0, 1 or 7 | How long screenshots of screen runs are kept. 0: deleted when the run ends. |

A value of the wrong kind or outside its range gets 400 with a plain sentence. An old page sends
the whole settings object back with its revision, so keys it echoes unchanged are harmless, and it
does not send keys it doesn't know.

## Machines (2.9)

The user's other computers. A paired machine that lends itself can be used in two ways: its
models show up in this machine's model list and run there, and its memory can hold part of a
big model that runs here (`oracle/cluster.py`; how it works:
[docs/dev/MACHINES.md](dev/MACHINES.md)). `Status.machines`:

```json
"machines": { "lending": false, "usedBy": [], "paired": 2, "ready": 2, "lentBytes": 34359738368,
              "pairing": false }
```

`lending`: this machine lends itself (setting `lendMachine`); `usedBy`: names of the machines using
it now; `paired` / `ready`: machines this one may use, and how many a model can use now;
`lentBytes`: the memory they lend; `pairing`: a pairing code is showing.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/machines` | The Machines page: `this` (`id`, `name`, `os` `"windows"`/`"macos"`/`"linux"`, `memory` `{bytes, kind, label}`, `lending`, `lendingError`, `usedBy`, `port`, `addresses`, `cacheBytes`, `canLendMemory`, `lendMemory`, `ramBytes`), `machines` (each: `id`, `name`, `os`, `address`, `enabled`, `online`, `state` `ready`/`working`/`busy`/`installing`/`problem`/`off`/`paused`/`offline`/`waiting` with `stateText`, `rttMs`, `link` (`"quick"`/`"slow"`/`""` until measured) with `delayMs` and `linkText` (3.1: the connection check), `memory`, `installing` `{tag, progress}`, `version`, `pairedAt`, `lastSeen`, `quickSeal` (3.9: what goes to and from it is sealed with AES-256-GCM; also in `this`: whether this machine can), `models` (true when its models are in this machine's model list), `modelsText` (a sentence about them)), `users` (machines that may use this one: `id`, `name`, `os`, `pairedAt`, `active`), `found` (machines answering on the network, not paired yet), `pool` `{bytes, thisBytes, lentBytes, ready}`, `tag` (this machine's llama.cpp build) and, on the machine itself only, `pairing` (`open`, and while open `code` and `secondsLeft`). |
| POST | `/api/machines/search` | → `found` after asking the network (about 2 s). |
| POST | `/api/machines` | `{"address":"192.168.1.20","code":"123456"}` → 201, the new machine. 409 with a plain reason when it doesn't lend itself or shows no code, 403 for a wrong code, 502 when it can't be reached. |
| PATCH | `/api/machines/{id}` | `{"enabled":false}`: stop (or start again) using it, without forgetting it. |
| DELETE | `/api/machines/{id}` | Forget it (it is asked to forget this one too). |
| POST / DELETE | `/api/machines/pairing` | Show a new six-digit code for 10 minutes / hide it. |
| DELETE | `/api/machines/users/{id}` | Stop that machine using this one (it must pair again). |
| DELETE | `/api/machines/cache` | Delete the model parts other machines sent this one. |

Settings: `lendMachine` (bool), `machineName` (`""` = the computer's name), `lendMemory` (bool; a
PC with an NVIDIA card also lends its RAM), `smartSplit` (bool, default true, 3.1: a model across
machines uses only the machines and the kind of memory it needs; a model that does has `poolText`,
and `poolWarning` when one of those machines is on a slow connection). Per model, `ModelSettings.placement`: `"auto"` (default:
across the machines only when the model wouldn't run well on this one alone), `"local"` or `"pool"`.
Models get the fit verdicts `"pool"` and `"pool-partial"` when the machines together hold them.

**Models on another machine.** `GET /api/models` also lists the models of every paired machine
that lends itself. Their ids are `"<id there>@<machine key>"` (the key: 12 hex characters of that
machine's id), with `source: "machine"` and `machine: {"id": "<machine key>", "name": "Mac mini"}`.
Select, unload, settings and chats take these ids like any other; the model then loads and runs
on that machine, and this machine's memory stays free. Differences:

* Download and delete refuse them (they belong to the other machine).
* `POST /api/models/settings` keeps only the sampling settings and `systemPrompt` for them;
  memory, thinking, context and placement are set on the machine itself.
* While that machine can't be reached, select and chats get 503 with a sentence naming it.
* Oracle 3.1.1: while this machine shows another one's chats (Settings → Machines), `GET /api/models`
  is that machine's list, and each model has `where`: the machine it runs on as seen from here
  (`{"id": "<machine key>", "name"}`), or `null` for this machine's own. Use `where` when present.
  A machine that answers slowly keeps its models in the list.
* 503 too when that machine is busy with another model it can't unload for us (only models
  this machine loaded there are ever unloaded).

## One set of chats on every machine (3.0)

How it works: [docs/dev/SYNC.md](dev/SYNC.md). Settings: `chatsHome` (the id of a paired
machine, from `GET /api/machines`, whose chats this one shows; `""` = its own) and `shareChats`
(bool, default true: the machines that paired with this one may show its chats). Both PC-only.

While this machine shows another one's chats, these requests are answered by that machine
(the "home"), exactly as it answers them: everything under `/api/chats`, `/api/projects`,
`/api/artifacts`, `/api/memory`, `/api/lessons`, `/api/reminders` and `/api/workfolders`, plus
`GET` / `DELETE /api/models` and `POST /api/models/select|unload|reload|settings|context`. All
other routes stay this machine's. 503 with a sentence naming the home when it stopped answering
in the middle; 508 when a request has passed three Oracles (machines set to show each other's
chats in a circle).

`Status.chats`: `{"version": 12}`, changes whenever the list of chats or projects does (a chat
added, removed, renamed, starred, moved, given a message; a reply started, ended, or waits for
an answer (`ChatSummary.asking`) or no longer; any project change). Clients ask for the lists again when it changes.

While linked, `Status` takes `model`, `threads`, `memory`, `lessons`, `reminders`, `workFolders`
and `chats` from the home, and `firstRun` is false. `features` is the home's (what the chats can
do there) except `appUpdate`, `voice`, `talk` and `monitor`, which are this machine's; `screen`
is left out (screen control would act on the home).

`Status.sync`:

```json
"sync": { "state": "linked", "home": "<machine id>", "name": "Mac mini",
          "text": "Your chats and projects live on Mac mini.", "moving": 0, "sharing": ["Gaming PC"] }
```

`state`: `off` (this machine shows its own chats), `linked`, `offline` (the home can't be reached:
this machine's own chats are shown, and move home later), `refused` (the home doesn't share its
chats), `old` (the home runs an Oracle older than 3.0, which can't share them), `loop` (the home shows this machine's chats itself, or those of a machine that does),
`missing` (the home isn't paired any more). `moving`: chats and projects of this machine still to
move home; `problem`: why one stays; `sharing`: the machines that show this one's chats. While
linked, `chain` lists the ids of the machines whose chats this one shows, the home first, then
the home's own home and so on (at most 8): a machine that finds its own id in its home's `chain`
doesn't follow it (`loop`).

| Method | Path | Notes |
|---|---|---|
| POST | `/api/chats/import` | Only for another machine's Oracle (the paired device this machine made for it; 403 for anyone else). `{"chat": Chat, "origin": "<machine id>:<chat id>", "projectId"?, "reminders"?: [{"message", "at"}]}` → 201 with the chat kept here under its own id (a new one if that is taken or was deleted here), or 200 with the one kept before for the same `origin` (then nothing else is added). The chat's own project, queue and unknown keys are dropped; a reply that was being written is marked interrupted; its artifacts are kept again here; `reminders` (at most 50, `at` in seconds since 1970) wait here from then on, in that chat. |

## Working on your other machines (3.3)

How it works: [docs/dev/REACH.md](dev/REACH.md). `features` has `"reach"`. Settings:
`shareFolders` and `shareScreen` (bool, default false, PC-only): the machines paired with this one
may work in its folders / use its screen. `shareCommands` (3.7, the same) lets them run commands here,
while `codeRun` is on too. Since 3.12 only the machines in `shareCommandsWith` may (a list of the
`key`s in `GET /api/reach`, default `[]`, PC-only; 400 for a machine that isn't paired): none may until one is chosen. A
key holds for one pairing, so a machine that is paired again starts without it. Taking it away, or removing the machine,
stops what it is running here.

`Status.reach` (from the home while this machine shows another one's chats):

```json
"reach": { "machines": [{"id": "<machine id>", "name": "Gaming PC", "online": true, "shares": true,
                         "folders": 1, "screen": true, "screenWhy": "", "commands": false,
                         "commandsAway": false}],
           "screens": {"<chat id>": "<machine id>"}, "running": {"<chat id>": "Gaming PC"},
           "noCommands": "" }
```

`machines`: the machines this one uses, and what each lets it use. `screens`: the chats switched
on for another machine's screen. `running`: the runs under way. Since 3.12 `commandsAway` says that a machine
let this one run commands when it last answered, but doesn't answer now, and `noCommands` why no chat can run a
command at all now and what would change that (`""` when one can). The model is told the same, and a reply that
speaks of running something then has it among its `notices`.

`GET /api/workfolders` lists, after this machine's own folders, the folders on those machines:
`{"id": "<machine id>.<folder id there>", "name": "Notes on Gaming PC", "access", "remote":
"<machine id>", "machine": "Gaming PC", "there": "Notes", "path": ""}`. Their ids go into a
chat's `folders` like any other (not into a project's). They are added, changed and removed on
their own machine. `Status.workFolders.version` changes when they do.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/reach` | What *this* machine lets its other machines use (always this machine, also while it shows another one's chats): `{"shareFolders", "shareScreen", "shareCommands", "codeRun", "lending", "folders": [WorkFolder], "users": [names], "commandMachines": [{"id", "name", "key", "on"}] (3.12: the paired machines, and which may run commands here), "usedBy": [names of machines using its screen now], "screen": {"has", "enabled", "checked", "available", "checkMessage"}}`. |
| POST / PATCH / DELETE | `/api/reach/folders`, `/api/reach/folders/{id}` | The same as `/api/workfolders…`, for this machine's own list (always this machine). |
| POST | `/api/chats/{id}/screen-machine` | `{"machine": "<machine id>"}` switches the chat on for that machine's screen, `{"machine": ""}` off → `{"machine"}`. Any paired device may. `409` with the reason when that machine isn't paired, doesn't answer, doesn't share its screen, or the loaded model can't run a screen. |

A step of a run on another machine's screen has `"remote": "<machine name>"`. While it waits it
has `askId` and `askKind` (`"screen"`: Allow / Skip, `"pause"`: Continue / Stop) and is answered
with `POST /api/chats/{id}/steps/{step}/answer {"answer": "allow" | "deny", "askId"}` from any
device. Such steps are sent whole to paired devices (see "What a paired device is not sent"), and
`GET /api/chats/{id}/shots/{run}/{n}.jpg` serves their pictures to paired devices too.

## Projects

Chats grouped under instructions and files. Listed in `Status.features` as `"projects"`. Paired
devices may do everything here (a paired device can already set a chat's system prompt and delete
every chat); who did it is recorded (`instructionsBy`, `addedBy`: `"pc"` or a device id).

| Method | Path | Notes |
|---|---|---|
| GET | `/api/projects` | `[]ProjectSummary` `{id, name, description, starred, updatedAt, files, chats}` (`files` and `chats` are counts): starred first, then newest activity |
| POST | `/api/projects` | `{"name":"...","description":"...","instructions":"..."}` (the last two optional) → 201 `Project`. Another machine's Oracle, moving a project here, also sends `"id"`, which is kept when it is free; from anyone else it is ignored. 400 `Give the project a name.` · 409 `You can have up to 200 projects.` |
| GET | `/api/projects/{id}` | `Project` = the summary with `files` as the list `[]ProjectFile` (newest first), plus `createdAt`, `instructions`, `instructionsBy` and `knowledge`. 404 `That project doesn't exist any more.` |
| PATCH | `/api/projects/{id}` | any of `name`, `description`, `instructions`, `starred` → `Project` |
| DELETE | `/api/projects/{id}?chats=keep` | → `{"ok":true}`. `chats=keep` (the default) leaves the project's chats as ordinary chats; `chats=delete` deletes them too. |
| POST | `/api/projects/{id}/files` | `{"name":"Offer roof.pdf","data":"<base64>"}` → 201 `ProjectFile` with `status:"processing"`. See below. |
| DELETE | `/api/projects/{id}/files/{fileId}` | → `{"ok":true}`. 404 `That file isn't in the project any more.` |
| GET | `/api/projects/{id}/files/{fileId}/text?offset=0&limit=20000` | `{"text":"...","offset":0,"total":48211}`: the text the model reads, in pieces. `offset` 0 or more, `limit` 1 to 200,000 (400 outside that; nothing is clamped). |
| GET | `/api/projects/{id}/files/{fileId}/download` | the original bytes, always as a download (see below) |

```json
ProjectFile: {"id": "a1b2c3d4e5f6", "name": "Offer roof.pdf", "kind": "pdf", "sizeBytes": 482113,
              "addedAt": "...", "addedBy": "pc", "status": "ready", "note": "", "textChars": 48211,
              "pages": 14, "truncated": false}
knowledge:   {"mode": "full", "tokens": 12034, "budget": 13107, "contextSize": 32768, "exact": true,
              "modelId": "...", "modelName": "Gemma 4 12B", "canSearch": true}
```

* `status`: `processing` (being read), `ready`, `empty` (no text found) or `failed` (`note` says
  why). While a file is `processing`, read `GET /api/projects/{id}` again every second.
* `knowledge.mode`: `full` (the model reads all the files), `search` (it looks things up in them),
  `auto`, or absent when no model is selected. `exact: false`: `tokens` is an estimate.
  `knowledge` is worked out for the selected model as for a new chat in this project. `mode`,
  `budget` and `canSearch` are present once that model's context size is known (now, or from the
  last time it was loaded); `contextSize` only while it is loaded (or asleep): without it, show
  that a model has to be loaded to see how much of the project it can read.
* In a chat of a project every reply carries the file sources it was given (`kind: "file"`,
  `read: true`): each file when they are read in full, else the passages put in front of the
  message, numbered from 1. A chat whose `projectId` names a project that is gone is answered as
  an ordinary chat and is shown without `projectId`.
* Limits: 200 projects; name 200, description 2,000, instructions 200,000 characters; 50 files per
  project, 20 MB each, 2 GB for all projects together; file names are cleaned and cut to 120
  characters.
* Ids of projects and files look like chat ids (`[a-f0-9]{8,32}`); anything else is a 404.

**Uploading.** The body is JSON of at most 28 MiB (a 20 MB file as base64). The checks run in this
order, so that a device can fill neither memory nor the disk:

1. `Content-Length`: missing → 411; over 28 MiB → 413 `This file is larger than 20 MB.`
2. One upload at a time for the whole PC: another one is running → 409 `Another file is being
   uploaded. Try again in a moment.` (Clients upload one file after the other.)
3. The project's limits, before the body is read: 404 gone · 409 already there, project full or
   too many files waiting to be read · 507 all projects together too large, or the disk almost full.
4. The body: 400 without a name, when `data` is not base64, when the file is empty or of a kind
   Oracle can't read (the sentence names the kinds) · 413 when the file itself is over 20 MB · 408
   when the body took more than 5 minutes to arrive.

**Downloading.** A file somebody added is never shown as a page of Oracle, whatever it contains:

```
Content-Type: application/octet-stream
Content-Disposition: attachment; filename="Offer roof.pdf"; filename*=UTF-8''Offer%20roof.pdf
Content-Security-Policy: sandbox
X-Content-Type-Options: nosniff
```

`filename` is plain ASCII (other characters become `_`), `filename*` carries the real name; neither
holds quotes, control characters or path separators.

## Artifacts, memory and threads (2.1)

Listed in `Status.features` as `"artifacts"`, `"memory"` and `"threads"` (absent on a 2.0 PC:
then none of these routes exist). A paired device may use all of it; who did something is
recorded (`by`, `startedBy`: `"pc"` or a device id). Like every route that changes something,
`POST`, `PATCH` and `DELETE` need `Content-Type: application/json` (send `{}` when there is
nothing to say).

New in `Status`:

```json
"threads": { "version": 12, "working": "<chat id or empty>", "queued": 1, "waiting": 0, "review": 2 },
"memory":  { "version": 4, "learning": false }
```

`threads.version` goes up whenever a thread changes and whenever a reply starts or ends in a
project chat or a thread: read the project (or the open chat) again then. `review` counts threads
that are ready to look at or have failed. `memory.version` goes up when any note changes;
`learning` is true while Oracle updates its memory after a chat.

### Artifacts

The model writes an artifact in its reply as a line `Artifact: <title>` followed by one fenced
code block. The PC keeps it when the reply ends and notes it on the message:
`Message.artifacts = [{id, version, title, kind, language, at}]` (`at`: its place among the
artifacts of the text). The same title in the same chat is a new version of the same artifact.
A client that knows nothing of this simply shows the code block.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/artifacts?chat=<id>` or `?project=<id>` | `{"artifacts": []Artifact}` without contents, newest first; with neither, all of them. `Artifact` = `{id, chatId, chatTitle, projectId?, title, kind, language, version, versions, chars, createdAt, updatedAt}` (`version` = the newest one's number, `versions` = how many are kept); `kind` is `html`, `svg`, `markdown`, `code` or `text` |
| GET | `/api/artifacts/{id}` | the artifact plus `history`: every kept version `{n, content, createdAt, messageId?, modelName?, by?}` (40 at most). 404 when it is gone |
| POST | `/api/artifacts/{id}/versions` | `{"content":"..."}` → 201, the artifact with the new version (an edit by hand). 400 empty · 413 over 1,000,000 characters |
| PATCH | `/api/artifacts/{id}` | `{"title":"..."}` → the artifact |
| DELETE | `/api/artifacts/{id}` | → `{"ok":true}`. Deleting a chat deletes what it made |
| GET | `/api/artifacts/{id}/versions/{n}/view` | the live preview as `text/html` for a frame of Oracle's own page (`html` and `svg` only; 404 for other kinds). Served with `Content-Security-Policy: sandbox allow-scripts; default-src 'none'; …`: its scripts run with an origin of their own and can load or reach nothing |
| GET | `/api/artifacts/{id}/versions/{n}/download` | the version as a file (`Content-Disposition: attachment`) |

### Memory

`/api/memory…` is Oracle's own memory; `/api/projects/{id}/memory…` is a project's, with the same
routes. A memory is a set of notes, one per subject; a note's text is lines that start with `- `.
With the setting `memory` on, the notes are part of what the model is told before every reply
(a chat in a project gets both memories). With `memoryAuto` on, Oracle updates its memory by
itself after a reply, when nothing else is being written.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/memory` | `{scope, enabled, auto, notes: [{id, name, description, updatedAt, chars, facts}], recent: []MemoryChange, folder?}`. `recent` = what was learned or dropped lately, newest first: `{at, action: "remember"\|"forget"\|"tidy", scope, subject, fact, chatId, chatTitle}`. `folder` (where the notes are kept) is sent to the PC only |
| GET | `/api/memory/notes/{note}` | the note with its `text` |
| POST | `/api/memory/notes` | `{"name":"...","text":"..."}` → 201 the note. 400 no name · 409 a note with that name exists, or 100 notes already |
| PATCH | `/api/memory/notes/{note}` | any of `name`, `text` → the note |
| DELETE | `/api/memory/notes/{note}` | → `{"ok":true}` |
| DELETE | `/api/memory` | clears the whole memory → `{"ok":true}` |
| GET | `/api/memory/export` | every note as one Markdown file (a download) |

### The project chat and threads

A project has one chat of its own (`Chat.kind = "project-chat"`). Its model is offered the tools
`start_thread`, `list_threads`, `read_thread`, `message_thread` and `remember`. A thread is a chat
with `kind = "thread"` and a record `Chat.thread`:

```json
{ "state": "working", "task": "…", "checklist": [{"text": "Read the offers", "state": "done"}],
  "result": "", "question": "", "options": [], "note": "", "startedBy": "project-chat",
  "parentId": "<the project chat>", "createdAt": "…", "startedAt": "…", "finishedAt": "…" }
```

`state` is `queued`, `working`, `waiting` (it asked the person something: `question`, `options`),
`review` (finished, not looked at yet), `done`, `failed` or `stopped`. A thread's model is offered
`update_checklist`, `remember`, `finish` and `ask_user`. The PC runs one thread at a time; the
others wait as `queued`. What Oracle sends in these chats itself are user messages with
`Message.via` = `"oracle:task"` (the task), `"oracle:go-on"`, `"oracle:report"` (a thread's report
in the project chat) or `"oracle:note"`: draw them as notes, not as the person's own words. A
message the person sends in a thread is theirs as in any chat (it answers a waiting question).
In `GET /api/chats`, summaries of these chats carry `kind` and `thread`; leave them out of the
ordinary chat list.

| Method | Path | Notes |
|---|---|---|
| POST | `/api/projects/{id}/chat` | → the project's own `Chat` (made the first time it is asked for) |
| POST | `/api/projects/{id}/threads` | `{"title":"...","task":"..."}` (`title` optional) → 201 the thread's `Chat`, `state: "queued"`. 400 no task · 409 too many unfinished threads in the project |
| POST | `/api/chats/{id}/thread` | `{"action":"stop"\|"resume"\|"done"\|"answer","answer":"..."}` → the `Chat`. 409 `That chat is not a thread.`, or the action does not fit its state |

`ProjectSummary` gains `threads` (not finished) and `review` (ready to look at, or failed), and
`chats` no longer counts these chats. `Project` gains `chatId` (`""` until the project chat was
opened), `threads` (their chat summaries, each with `thread` and `generating`), `artifacts` and
`memoryNotes` (counts). New step kinds in replies: `thread`, `thread-info`, `memory`, `checklist`.
New settings: `artifacts`, `memory`, `memoryAuto` (all `true` by default) and `rainStrength`
(`"quiet"` or `"full"`, beside `digitalRain`).

## Web search

Listed in `Status.features` as `"tools"`. The per-chat switch is `Chat.tools.web`; the master
switch is the setting `webSearch`.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/web/status` | `{"enabled":bool,"providers":[{"id","name","state","message","until"}]}`: `enabled` = the setting `webSearch`; one entry per search service in the order they are tried; `state` = `"ok"`, `"resting"` (it turned Oracle away; tried again at `until`), `"unknown"` or `"error"`; `message` is a plain sentence. |
| POST | `/api/web/search` | Oracle 3.10 (feature `separateSearch`). `{"query"}` (at most 150 characters) → `{"results":[{"title","url","site","snippet"}],"provider","limited"}`: a search the person typed, outside every chat and model; nothing of it is kept. 409 while the setting `webSearch` is off. |
| GET | `/api/server-start/state` | Oracle 3.10, PC only. How the always-on Mac starts Oracle: `{"mode":"server"\|"interactive"\|"custom","keepAwake","startAtLogin","openChatOnStartup"}`. 404 when none is set up (`/api/machines` says so: `this.serverStart`), 502 when it doesn't answer. |
| POST | `/api/server-start` | PC only. `{"mode":"server"\|"interactive"}` → the same shape, read back from the Mac. |
| POST | `/api/web/test` | PC only. `{}` → the same shape after one live query per service, plus `"offline":bool` (nothing answered at all). |

The services since 3.11, in the order they are tried (`id`): the owner's `searxng` (only when
the setting `searxngUrl` has an address), then the services made for programs `parallel`, `exa`
and `tavily` (only while the setting `searchServices` is on), then the search pages `startpage`, `duckduckgo-lite`,
`duckduckgo` and `mojeek`, then the last resort `bing-news` and `wikipedia`, which are asked
together only when no search page answered. Every one is asked under Oracle's own name
(`OracleLocalAI/<major.minor>`); a search page that refuses programs reads `"resting"` for 30
minutes, a service whose free searches are used up for 10. A search step that only had the last resort carries `"limited": true`, and when every
search of a reply was like that the message gets the notice `Web search was limited this time:
the search services weren't answering, so only news headlines and Wikipedia were searched.`

## Thinking

How much the model thinks before it answers. Listed in `Status.features` as `"effort"`; a PC
without it ignores the key and keeps its own setting (the 1.0.x behaviour). The level belongs to a
chat and never reloads the model: it only changes the request the PC makes to llama.cpp.

The levels: `"auto"` (the model's own setting; the default), `"off"`, `"low"`, `"medium"`,
`"high"`. Any other value gets 400 `“effort” must be “auto”, “off”, “low”, “medium” or “high”.`

| Where | Key | Meaning | Absent means |
|---|---|---|---|
| `Chat` | `effort` | The chat's level. `"auto"` is never stored. | Auto. |
| `PATCH /api/chats/{id}` | `effort` | Sets the chat's level (`"auto"` clears it). | Unchanged. |
| `send` / `regenerate` body | `effort` | The level for this reply, and the chat's level from now on. | The chat's level. |
| `Message` (assistant) | `effort` | The level the reply was written with. | Auto, or a 1.0.x reply. |
| `Message` (assistant) | `retryEffort` | Set on a reply that thought until it ran out of room and never answered: the level its Retry offers (`regenerate` with `{"effort": retryEffort}`). | Plain Retry only. |
| `Status.model` | `thinking` | `true`: the loaded model can think; `false`: it can't (show why, offer another model). | Not known yet: offer every level. |
| `Status.model` | `effort` | The levels to offer besides `"auto"` (always offered): `["off","low","medium","high"]` for a model that can think; a model trained on fewer levels may lack `"medium"` or `"low"`; `[]` with `thinking:false`. | Every level. |
| `Model` (`GET /api/models`) | `thinking` | As above, for each model Oracle has seen loaded. | Not known. |

`Status.model.thinking` and `effort` come from the last time the model was loaded, so they are
there before it is loaded again. A chat keeps its level when the model changes; a level the new
model doesn't offer is used as the next one up (`medium` on a model with only `low` and `high` is
`high`), and every level is ignored by a model that can't think.

What the PC sends to llama.cpp (`/v1/chat/completions`) for each level, read from the model's chat
template (`/props`). `low`, `medium` and `high` also send `chat_template_kwargs.enable_thinking:
true`, so a model set to Off in its own settings still thinks:

| Level | Model with a thinking switch | Model trained on effort levels |
|---|---|---|
| `auto` | nothing | nothing |
| `off` | `chat_template_kwargs.enable_thinking: false` | the same |
| `low` | `thinking_budget_tokens: min(512, n_ctx/16)` | `reasoning_effort`: the lowest level the template knows |
| `medium` | `thinking_budget_tokens: min(2048, n_ctx/8)` | `reasoning_effort: "medium"`, or the middle level |
| `high` | `thinking_budget_tokens: min(8192, n_ctx/4)` | `reasoning_effort`: the highest level |

A budget comes with `reasoning_budget_message` (a short sentence that ends the thinking when the
budget is used up, so the model goes on to the answer). `n_ctx` is the loaded context size (8192
when not known); no budget is below 64 tokens. Every model call of a reply that uses tools gets the
same fields; when the tools part has to switch thinking off to finish the reply, the level's fields
are dropped for that call.

A reply that thought until it ran out of room ends with an `error` that says so, worded for the
level (`… Try again with less thinking, or start a new chat.`), and `retryEffort` when a lower
level can help.

## Context size (2.4)

How much of the chat the model can see at once. Listed in `Status.features` as `"context"`. The
size belongs to the model (it is `contextSize` of its [settings](#models)), so it applies to
every chat, and changing it reloads the model.

```
POST /api/models/context   {"id": "<model id>", "contextSize": 32768}
-> 200 {"model": Model, "notice": ""}
```

* `contextSize`: `0` Auto (Oracle picks a size that fits the PC), `-1` the model's maximum, or a
  number of tokens from 1024 (no more than `Status.model.contextMax` when that is known). Not a
  whole number: 400. Out of range: 400 with a sentence. Unknown model: 404.
* The model's other settings stay as they are (unlike `POST /api/models/settings`, which replaces
  them all).
* A loaded model loads again with the new size. While a reply uses it, the reload waits until the
  reply is finished and `notice` is a sentence that says so (show it); otherwise `notice` is `""`.
* Watch `Status.model`: `state` goes to `"loading"` and back to `"loaded"` with the new
  `contextSize`, or to `"failed"` when the size needs more memory than is free.

## Voice typing (2.2)

Listed in `Status.features` as `"voice"`. The person talks instead of typing: the app records
the microphone and sends the audio to the PC about once a second; the PC turns it into text with
whisper.cpp (`whisper-server`, run by Oracle on 127.0.0.1) and answers with the text so far, which
the app shows in the message box while the person is still talking. Nothing leaves the PC.

`Status.voice` (absent on an older PC):

```json
"voice": { "enabled": true, "state": "ready", "quality": "best", "model": "Best", "device": "gpu",
           "language": "auto", "running": false, "sessions": 0,
           "message": "", "progress": 0.0, "downloadMB": 0, "note": "" }
```

* `enabled`: the setting `voice` (the microphone in the message box). Off: hide the button.
* `state`: `"missing"` (needs its one-time download; `downloadMB` says about how much), `"installing"`
  (`progress` 0 to 1 and `message`, e.g. `Downloading the voice model… 120 / 610 MB`), `"ready"`,
  `"failed"` (the download failed; `message` says why, and the download can be started again) or
  `"unavailable"` (this PC can't run it; `message` says why: hide the button).
* `quality` (`fast`, `balanced`, `best`) and `device` (`gpu`, `cpu`) are what "Automatic" stands for
  on this PC; `model` is the quality's name. `running`: whisper.cpp is started (it stops by itself
  after 10 minutes without use, which frees its graphics memory for llama.cpp). `sessions`:
  dictations open now. `note`: a sentence to show in Settings, e.g. when the graphics card had no
  room and it runs on the processor.

| Method | Path | Notes |
|---|---|---|
| POST | `/api/voice/install` | `{}` → 202. Downloads whisper.cpp (from github.com/ggml-org/whisper.cpp releases: the CUDA build on an NVIDIA card, else the CPU build) and the voice model (from huggingface.co/ggerganov/whisper.cpp) for the current settings; follow it in `Status.voice`. Any paired device may start it (the microphone offers it). 409 when it is switched off or unavailable. |
| POST | `/api/voice/install/cancel` | `{}` → `{"ok":true}` |
| DELETE | `/api/voice` | PC only. `{}` → `{"ok":true}`: removes the programs and models. |
| POST | `/api/dictation` | `{}` → 201 `Dictation`. Starts a dictation for this device and starts whisper.cpp if needed (loading the model can take a few seconds; the audio sent meanwhile waits). 409 not set up yet or switched off, 429 four dictations are open already. |
| POST | `/api/dictation/{id}/audio` | `{"seq":1,"audio":"<base64>","final":false}` → `Dictation`. `audio`: 16 kHz mono 16-bit little-endian samples, at most 25 seconds per piece (the body at most 1.2 MB); `seq` counts the pieces from 1. A piece sent again with the same `seq` (a retry after a lost answer) is not added twice; a gap gets 409. With `"final": true` (the last piece, may be empty) the whole text is written down and the dictation ends. 404 for a dictation that ended or belongs to another device, 413 after 30 minutes. |
| DELETE | `/api/dictation/{id}` | `{}` → `{"ok":true}`: drops it (✕). |

`Dictation` is `{"id":"<24 hex>","text":"...","partial":"...","seconds":12.5,"language":"en"}`:
`text` is written down for good, `partial` is the best guess for what is being said now (it may
still change), so the message box shows `text + " " + partial`. A dictation without audio for two
minutes is dropped.

How long speech works: Whisper reads at most 30 seconds at a time, so the PC writes the dictation
down in pieces. Each piece of audio is transcribed with what is not yet fixed; after 12 seconds the
text up to the longest pause is fixed (from 24 seconds also without a pause, at Whisper's own
sentence ends), and the fixed text is given to Whisper as context so spelling and punctuation carry
on. Silence is never sent to Whisper, and the phrases it tends to invent for silence ("Thank you.")
and noise tags (`[BLANK_AUDIO]`, `(music)`) are removed.

**Settings** (any device may change them, except `voiceDevice`):

| Key | Type, default | Allowed | Notes |
|---|---|---|---|
| `voice` | bool, `true` | | The microphone in the message box. |
| `voiceQuality` | `"auto"` | `auto`, `fast`, `balanced`, `best` | Fast: base (82 MB), Balanced: small (264 MB), Best: large-v3-turbo (574 MB). Automatic: Best on an NVIDIA card or a Mac with Apple silicon, else Balanced (8 or more processor threads) or Fast. With the language English, Fast and Balanced use the English-only models. |
| `voiceLanguage` | `"auto"` | `auto` or one of 30 language codes (`en`, `es`, `fr`, `de`, …) | Auto: Whisper finds the language and keeps it after 4 seconds of speech. |
| `voiceDevice` | `"auto"` | `auto`, `gpu`, `cpu` | PC only. Where whisper.cpp runs. A Mac uses its own graphics (Metal) with the program inside Oracle.app and downloads only the model; elsewhere `gpu` needs an NVIDIA card. |

## Oracle's voice and voice conversations (2.2)

Listed in `Status.features` as `"talk"`. Talk with Oracle and hear it answer, like the Claude
app's voice mode: the app listens (a pause ends the person's turn), the turn is written down on the
PC like voice typing (a dictation, above), sent as a message with `"spoken": true`, and Oracle's
reply is said aloud sentence by sentence while it is still being written. Every reply also has
"Read aloud". Oracle's voice is Kokoro (82M parameters, Apache-2.0) run by sherpa-onnx in a helper
process on the PC's processor (no graphics memory); nothing leaves the PC.

`Status.speech` (absent on an older PC):

```json
"speech": { "enabled": true, "state": "ready", "message": "", "progress": 0.0, "downloadMB": 0,
            "voice": "af_heart", "speed": "unhurried", "running": false,
            "voices": [{"id": "af_heart", "name": "Heart", "description": "Warm and calm",
                        "accent": "us", "gender": "female"}],
            "languages": ["en", "zh"] }
```

* `enabled`: the setting `talk` (the conversation button and Read aloud). Off: hide them.
* `state`: as `Status.voice.state`: `"missing"` (one-time download of about `downloadMB`),
  `"installing"` (`progress`, `message`), `"ready"`, `"failed"` (`message` says why; start it again)
  or `"unavailable"` (`message` says why: hide the buttons).
* `voices`: the voices to choose from in Settings → Voice; `languages`: what it can say right now
  besides English. Another language's voice (Piper, about 65 to 110 MB; 22 languages) downloads
  the first time a reply in that language is to be said; until it is there, replies in it are
  answered in writing only.

A conversation needs both `Status.voice` and `Status.speech` ready; the button offers one question
that downloads whatever is missing (`/api/voice/install`, then `/api/speech/install`).

| Method | Path | Notes |
|---|---|---|
| POST | `/api/speech` | `{"text":"...","language"?:"zh","voice"?:"af_heart","speed"?:"natural"}` → `audio/wav` (mono 16-bit, 24 kHz for Kokoro). One or two sentences at a time (at most 1,200 characters said; Markdown is read as plain words). `language` picks a voice that speaks it (`""`: English or the chosen voice); `voice` and `speed` default to the settings. 409 switched off, not downloaded yet, or another language's voice is being fetched (the sentence says which), 422 no voice for that language, 413 too long, 503 the helper stopped (it starts again with the next sentence). |
| POST | `/api/speech/warm` | `{}` → `{"ok":true}`: loads the voice now (a conversation is starting), so the first answer isn't late. |
| POST | `/api/speech/install` | `{"language"?:"es"}` → 202. Downloads sherpa-onnx's voice files (Kokoro from github.com/k2-fsa/sherpa-onnx releases, checked against a fixed checksum; with `language`, that language's voice). Any paired device may start it. 409 when switched off or unavailable. |
| POST | `/api/speech/install/cancel` | `{}` → `{"ok":true}` |
| DELETE | `/api/speech` | PC only. `{}` → `{"ok":true}`: removes the voices. |

`send` takes `"spoken": true` for a message said in a conversation: the PC asks the model for an
answer that sounds natural read aloud (warm sentences, usually two to four; no headings, lists,
tables, links or emoji; code is shown in the chat but not read aloud), and the message carries
`spoken: true`.

**Settings** (any device may change them):

| Key | Type, default | Allowed | Notes |
|---|---|---|---|
| `talk` | bool, `true` | | Voice conversations and Read aloud. |
| `speakVoice` | `"af_heart"` | `af_heart`, `bf_emma`, `af_nicole`, `af_bella`, `bf_isabella`, `af_sarah`, `am_michael`, `bm_george`, `am_fenrir`, `bm_daniel` | Oracle's voice. Heart: warm and calm. |
| `speakSpeed` | `"unhurried"` | `slow`, `unhurried`, `natural`, `brisk` | How fast Oracle speaks. |
| `talkMode` | `"hands-free"` | `hands-free`, `push` | Hands-free: a pause ends your turn. Push: hold the circle while talking. |
| `talkInterrupt` | bool, `true` | | Talking while Oracle speaks stops it (hands-free). Off: tap the circle to stop it. |

## Message actions (2.2)

Listed in `Status.features` as `"messages"`. Like the Claude app: copy any message; edit one of
yours and send it again; write any reply again; earlier versions stay, with ‹ 1/2 › to go between
them; a thumbs up or down on a reply, which Oracle learns from; delete a message. An app that
doesn't see `"messages"` offers Copy and Retry of the last reply only, as before.

In a project chat or a thread (`Chat.kind`, Oracle works there by itself) messages can't be edited
or deleted and versions can't be switched: those routes answer 409 `Messages in a project chat or a
thread stay as they were: …`. Reactions and Copy work everywhere. While a reply is being written,
edit, delete, Retry and switching versions answer 409 (the same sentence as `send`).

New in `Message` (absent when not set):

| Key | Meaning |
|---|---|
| `versionCount` | This place in the chat has 2 or more versions (an edited message of the person's, or a reply written again). At most 10 are kept; the oldest goes first. |
| `version` | Which of them is shown, from 0 (the oldest). Absent with `versionCount`: the newest. |
| `reaction` | On a reply: `{"value":"up"\|"down","reasons":["Too long"],"note":"...","at":"..."}` (reasons only with `down`). |
| `spoken` | On the person's message: it was said in a voice conversation. |

A version is the message and everything that followed it, so going back to version 1 of an edited
message shows the reply it had then, and the rest of that conversation.

| Method | Path | Notes |
|---|---|---|
| POST | `/api/chats/{id}/messages/{m}/edit` | `{"content":"...","effort"?: "..."}` → `{"message": Message, "assistantId": "..."}`, like `send`: the person's message `m` with new words (its pictures stay) is answered again, and the stream follows the new reply. The old message and all that followed it stay as the previous version. 400 empty (and no pictures), 404 `m` is gone or is not the person's. |
| POST | `/api/chats/{id}/regenerate` | New key `"messageId"`: write that reply again (any reply, not only the last); the old one and all that followed it stay as the previous version. Without it, the last reply, as before. |
| POST | `/api/chats/{id}/messages/{m}/version` | `{"version": 0}` → `Chat`: shows that version of the place where `m` is (`m` is the message that carries `versionCount`). 404 no such version. |
| DELETE | `/api/chats/{id}/messages/{m}` | → `Chat`. A message of the person's goes with Oracle's reply to it; a reply goes alone. Where `m` has versions, only the one shown goes and the one before it is shown. |
| PUT | `/api/chats/{id}/messages/{m}/reaction` | `{"value":"up"\|"down"\|null,"reasons"?:[...],"note"?:"..."}` → `{"message": Message}`. `null` (or no `value`) takes it back. `reasons` (down only, others are dropped): `Not true`, `Didn't do what I asked`, `Too long`, `Too short`, `Should have searched the web`, `Hard to follow`, `Other`. `note`: at most 500 characters are kept. 409 while that reply is still being written. |

What Oracle does with a reaction: the next reply in that chat is told about it (with the reasons and
note, so it can do better at once, or keep doing what was liked); a reply written again after a
thumbs down is told what was wrong. Oracle's memory also looks at it like something the person
said, once things are quiet, and keeps what lasts (when Settings → Memory → "Learn from chats" is
on). It stays on the PC like the rest of the chat.

## Folders the model may work in (2.4)

Listed in `Status.features` as `"folders"`. The person shares folders on the PC with the model; in
a chat where a folder is on, the model gets the tools `list_folder`, `find_in_folder`, `open_file`
and, for a folder with `"access": "edit"`, `write_file`, `edit_file`, `move_file` and
`delete_file`. Files never leave the PC except as text in the reply. How the tools work is in
`oracle/tools/folders.py`; the list and the kept old versions are in `oracle/workfolders.py`.

`GET /api/workfolders` → `[WorkFolder]`:

```json
{"id": "3f2a9c1b7d4e", "name": "Notes", "path": "D:\\Notes", "access": "read",
 "addedAt": "2026-12-09T06:10:00Z", "projects": ["p-123"], "exists": true}
```

| Route | Body | Answer |
|---|---|---|
| `POST /api/workfolders` (PC only) | `{"path", "access": "read" \| "edit", "name"?}` | `201` WorkFolder. `400` for a drive, the whole user folder, Windows or Program Files, or Oracle's own folders; `409` for a folder already in the list or a 21st folder. |
| `PATCH /api/workfolders/{id}` | `{"access"?, "name"?}` | WorkFolder. Raising to `edit` is PC only (403). |
| `DELETE /api/workfolders/{id}` | | `{"ok": true}`. The folder is switched off everywhere; nothing on disk changes. |
| `POST /api/workfolders/changes/{change}/undo` | | `{"ok": true, "change": {...}}`: the file is put back as it was before the change (kept 7 days, `404` after). The step gets `"undone": true`. `409` when the file was changed again since, or something else now has its name. |
| `POST /api/chats/{id}/steps/{step}/answer` | `{"answer": "allow" \| "allow-all" \| "deny", "askId"?}` | `{"ok": true}`, or `409` when that step isn't waiting any more. `allow-all` allows every other change of the same reply. `askId` (2.6): the waiting step's `askId`, sent back as it came. Step ids start again with every reply, so without it an answer that arrives late could answer the question of a later reply; with it, such an answer gets `409`. A folder question still takes an answer without `askId` (apps before 2.6); a question with `"askOnce": true` does not. |

| Where | Key | Meaning | Absent means |
|---|---|---|---|
| `Chat` | `folders` | Ids of the folders switched on in this chat. | None. |
| `POST` / `PATCH /api/chats…` | `folders` | Exactly these folders on (unknown ids are dropped). | Unchanged. |
| `Project` | `folders` | Ids of the folders linked to the project: every chat and thread of it has them. | None. |
| `PATCH /api/projects/{id}` | `folders` | Exactly these folders linked. | Unchanged. |
| `Status` | `workFolders` | `{"version"}`: changes whenever the list changes; load it again then. | |
| `Settings` | `folderAsk` | `"changes"` (ask before each change, move and delete) or `"deletes"` (only before deleting). PC only. | `"changes"` |

**Folder steps.** Their `kind` is `"folder"` and `tool` the tool's name. Before a change the step
is `"waiting"` with `ask` (the question) and `diff` (a unified diff of the change, at most 12,000
characters); a client shows both with the three answers. The question waits until
somebody answers it or the reply is stopped (since 3.7; before, 10 minutes without an answer meant no). A step that changed something has `change` (the id for Undo) and `diff`.
`stepsSummary` adds `Looked in your folders`, `Changed 2 files`, `Moved a file`, `Deleted a file`.
A folder is never used in a chat that is switched on for the screen alone (`tools.screen`), or by council seats.

## Permissions: Ask, Auto or Bypass

Listed in `Status.features` as `"approvals"` (3.7). Who answers when a reply asks before it does
something: the person every time ("ask"), Oracle except where the risk is highest ("auto"), or
Oracle except where only the person may decide ("bypass", 3.8).

| Method | Path | Body | Answer |
| --- | --- | --- | --- |
| PUT | `/api/approvals` | `{"mode": "ask" \| "auto" \| "bypass"}`, `{"alwaysAsk": "..."}` or both | the same as `Status.approvals`, as it holds now; `400` for another value |

* `Status.approvals`: `{"mode", "bypass", "alwaysAsk"}`. In bypass `mode` is `"auto"` and `bypass` is
  `true`, so an app from before 3.8 shows Auto. A PC without the key `bypass` has neither the third mode
  nor the list: offer the first two choices only. A mode an app doesn't know counts as "ask".
* `alwaysAsk`: programs, folders or words with commas between, at most 1,000 characters. An action that
  touches one of them is asked about in every mode. It is meant for the programs that trade or pay: Oracle
  can't recognize every one of them by itself.
* The mode and the list belong to the machine that keeps the chats, so every device shows the same ones.
  Any paired device may change them, as any may answer the questions themselves.
* The rules are in one place, `oracle/risks.py` (what is risky) and `oracle/autopilot.py` (who answers); a
  client never decides by itself. Auto asks about deleting for good, sending something out, passwords and
  keys, changes to the computer or to Oracle, stopping programs, code straight from the internet, other
  computers, sensitive windows, anything that looks like trading or money, and whatever Oracle can't read. A
  message of the person that sets a limit ("ask me first") counts more than Auto. Bypass asks only about
  trading and money, the list, and starting a program that Oracle can't look into (it could be a trading
  one; `oracle/starts.py`).
* `Step.auto` is `true` on a step nobody was asked about ("Went ahead without asking"). `Step.autoWhy` is on
  a waiting step in Auto and Bypass: show "Oracle is asking because {autoWhy}.". Both are absent
  otherwise. `stepsSummary` adds `1 action without asking` or `3 actions without asking`.
* A question waits until somebody answers it or the reply is stopped. It never runs out by itself.

## Oracle's own tools (2.6)

Listed in `Status.features` as `"ownTools"`. In every ordinary chat (not a project chat or a
thread, not a council seat, not a screen run) a model that can call tools and has at least 12,000
tokens of context gets these tools without any switch in the chat. Each group has a setting:

| Setting | Default | Tools | What they do |
|---|---|---|---|
| `chatSearch` | `true` | `search_chats` | Looks for words in the person's earlier chats. A chat outside a project searches the chats outside projects; a chat in a project searches that project's chats. |
| `memory` (2.1) | `true` | `remember`, `recall` | Saves a lasting line in Oracle's memory the moment the person asks, and looks up what is saved. In a project chat `remember` can save to the project's memory. |
| `reminders` | `true` | `set_reminder`, `list_reminders`, `cancel_reminder` | See Reminders below. |
| `codeRun` | `false`, PC only | `run_python`, `run_command`, `running_programs` | Runs a short Python program on the PC (standard library only, 2 minutes at most) and returns what it printed. Since 3.7 also a command in its terminal (10 minutes at most), or a program that keeps running, such as a server. Whether the person is asked first depends on the mode under Permissions. |
| `tellTime` | `true` | none | Each message of the user in the request to the model begins with a line like `[Thursday, 10 December 2026, 9:23 PM]` (the PC's local time). The chat itself is stored and returned without it. |

A reply that only has these tools is an ordinary reply: no `notices`, the model's own sampling,
the whole context. Its steps have `kind` `"chats"`, `"memory"`, `"code"` or `"reminder"`.

**Commands (3.7).** `features` has `"commands"`. A `run_command` step is a code step too: `code` is the
command (at most 6,000 characters and 150 lines) and `ask` names the computer and the folder: `Run this
command on <name>, in <folder>?`, `Start this program on <name>, in <folder>, and keep it running?`; for
`running_programs`: `Stop this program on <name>, in <folder>?`. Since 3.8 Auto answers them when nothing in
the command, or in a script it starts, is risky.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/programs` | The programs a model started with a yes and left running: `{"programs": [{"id", "command", "folder", "started", "running", ...}]}`, the newest first. |
| POST | `/api/programs/{id}/stop` | Stops one, with everything it started. Any paired device may. The new list; `404` when it is gone. |

**Code steps.** A `run_python` step is `"waiting"` with `ask` (the question), `code` (the whole
program, however long: since 3.11.1 there is no limit below 1,000,000 characters), `"askOnce": true` and `askId` before it runs.
A client shows the program and two answers, sent with `POST /api/chats/{id}/steps/{step}/answer`
as for a folder step, together with the step's `askId`: `"allow"` or `"deny"` (`"allow-all"` is
taken as `"allow"` for this one program only). An answer without the right `askId` gets `409`
and runs nothing: nobody can approve a program they were not shown. Without an answer
it waits (since 3.7) until the reply is stopped. Afterwards the step keeps `code` and gains `output`
(what the program printed, at most 4,000 characters; for a program that was stopped after its
two minutes, what it had printed until then) and `problem` (the error it ended with). A program
with characters nobody can see (zero-width or direction characters, control characters) is
refused before any question is shown.
A program is not sandboxed: it runs as the person who runs Oracle, in the `code` folder of
Oracle's data folder, which is why there is no "always allow".

**Searching chats.** `GET /api/chats/search?q=<words>` → at most 40 entries, best first, one per
chat (every chat except project chats and threads):

```json
[{"chatId": "8f3c…", "title": "Roof", "updatedAt": "2026-12-01T10:00:00.000Z", "messageId": "m…",
  "role": "assistant", "createdAt": "2026-12-01T10:01:00.000Z", "inTitle": false,
  "snippet": "For a pitched roof, 20 cm of mineral wool is a good target."}]
```

A message matches when it has every word (whole words, any case); when none does, messages with
at least half of the words match. The route is asked while a person types, so the last word of
`q` counts from its first letters on (`insul` finds "insulation") unless a space follows it.
`inTitle: true` marks a chat found by its title alone (`messageId` is then `""`). `q` is at
most 200 characters; an empty `q` answers `[]`. One search runs at a time.

**Reminders.** `GET /api/reminders` →

```json
{"enabled": true, "version": 7,
 "waiting": [{"id": "a1b2c3d4e5f6", "message": "Call the dentist", "at": "2026-12-24T17:00:00Z",
              "chatId": "8f3c…", "chatTitle": "Dentist", "state": "waiting"}],
 "shown":   [{"id": "…", "message": "Tea", "at": "…", "chatId": "…", "chatTitle": "…", "state": "shown",
              "shownAt": "2026-12-10T05:00:01Z", "seen": false, "late": false}]}
```

`waiting` is sorted by time, `shown` (kept for a week) newest first. Times are UTC.

| Route | Answer |
|---|---|
| `DELETE /api/reminders/{id}` | `{"ok": true}`; `404` when it isn't in the list any more. |
| `POST /api/reminders/{id}/seen` | `{"ok": true}`: the person closed the reminder; no window shows it again. `404` when it isn't in the list any more. |

When a reminder is due, Oracle (which must be running; a reminder that came due while it was
closed is shown at the next start, marked `late`) does three things: it appends a message to the
chat the reminder was set in (`role` `"assistant"`, `content` `**Reminder:** <message>`, and the
key `reminder` with the reminder's id; while a reply is being written there it waits for it;
the message's words get what a reply's get: no link the chat is not entitled to),
it shows a Windows notification, and it changes `Status.reminders`:

| Where | Key | Meaning |
|---|---|---|
| `Status` | `reminders` | `{"version", "unseen"}`: `version` changes with every change of the list; `unseen` is how many shown reminders nobody has closed. Load `GET /api/reminders` again when either changes. Compare both: `version` counts from 1 again after every start of Oracle. |
| `Message` | `reminder` | The id of the reminder this message is. Such a message is not a reply: `regenerate` on it gets `400`; deleting it is fine. |

Reminders are made by the model's `set_reminder` tool; there is no route to add one.

## Live information (3.4)

Listed in `Status.features` as `"live"`. In every ordinary chat (not a project chat or a thread,
not a council seat, not a screen run) a model that can call tools and has at least 12,000 tokens
of context gets tools that look facts up straight from free public services, without any switch
in the chat. With less than 16,000 tokens of context it gets the first four only (eight tool
definitions take room). The user guide, with every service and what it is sent, is
[LIVE.md](LIVE.md).

| Tool | Step `kind` | What it looks up | Asked of |
|---|---|---|---|
| `get_weather` | `"weather"` | The weather now, the next hours and up to 10 days, air quality, and official warnings in the United States. | Open-Meteo, the US National Weather Service |
| `find_places` | `"places"` | Up to 8 places of a kind ("pharmacy"), of a kind narrowed down ("sushi restaurant") or by name ("Trader Joe's") around a point, nearest first. Of the places found by a name, the ones called exactly that come before the ones that only have the words in their name. "Airports" are the ones with airline flights (3.6.3). | OpenStreetMap's search (Nominatim), Photon; Oracle's own list for airports |
| `get_news` | `"news"` | Up to 8 headlines about a topic, or the top stories of the user's country or of a section. | Bing News, Google News |
| `get_time` | `"clock"` | The date and time in a place or a time zone, and the difference to the user's. | Worked out on the PC; the place search for a place |
| `get_directions` | `"route"` | By public transit (3.6, `mode` `"transit"`, with `depart_at` or `arrive_by`): up to 4 connections with lines, stops and times. Otherwise distance, time and the turns by car, by bike or on foot. A ferry or a car train is told as such; turns along ways without a name are folded into one line; of a long way the start, the end, every crossing and the longest stretches are told. The way to an airport ends at its terminal, "the nearest gas station" is the nearest one on the map, and a way that stops short of the place says so (3.6.3). | OSRM (the routers of OpenStreetMap Germany; OSRM's own for a car); Transitous for public transit, and on foot or by bike when OSRM doesn't answer or takes a ferry; Nominatim and Photon for terminals and the nearest of a kind |
| `convert_currency` | `"money"` | An amount in another currency, cryptocurrencies included. | Frankfurter, ExchangeRate-API, Coinbase, CoinGecko |
| `get_quote` | `"money"` | The price of a share, fund, index, commodity or cryptocurrency, with the day's change and range. | Yahoo Finance, Coinbase |
| `get_scores` | `"scores"` | Scores, schedules and standings of a league or a team. | ESPN |

With a Google Maps key (3.6, below) `find_places` and `get_directions` by car or public transit ask Google
first, and the services above when Google doesn't answer or the month's limit is reached.

A tool that needs a place and is given none uses the user's place. A place in words goes
through the place search (Open-Meteo, then Nominatim, then Photon). A name by itself that is no
big town and nothing in the user's own area ("Central Park", "Yosemite", "Bali") is also looked
up in Wikipedia, which gets the name and nothing else, and the best-known thing of that name is
taken. A postal code of digits gets its town from Open-Meteo and its own point from Nominatim,
or from Zippopotam where Nominatim's point is missing or lies in another town. The user's
country is tried first (Puerto Rico and the other US territories count as the United States); a
code found only in another country is answered, and the result says where it was found. A state
of the United States, a province of Canada, a state of Australia or a nation of the United
Kingdom named by itself is answered by its largest city, and the result says so.

**Settings** (`GET` / `PUT /api/settings`):

| Setting | Values | Default | Who may change it |
|---|---|---|---|
| `liveInfo` | bool: the tools above are offered, and Oracle may find the user's place | `true` | the PC |
| `location` | `"auto"`: the town of the PC's internet connection, as one of five public services sees it. `"manual"`: `locationPlace`. `"off"`: not known, the model asks. | `"auto"` | the PC |
| `locationPlace` | a city, an address or a postal code, at most 120 characters, one line | `""` | the PC |
| `units` | `"auto"` (by the country the user is in: °F and miles in the United States and the few other countries that use them, °C and miles in the United Kingdom, °C and kilometers elsewhere), `"us"`, `"metric"` | `"auto"` | any device |

A `PUT` with a value outside these gets `400` with a plain sentence. Changing any of the first
three makes Oracle look the place up again in the background.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/live/status` | `LiveStatus`, below. Any device. Also the moment Oracle looks the place up again when what it knows is old (never while a reply waits). |
| POST | `/api/live/locate` | PC only. `{}` → `LiveStatus` after finding the place afresh ("Check again"): answers kept from a moment ago are not reused. |

```json
{"enabled": true, "mode": "auto", "place": "Chicago, Illinois, United States", "ok": true,
 "message": "Found from this computer's internet connection. It is approximate.",
 "at": "2026-12-20T10:00:00+00:00", "looking": false, "unitsNow": "°F and miles"}
```

`enabled` is the setting `liveInfo`; `mode` the setting `location`; `place` the place in use
(`""` = none) and `ok` whether there is one; `message` one plain sentence about it, worded for
the reader (the PC's own page reads "this computer", another device "the computer running
Oracle"); `at` when it was found (`""` = never); `looking` while Oracle is finding it;
`unitsNow` the units in use (`"°F and miles"`, `"°C and kilometers"` or `"°C and miles"`). The
automatic place is not used when its time zone differs from the PC's clock, and `message` says
so. One place serves every device: a paired device has no control over it.

**In a reply.** The model is told where the user is in the system message (and that it is
approximate when it was found automatically, and that the user may be somewhere else when the
newest message came from another device). A lookup is a `Step` like any other:

```json
{"id": "s1", "kind": "weather", "tool": "get_weather", "status": "done", "title": "Checked the weather",
 "detail": "Chicago", "result": "28°F · Open-Meteo", "ms": 640, "at": 212}
```

Its sources are `Source` entries of `kind` `"web"` with an address a person can open (the
forecast's page, the place on openstreetmap.org, the route on the map, the article, the
league's page), numbered with the reply's other sources. A reply that only has these tools and
Oracle's own (2.6) is an ordinary reply: the model's own sampling, the whole context.

A lookup that did not work has `status: "error"` and `error` (a plain sentence). When the reason
was the internet or the service (not a place nobody knows or a question it can't use) the step
also carries `"outage": true`. For a kind of lookup that was tried and never worked in the
reply, `stepsSummary` reads `Couldn't check the weather` (`Couldn't look for places`, `Couldn't
read the news`, `Couldn't check the time`, `Couldn't get directions`, `Couldn't convert
currency`, `Couldn't look up a price`, `Couldn't check the scores`) where `Checked the weather`
would stand, and `notices` gains one line: `The weather lookup didn't work this time, so this
answer comes from what the model already knows.` (`… didn't work this time.` when the reply
did look something else up; `Some live lookups …` for more than one kind). An older app shows
these steps as generic steps and the notice as any other.

What is asked is never written to the log: no place, no coordinates, no question. With the
environment variable `ORACLE_NO_LIVE_INFO` set (to anything) no service is asked at all and
every lookup ends as if there were no connection; Oracle's own tests run that way.

## Google (3.6)

Listed in `Status.features` as `"google"`. The owner's own Google account (Gmail, Calendar, Drive)
and Google Maps key; the user guide is [GOOGLE.md](GOOGLE.md). Setting it up is for the PC only.

| Method | Path | Notes |
|---|---|---|
| GET | `/api/google/status` | `GoogleStatus`, below. Any device. Never holds a key, a secret or a token. |
| POST | `/api/google/client` | PC only. `{"client": "<text of the JSON file>"}`: the OAuth client ("Desktop app") the owner made at Google. `400` with a plain sentence when it is something else. Signs out. |
| POST | `/api/google/signin` | PC only. Opens Google's page in the PC's browser; the answer also has `url`, the page's address. Oracle waits a few minutes for Google's answer on `127.0.0.1`; `waiting` turns false when it came. |
| POST | `/api/google/signout` | PC only. Forgets the sign-in and tells Google to end it. |
| POST | `/api/google/maps` | PC only. `{"key": "..."}`; `""` removes it. |

```json
{"client": true, "signedIn": true, "email": "alex@example.com", "waiting": false, "problem": "",
 "allowed": {"mail": true, "calendar": true, "drive": true}, "mapsKey": false,
 "mapsUsage": {"places": {"used": 0, "limit": 900}, "routes": {"used": 0, "limit": 4500}}}
```

Settings (PC only, all `true`): `googleMail`, `googleCalendar`, `googleDrive`. A product's tools are
offered in ordinary chats when its setting is on, the owner is signed in and allowed it on
Google's page, the model can call tools and the context has 16,000 tokens or more.

| Tools | Step `kind` |
|---|---|
| `search_email`, `read_email`, `write_email`, `organize_email` | `"mail"` |
| `calendar_events`, `create_event`, `change_event` | `"calendar"` |
| `search_drive`, `read_drive_file`, `save_to_drive` | `"drive"` |

**Asking.** Everything that sends, saves, changes or deletes waits for the person. The step is then
`status: "waiting"` with `kind: "folder"`, `askId`, `askOnce: true` and in `diff` the whole text of
what will be sent (each line starts with a space), and is answered like a work folder's question. `askOnce`
means there is no "allow for this chat": apps show **Allow** and **Don't allow** only. Without an answer
in time nothing happens. After the answer the step has its own `kind` again.

## Lessons (2.7)

Oracle learns how to answer the person from how they reacted to its replies (`oracle/lessons.py`).
A **case** is a reply the person rated (`reaction`), asked for again (a retried reply, one with
other versions) or corrected in their next message ("No, …"). When the PC has been quiet for 15
minutes (no reply, no thread, the model loaded and awake), at most every 6 hours and with at
least two new cases, the loaded model is shown the new cases and the lessons there are, and
answers with at most three new lessons and the numbers of lessons to drop. A lesson that names a
web address, a secret, a tool, a permission, or tells the model to ignore or override something
is thrown away; one that says what a lesson says already is skipped. A reply that starts stops a
review at once (it is done again later). The lessons that are on are part of the system message
of every ordinary reply (not of a screen run), after the memory.

The setting `selfImprove`: `"auto"` (default; new lessons are on at once), `"ask"` (new lessons
are `"proposed"` until kept) or `"off"` (no reviews; the lessons there are still followed).

| Method | Path | Notes |
|---|---|---|
| GET | `/api/lessons` | `{mode, lessons: []Lesson, history: []LessonChange, lastReview, reviewing, max, report}`. `Lesson` = `{id, text, status: "on"\|"off"\|"proposed", by: "oracle"\|"you", createdAt, from: [{id, title}]}` (the chats it came from). `LessonChange` = `{id, at, action, lessonId, text, why, from, undoable}`, newest first; `action` is `learned`, `proposed`, `dropped`, `kept`, `turned down`, `added`, `edited`, `paused`, `resumed`, `deleted` or `undone`. `lastReview` = `{at, cases, learned, dropped, summary}` (`{}` before the first). `report` = `{models: [{id, name, up, down, retried, corrected, kinds: {code, writing, questions: {up, down}}}], tips: [string], trend: {before, since: {up, rated}} \| null}` from the newest 400 chats |
| POST | `/api/lessons` | `{"text":"..."}` (12 to 240 characters, no web address) → 201 the lesson, on at once. 400 bad text · 409 already 15 lessons on |
| PATCH | `/api/lessons/{id}` | any of `text`, `status` (`"on"`: follow it, also keeps a proposed one; `"off"`: pause it) → the lesson |
| DELETE | `/api/lessons/{id}` | → `{"ok":true}` (a proposed one is "turned down") |
| POST | `/api/lessons/changes/{id}/undo` | puts the lesson back as it was before that change → the same as GET. 409 when the lesson has changed since (only a change with `undoable` can be undone) |
| POST | `/api/lessons/review` | review now → 202 `{…}` without `report`. 409 no model loaded, Oracle busy, a review under way, or `selfImprove` is `"off"` |

`Status.lessons` = `{"version", "reviewing"}`: load `GET /api/lessons` again when either changes.
The person's own lessons (`by: "you"`) are never dropped by a review.

## The council (2.3)

Several local models work on a reply together before it is written. Listed in
`Status.features` as `"council"`; a PC without it ignores the key and every reply is written by
one model. The style belongs to a chat, like its [thinking level](#thinking). How the seats work
is in `oracle/council.py`; what follows is what a client sees.

The styles (`“council” must be one of: off, merge, review, debate, route, triumvirate, magi.` for
anything else, 400):

| Style | What happens |
|---|---|
| `off` | One model answers (never stored: a chat without `council` has none). |
| `merge` | Every seat answers; the chair combines the answers. |
| `review` | Seat 1 drafts, every other seat critiques the draft, seat 1 writes the final answer. |
| `debate` | Every seat answers, reads the others' answers and improves its own (1 to 3 rounds); the chair combines. |
| `route` | The chair picks the seat that suits the question; that seat answers. |
| `triumvirate` | A Builder, a Reviewer and an Optimizer: contract, build, review, fix (with spot checks), optimize, review of the changes. |
| `magi` | The chair proposes a reply; three judges vote. 2 of 3 carry it, 3 of 3 when a judge calls the stakes critical; a denied proposal is amended once and voted on again. |

| Where | Key | Meaning | Absent means |
|---|---|---|---|
| `Chat` | `council` | The chat's style (`"off"` is never stored). | Off. |
| `PATCH /api/chats/{id}` | `council` | Sets the chat's style (`"off"` clears it). | Unchanged. |
| `send` / `regenerate` / `queue` body | `council` | The style for this reply, and the chat's style from now on. | The chat's style. |
| `QueuedMessage` | `council` | The style it goes out with. | The chat's style. |
| `Message` (assistant) | `council` | What the council did for this reply (below). | One model wrote it. |
| `POST /api/chats` | (none) | A new chat starts with the setting `councilDefault`, unless the setting `council` is off. | |

A thread starts with the style of the chat that started it (or of its project's chat). A reply
that controls the screen is written by one model, with the notice
`The council sits out while Oracle controls the screen.` So is the answer to a message said in a
voice conversation (`"spoken": true`), which has to come quickly: its notice is
`The council sits out in voice conversations, so the answer comes right away.` The chat keeps its
style either way. With the setting `council` off, no reply convenes a council, whatever its chat's
style; the chats keep their styles for later.

With [message actions](#message-actions-22): Retry (`regenerate`, an older reply's too) convenes
the style it carries, else the chat's; a message edited and sent again is answered with the chat's
style. Every version of a reply keeps its own `council`, so `‹ 1/2 ›` shows each version's council.

Settings (`GET`/`PUT /api/settings`; any paired device may change them, like the other chat
settings):

| Key | Type | Meaning |
|---|---|---|
| `council` | bool, default `true` | The Council button in the message box. `false`: no button, and no reply convenes a council. |
| `councilDefault` | style, default `"off"` | The style new chats start with. |
| `councilLineups` | `{style: CouncilLineup}` | Who sits in each style's seats (every style but `off`). A `PUT` may send only some styles. |
| `councilLength` | `"short"` \| `"normal"` \| `"long"` | How long a seat's answer may be (768, 1536 or 3072 tokens). |
| `councilSideBySide` | bool, default `false` | Seats that share a model run at the same time. |
| `councilModelsAtOnce` | 1 to 3, default 1 | Models llama.cpp may keep loaded together while the Council is on (seats of different models then run together too). |

`CouncilLineup`: `seats` (Merge, Review, Debate, Route: 1 to 8; Triumvirate and Magi: exactly 3,
one per role), each `{"id", "name", "role", "model", "instructions"}`. `role`: `analyst`,
`creative`, `skeptic`, `expert`, `teacher` or `custom` (which needs `instructions`, at most 600
characters); the Triumvirate's `builder`, `reviewer`, `optimizer`; the Magi's `scientist`
(Melchior), `protector` (Balthasar), `intuitive` (Casper). `model`: a model id, `""` = the chat's
own model. `chair` (Merge, Debate, Route, Magi): the chair's model, `""` = the chat's. Options:
`rounds` (Debate, 1 to 3), `fixRounds` and `deltaRounds` (Triumvirate, 1 to 3), `amend` (Magi).
A lineup that breaks a rule gets 400 with a plain sentence, for example `Tell the seat “Doctor”
how to work: a custom role needs its own instructions.` or `A Merge council has 1 to 8 seats.`

### The council of a reply

```json
"council": {
  "style": "magi", "phase": "done", "ms": 4698,
  "seats": [{"n": 1, "id": "magi-scientist", "name": "Melchior", "role": "scientist", "roleLabel": "Scientist",
             "modelId": "gemma-4-12b-it-Q4_K_M", "modelName": "Gemma 4 12B"}, "..."],
  "chair": {"modelId": "gemma-4-12b-it-Q4_K_M", "modelName": "Gemma 4 12B"},
  "final": {"modelId": "gemma-4-12b-it-Q4_K_M", "modelName": "Gemma 4 12B"},
  "turns": [
    {"id": "c1", "kind": "proposal", "round": 1, "seat": 0, "status": "done", "text": "...", "tokens": 129, "ms": 1161},
    {"id": "c2", "kind": "vote", "round": 1, "seat": 1, "status": "done", "text": "REASONS: ...\nVOTE: APPROVE",
     "vote": "approve", "stakes": "critical", "tokens": 34, "ms": 306}, "..."],
  "magi": {"result": "denied", "round": 2, "approvals": 1, "denials": 2, "of": 3, "stakes": "critical", "required": 3,
           "rounds": [{"round": 1, "approvals": 1, "denials": 2, "of": 3, "stakes": "critical", "required": 3, "result": "denied"}, "..."]}
}
```

* `phase`: `seats` (the seats are at work), `final` (the answer is being written), `done`.
* `seats`: as they sat for this reply, `n` from 1. `problem`: why a seat sat this reply out (its
  model isn't installed, it can't look at the message's pictures). `standIn: true`: the chat's
  model took a Triumvirate or Magi seat whose own model couldn't sit.
* `turns`: every piece of work, in order. `kind`: `draft`, `critique`, `revision`, `route`,
  `contract`, `build`, `review`, `fix`, `spot-check`, `optimize`, `delta-review`, `proposal`,
  `vote`, `amend`. `seat`: a seat's `n`; `0` = the chair. `status`: `waiting`, `running`, `done`,
  `error`, `stopped`, `skipped`. `text`: what the seat wrote (at most 20,000 characters).
  `thinking: true` while its model thinks before writing, `cut: true` when it ran out of room
  part-way. A review's `verdict` is `{"blockers", "majors", "minors"}`; a vote has `vote`
  (`approve` or `deny`) and `stakes` (`routine`, `consequential`, `critical`). `error`: a plain
  sentence.
* `routedTo` (Route): the seat that answered. `sideBySide`: seats ran at the same time.
* `tri` (Triumvirate): `{"tier": 0-2, "fixRounds", "deltaRounds", "optimized", "setAside",
  "open": [], "questions": [], "state"}`; `tier` is how hard acting on the answer is to undo,
  `open` the issues still open after the last fix round, `questions` those for the person, `state`
  `working`, `done`, `no-answer`, `unseated` or `stopped`. `sameModel`: the roles that shared a
  model with another.
* `magi`: the latest count, and every round's. `result`: `pending`, `approved`, `denied` or
  `none` (no judge cast a vote Oracle could read).

The council's work is also in the reply's `steps`, one step per turn with `kind: "council"`, the
turn's `id`, `stage` (the turn's kind) and `seat`, plus steps that sum it up: `stage` `summary`
(Triumvirate), `tally` (Magi, one per count) and `route`. `stepsSummary` starts with the
council's part: `Council of 3`, `Chose Skeptic`, `Triumvirate: approved after 1 fix round,
optimized`, `Magi: denied on the amended reply, 1 of 3 (critical: all must approve)`. An app that
shows the council in a row of its own leaves those steps, and that part of the summary, out of
the work row.

Two stream events, sent while the seats work:

```json
{"type": "council", "messageId": "m3a...", "council": { ...the whole record... }}
{"type": "councilText", "messageId": "m3a...", "turnId": "c2", "at": 14, "add": " the originals"}
```

`council` comes when a turn starts or ends and when votes are counted: replace the reply's record.
`councilText` comes at most every 0.25 s while a seat writes: `add` follows the first `at`
characters of that turn's text, counted in Unicode code points (an emoji is one; in JavaScript
use `Array.from(text)`, in Swift `unicodeScalars`). Text the reader has already (a `council`
event came in between) is not added twice; a reader whose text is shorter than `at` missed an
event and waits for the next `council`. `snapshot`, `done` and `error` carry the whole record.
The PC checks the links of a finished reply, never what a seat wrote, so a seat's text follows the
live link rule of a reply being written (see [Tools in a chat](#tools-in-a-chat)): a link to an
address the chat doesn't hold is shown as `label (address)`.

An older app (no `"council"` in what it knows) shows the final answer as any reply, and the
council's steps as generic steps of its work row.

## Screen control and the test report

Listed in `Status.features` as `"screen"`. On a PC where its checks have not passed it simply
stays unavailable (`Status.screen.available` and the 409 sentences say why).

| Method | Path | Notes |
|---|---|---|
| POST | `/api/screen/stop` | `{}` → `{"ok":true}`, also when nothing runs. Any paired device may stop a run. Never answered 423. |
| GET | `/api/screen/search-state` | PC only. Returns `{"web":bool,"enabled":bool,"active":bool}` for the web search switch, screen control switch and active screen session on this PC. Available during a run. This read sends no search, changes no settings and returns no chat, window or action details. |
| POST | `/api/screen/check` | PC only. `{}` → `{"ok":bool,"problems":["..."],"message":"...","scaling":125,"at":"..."}` ("Check this PC"). 409 while a run is active. |
| POST | `/api/screen/test` | PC only. `{}` → `{"hits":8,"total":9,"coords":"grid","habit":"","secondsPerAnswer":14.2,"tokensPerScreenshot":920,"verdict":"pass","message":"..."}` ("Test this model": `coords` `grid` or `pixels`; `habit` `""`, `pixels` or `swapped`; `verdict` `pass` or `fail`). 409 when no model is loaded, or it can't see pictures or use tools. |
| GET | `/api/chats/{id}/shots/{run}/{n}.jpg` | PC only, **and** only with the request header `Sec-Fetch-Site: same-origin`, which a page of Oracle sends and a program that is merely handed the address (llama-server fetching a picture) does not. The screenshot the model saw after step `n` (`run`: 12 hex characters; `n`: 1 to 3 digits; `Step.shot` is `"<run>/<n>"`). 403, 404. |
| DELETE | `/api/screen/shots` | PC only. → `{"ok":true}`: deletes every stored screenshot now. |
| POST | `/api/diagnose` | PC only. `{}` → `{"path":"...","message":"Saved to your Desktop: Oracle test report 2026-12-05.txt"}`. The request stays open while the checks run (minutes). 409 while a reply is being written, a run is active or a report is already being made. |

**Who approves an action.** At the PC itself: only its own bar (a key or a click there); no web page or
program on the PC can approve anything, since that could be the model's own click. When the person wrote
from another device (Oracle 3.12) or the reply runs on another machine (3.3), the waiting step also has `askId`
and `askKind` (`"screen"`: Allow / Skip, `"pause"`: Continue / Stop) and
`POST /api/chats/{id}/steps/{step}/answer {"answer": "allow" | "deny", "askId"}` from a paired device answers it.
In the mode Ask, a reply asks once for each program in a chat (until screen control is switched off or
Oracle restarts); deleting, sending with Ctrl+Enter and typing commands are asked about each time. Trading,
money, what can't be seen into and the person's own list are asked about every time in every mode.

### 423 Locked

While a screen run is active, these are answered `423` for every caller, the PC included:

* every `POST`, `PUT`, `PATCH` and `DELETE` to `/api/*`, except `POST /api/chats/{id}/stop`,
  `POST /api/screen/stop`, `POST /api/logout` and `POST /api/pair`; and `POST …/steps/{step}/answer`, which
  is locked only for the PC itself while a step is being carried out on its screen (3.12);
* every `POST`, `PUT`, `PATCH` and `DELETE` to `/v1/*`;
* every request, reads included, to the classic llama.cpp page on port 8485 (it talks to
  llama-server with Oracle's own key).

`GET` requests on port 8484 and the event streams go on. The sentence is, on the PC: `Oracle is
controlling the screen right now. Stop it first (press Esc), then try again.` and for another
device: `Oracle is controlling the PC right now. Stop it (here, or with Esc on the PC), then try
again.` Older apps show it as an ordinary error. (A request without valid sign-in still gets 401.)

### Confirmed on the PC

While the setting `screenControl` is on (whether or not a run is active), these wait for a Yes to a
question that Windows shows on the PC itself, and get `403 Not confirmed on the PC.` after a No, no
answer within 60 seconds, or while another such question is open:

* `POST /api/devices/pair-code` (pairing codes and API keys);
* `POST /api/remote` when it changes the mode, and always with `resolve`;
* `PUT /api/settings` when it changes `remoteMode`, `requireLoginOnPC` or `searxngUrl`.

The caller's right and the request itself are checked first: a paired device (403), a wrong value
(400) and a value sent back unchanged never cause a question. While `screenControl` is off nothing
is asked.

## OpenAI-compatible passthrough

`/v1/*` (e.g. `POST /v1/chat/completions`, `GET /v1/models`) is forwarded to llama-server with
streaming intact. The `"model"` field may be omitted or set to anything: unknown names are
replaced by the current model, so apps that speak the OpenAI API work with
`Base URL = <server>/v1` and an API key (below). A name that is the exact id of an installed
model (as listed by `GET /v1/models`) is passed on unchanged: the router loads that model and,
because only one model is loaded at a time, unloads the current one. The model selected in
Oracle stays selected and is loaded again by the next chat message. The client's own `Authorization` and cookies are
never passed on to llama-server.

**Media addresses.** llama-server downloads picture, audio and video addresses in a request by
itself, as a program on the PC. So an address in a `…_url` field (`image_url`, `audio_url`,
`video_url`, as a string or as `{"url": "..."}`) or in the `url` of a media part must be a `data:`
address or a public `http(s)` address on port 80 or 443. Anything on this PC, the home network or
Tailscale, a host name without a dot, another port or scheme, or an address with a user name gets
`400 Oracle doesn't fetch media from this PC or your home network. Send the file itself (a data:
address).` That holds for programs on this PC, where public picture addresses keep working. From
another device or with an API key only `data:` addresses are taken (`400 From other devices Oracle
takes pictures and other media only as the file itself (a data: address), not as a link.`):
llama-server looks a name up again by itself and follows redirects, so a public-looking address
could still lead it into the home network. A body that starts like JSON is checked whatever its
`Content-Type` says, and refused (400) when it can't be read; anything else (a sound file) is
passed on as it is.

## API keys

An API key lets another app (an editor, a script, an OpenAI-compatible chat app) use Oracle
without giving it a device's sign-in. It is a paired device of kind `"api"`.

* **Create** (on the PC only; the web app's Settings → Connect iPhone → **Create an API key**
  does this): `POST /api/devices/pair-code` with `{"kind":"api"}`, then `POST /api/pair` with
  `{"code":"<that code>","name":"My editor","kind":"api"}` → `{"token":"<the key>","device":Device}`.
  No cookie is set, so the browser stays signed in as itself.
* **Shown once.** Only a SHA-256 hash of the key is stored, so it can't be shown again. If a key
  is lost, remove it and create a new one.
* **Use:** `Authorization: Bearer <key>` with base URL `http://127.0.0.1:8484/v1` on the PC, or
  `https://<pc-name>.<tailnet>.ts.net/v1` from other devices (`http://<PC's address>:8484/v1` in
  "Home Wi-Fi only" mode).
* **Limited:** an API key may use `/v1/*`, `GET /api/models` and `POST /api/logout` (which
  deletes the key), plus the public routes. Everything else gets `403` ("This key only works with
  the OpenAI-compatible API (/v1). …").
* **Remove:** Settings → Connect iPhone → Paired devices on the PC (`DELETE /api/devices?id=...`).
  Requests it has in progress stop.
