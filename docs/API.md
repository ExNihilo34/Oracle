# Oracle HTTP API (v1)

Base URL: `http://127.0.0.1:8484` on the PC, or the Tailscale HTTPS URL
(`https://<pc-name>.<tailnet>.ts.net`) from other devices. Types are defined in
`oracle/schema.py`; JSON keys below match the TypedDicts there exactly.

Errors: non-2xx with body `{"error": "plain English message"}`.

## Authentication

* PC browser: trusted automatically (see ARCHITECTURE.md "Local trust") unless
  Settings → "Require login on this PC" is on.
* Other devices: pair once, then send the cookie `oracle_token` (web) or the header
  `Authorization: Bearer <token>` (native app, third-party OpenAI apps).
* Unauthenticated requests to protected routes get `401 {"error":"pairing required"}`.

### Public routes (no auth)

| Method | Path | Notes |
|---|---|---|
| GET | `/`, `/index.html`, `/assets/*`, `/manifest.webmanifest`, `/icons/*`, `/sw.js` | the web app |
| GET | `/api/ping` | `{"app":"oracle","version":"1.0.0"}` |
| GET | `/api/auth` | `{"authenticated":bool,"local":bool,"device":Device?,"pairingRequired":bool}` |
| POST | `/api/pair` | body `{"code":"ABCD-EFGH","name":"Jake's iPhone","kind":"browser"\|"app"}` → `{"token":"...","device":Device}` and sets cookie. Codes are case-insensitive; dash and spaces optional. 400 bad code, 429 rate-limited. |

### Session

| Method | Path | Notes |
|---|---|---|
| POST | `/api/logout` | forgets this device (revokes its token) and clears the cookie |
| GET | `/api/devices` | `[]Device` |
| PATCH | `/api/devices?id=...` | `{"name":"..."}` |
| DELETE | `/api/devices?id=...` | revoke |
| POST | `/api/devices/pair-code` | → `PairCode` (new code; QR encodes `URL`, which is `<best remote URL>/#pair=ABCD-EFGH`) |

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
| GET | `/api/catalog` | `[]CatalogEntry` |
| POST | `/api/models/download` | `{"id":"user/repo:QUANT"}` → 202. Progress appears in `Status.downloads`. |
| POST | `/api/models/download/cancel` | `{"id":"..."}` |
| DELETE | `/api/models?id=...` | deletes a downloaded (cache) model; never touches your own folders |

## Chats (stored on the PC; every device sees the same history)

| Method | Path | Notes |
|---|---|---|
| GET | `/api/chats` | `[]ChatSummary`, newest first |
| POST | `/api/chats` | `{"title":"","systemPrompt":""}` → `Chat` |
| GET | `/api/chats/{id}` | `Chat` (an in-progress reply is included with `pending:true`) |
| PATCH | `/api/chats/{id}` | any of `{"title":"...","systemPrompt":"...","starred":true}` → `Chat` |
| DELETE | `/api/chats/{id}` | |
| POST | `/api/chats/{id}/send` | `{"content":"...","images":["data:image/jpeg;base64,..."]}` → `{"message":Message,"assistantId":"..."}`; 409 if already generating. The reply is generated on the PC even if the phone disconnects. |
| POST | `/api/chats/{id}/regenerate` | → `{"assistantId":"..."}` replaces the last reply |
| POST | `/api/chats/{id}/stop` | stops the reply in progress (keeps what was written) |
| GET | `/api/chats/{id}/stream` | SSE, each `data:` is a `StreamEvent`: first `snapshot` (or `idle`), then `delta`s, then `done` or `error`. Reconnect at any time to resume. |

## Settings, engine, remote

| Method | Path | Notes |
|---|---|---|
| GET | `/api/settings` | `Settings` |
| PUT | `/api/settings` | `Settings` → `Settings` (applies start-at-login, remote mode, folders, etc.) |
| GET | `/api/engine` | `EngineInfo` |
| POST | `/api/engine/install` | `{"backend":"auto"}` → 202 (also used to update) |
| POST | `/api/server/restart` | → 202 |
| GET | `/api/remote` | `RemoteStatus` |
| POST | `/api/remote` | `{"mode":"off"\|"tailscale"\|"lan"}` → `RemoteStatus` |

## OpenAI-compatible passthrough

`/v1/*` (e.g. `POST /v1/chat/completions`, `GET /v1/models`) is forwarded to llama-server with
streaming intact. The `"model"` field may be omitted or set to anything: unknown names are
replaced by the current model, so third-party iPhone apps that speak the OpenAI API work with
`Base URL = <server>/v1` and `API key = <device token>`.
