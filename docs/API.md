# Oracle HTTP API (v1)

Base URL: `http://127.0.0.1:8484` on the PC, or the Tailscale HTTPS URL
(`https://<pc-name>.<tailnet>.ts.net`) from other devices. Types are defined in
`oracle/schema.py`; JSON keys below match the TypedDicts there exactly.

Errors: non-2xx with body `{"error": "plain English message"}`.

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

### PC-only actions

Paired devices (browsers, the native app) get `403` with a plain-English reason for:

| Action | Notes |
|---|---|
| `POST /api/devices/pair-code` | pairing codes and API keys are made on the PC only |
| `PATCH` / `DELETE /api/devices?id=...` for another device | a device may rename or remove itself |
| `POST /api/engine/install` | installing or updating llama.cpp |
| `POST /api/remote` with a different mode | sending the current mode again is fine |
| `POST /api/remote` with `resolve` or `target` | always, also when the mode stays the same: it changes what Tailscale shares |
| `PUT /api/settings` changing `enginePath`, `engineBackend`, `remoteMode`, `requireLoginOnPC` or `startAtLogin` | values sent back unchanged are fine |
| `PUT /api/settings` adding to `modelFolders` | removing folders is fine |
| `POST /api/models/find`, `POST /api/models/find/cancel` | looking for models on the PC's disks |
| `POST /api/folders/list` | the names of the PC's folders are shown on the PC only |

API keys get `403` on every route they may not use (see [API keys](#api-keys)).

### Public routes (no auth)

| Method | Path | Notes |
|---|---|---|
| GET | `/`, `/index.html`, `/assets/*`, `/manifest.webmanifest`, `/icons/*`, `/sw.js` | the web app |
| GET | `/api/ping` | `{"app":"oracle","version":"1.0.1"}` |
| GET | `/api/auth` | `{"authenticated":bool,"local":bool,"device":Device?,"pairingRequired":bool}` |
| POST | `/api/pair` | body `{"code":"ABCD-EFGH","name":"Alex's iPhone","kind":"browser"\|"app"\|"api"}` → `{"token":"...","device":Device}` and, for a `browser`, sets the cookie (the native app and API keys send the token themselves and get no cookie). A `browser` device paired from the PC itself (also the default when `kind` is left out) gets a token that only works from this PC; from anywhere else it gets 401. Programs that need a token for use elsewhere pair as `app` or use an API key. Codes are case-insensitive; dash and spaces optional. A code made for API keys always makes an API key. 400 bad code, 409 too many devices (100), 429 rate-limited, 503 while the device list can't be read. |

### Session

| Method | Path | Notes |
|---|---|---|
| POST | `/api/logout` | forgets this device (revokes its token) and clears the cookie |
| GET | `/api/devices` | `[]Device` (API keys are listed with `kind:"api"`; 503 while the device list can't be read) |
| PATCH | `/api/devices?id=...` | `{"name":"..."}` (503 while the device list can't be read) |
| DELETE | `/api/devices?id=...` | revoke (503 while the device list can't be read) |
| POST | `/api/devices/pair-code` | PC only. Body `{}` or `{"kind":"browser"\|"app"\|"api"}` → `PairCode` (new code; QR encodes `URL`, which is `<best remote URL>/#pair=ABCD-EFGH`). `"api"` makes a code that pairs an API key; it works once. 503 while the device list can't be read (restart Oracle). |

## Status and events

| Method | Path | Notes |
|---|---|---|
| GET | `/api/status` | `Status` |
| GET | `/api/events` | Server-Sent Events. `event: status` with `data: <Status JSON>` immediately, then on every change; `: ping` comment every 20 s. |
| GET | `/api/hardware` | `Hardware` |
| GET | `/api/logs?source=server\|app&tail=500` | `text/plain` |

## Models

| Method | Path | Notes |
|---|---|---|
| GET | `/api/models` | `{"current":"<id>","models":[]Model}` sorted: current first, then by name |
| POST | `/api/models/select` | `{"id":"..."}` → 202. Unloads the old model, loads this one, remembers it. |
| POST | `/api/models/unload` | → 202. Frees GPU memory (e.g. before gaming). |
| POST | `/api/models/settings` | `{"id":"...","settings":ModelSettings}` → `Model`. Reloads the model if it is loaded. |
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
| GET | `/api/chats` | `[]ChatSummary`, newest first |
| POST | `/api/chats` | `{"title":"","systemPrompt":""}` → `Chat` |
| GET | `/api/chats/{id}` | `Chat` (an in-progress reply is included with `pending:true`; a reply that was cut off because the model's context filled up while it was written has `truncated:true` and no `error`: its text is a normal reply, and clients show a note under it) |
| PATCH | `/api/chats/{id}` | any of `{"title":"...","systemPrompt":"...","starred":true}` → `Chat` |
| DELETE | `/api/chats/{id}` | |
| POST | `/api/chats/{id}/send` | `{"content":"...","images":["data:image/jpeg;base64,..."]}` → `{"message":Message,"assistantId":"..."}`; 409 if already generating. Pictures are PNG, JPEG or GIF data URLs; anything else, WebP included, gets 400 with a message that names the picture (the web app converts WebP to PNG before sending). The reply is generated on the PC even if the phone disconnects. |
| POST | `/api/chats/{id}/regenerate` | → `{"assistantId":"..."}` replaces the last reply |
| POST | `/api/chats/{id}/stop` | stops the reply in progress (keeps what was written). A stop that arrives while a send or regenerate is still being saved waits for it and stops that reply. |
| GET | `/api/chats/{id}/stream` | SSE, each `data:` is a `StreamEvent`: first `snapshot` (or `idle` when no reply is being written; it carries the chat's last reply as `message`, if there is one), then `delta`s, then `done` or `error`. `done` and `error` carry the finished `message` (with `truncated:true` when the reply was cut off by a full context). Each event is one line: line-break characters inside the JSON (U+0085, U+2028, U+2029) are sent as `\u` escapes. Reconnect at any time to resume. |

## Settings, engine, remote

| Method | Path | Notes |
|---|---|---|
| GET | `/api/settings` | `Settings`, including `revision` (a number that changes whenever the settings change, on any device, the tray icon or Oracle itself) |
| PUT | `/api/settings` | `Settings` → `Settings` (applies start-at-login, remote mode, folders, etc.). See below. 503 while Oracle can't read its settings file (another program has it open): it runs on default settings until it can, and saves nothing over the file. |
| GET | `/api/engine` | `EngineInfo`. `classicUrl` is the address of llama.cpp's own chat page on the PC (`http://127.0.0.1:8485/`), or `""` when Oracle isn't serving it (its port is taken by another program). |
| POST | `/api/engine/install` | `{"backend":"auto"}` → 202 (also used to update) |
| POST | `/api/server/restart` | → 202 |
| GET | `/api/remote` | `RemoteStatus` |
| POST | `/api/remote` | `{"mode":"off"\|"tailscale"\|"lan"}` → `RemoteStatus` |
| POST | `/api/remote` | PC only. `{"mode":"tailscale","resolve":"replace","target":"<conflict.target>"}` or `{"mode":"tailscale","resolve":"keep-both"}` → `RemoteStatus`. Settles a Tailscale conflict, see below. Can take up to 25 seconds. |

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

`keepAwake` (on by default; any device may change it): while remote access is on and the PC runs
on mains power, Oracle keeps Windows from putting the PC to sleep by itself. While a reply is
being written it does so whatever the setting says.

## OpenAI-compatible passthrough

`/v1/*` (e.g. `POST /v1/chat/completions`, `GET /v1/models`) is forwarded to llama-server with
streaming intact. The `"model"` field may be omitted or set to anything: unknown names are
replaced by the current model, so apps that speak the OpenAI API work with
`Base URL = <server>/v1` and an API key (below). A name that is the exact id of an installed
model (as listed by `GET /v1/models`) is passed on unchanged: the router loads that model and,
because only one model is loaded at a time, unloads the current one. The model selected in
Oracle stays selected and is loaded again by the next chat message. The client's own `Authorization` and cookies are
never passed on to llama-server.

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
