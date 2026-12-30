# Your machines as a team (Oracle 3.5)

Two things on top of the Machines pairing (2.9, [MACHINES.md](MACHINES.md)) and one set of chats
on every machine (3.0, [SYNC.md](SYNC.md)): a reply goes to a free machine when the chat's
machine is busy, and one shared folder is kept in step on every machine. The user guide is the
"team" section of [docs/MACHINES.md](../MACHINES.md).

Code: `oracle/dispatch.py` (the choice), `oracle/sharedfolder.py` (the folder and the mirror), the
wiring in `oracle/app.py` (`_route_reply`, `_work_machines`, `jobs_view`, `shared_*`), the hook
in `oracle/chats.py` (`route`, `ChatManager.jobs`), the routes in `oracle/gateway/server.py`. Web:
`ui/cluster.js` (Settings → Machines → Share the work), `ui/clusterstate.js` and `ui/monitor.js`
(the Monitor's Jobs and Shared folder parts). Tests: `tests/test_dispatch.py`,
`tests/test_shared_app.py`, `tests/web/cluster.test.mjs`.

## Sharing the work (`shareWork`: "off" | "same" | "any", default "same")

`ChatManager._run`, for an ordinary reply (no council, no screen run), after `_ensure_loaded()`
and before the tools are planned, awaits `route(model_id, pictures)`. `App._route_reply`:

1. Mode "off", or no paired machine whose models can be used (`_remotes`): keep the model.
2. The chat's model is this machine's and this machine is free (`_own_busy() == 0`): keep it
   (nothing is asked of the network in the usual case).
3. Otherwise `_work_machines()` builds an `oracle.dispatch.Machine` per machine:
   * this one: `busy` = replies writing with a local model + the router gate's `in_flight`
     (other machines using this one) + `/v1` requests + 1 while screen control runs; `loaded`
     = this machine's models llama.cpp reports as "loaded".
   * each other one: its live reading (`HelperLink.live()`, the Monitor's `/cluster/live`, cached
     `LIVE_CACHE`, `LIVE_TIMEOUT`): `busy` = this machine's replies on it + its `forOthers` less
     those + its own replies with its own models; `loaded` = its "loaded" models, under this
     machine's ids for them (`<id>@<key>`). No reading: `known=False`, never picked.
4. `dispatch.pick` chooses: only when the chat's machine is known and busy; only free machines
   (`busy == 0`); only loaded models; "same" = the same id on its own machine (case ignored,
   quantization not); "any" = the same first, then the biggest (size known for this machine's
   own files only), then by name. A reply whose newest message has pictures only gets a model
   that reads pictures (`_model_vision`).

The reply then runs with that model id: `msg.modelId`/`modelName` are the model that wrote it,
the notice (`dispatch.notice`) is added to the message, and `gen.routed_from` keeps the chat's
own model for the Jobs list. Nothing is loaded and nothing waits: a free machine with nothing
loaded is not used. A failing `route` never fails a reply (the chat's model is used).

`GET /api/jobs` (`App.jobs_view`, from `ChatManager.jobs()`) is in `linked._SHARED_PREFIXES`, so a
machine that shows the home's chats shows the home's jobs (where the replies are written).

## Agents: the `/v1` API (Oracle 3.13; `agentShare`, `agentFailover`, `agentModes`)

`gateway/proxy.forward` asks `App.route_agent(agent, body, failed=...)` for `POST /v1/chat/completions` only (the one
answer `routergate.ALLOWED` lets another machine give): before it sends the request to llama-server here
(`failed=False`), and again when llama-server isn't there, can't be reached or answers 502/503 (`failed=True`).

* `agent` is the device id of the API key, or "pc" (local trust, no key). `agentModes` keeps "any" and "off" per agent;
  "same" is the default and isn't stored.
* Not failed: nothing is asked of the network while this machine is free. Busy: `dispatch.pick_for_agent` takes a free
  machine. Failed: a busy one will do, the least busy first. Only loaded models; with `need` (`request_needs`, a guess
  on the high side) at most the model's `context` in the live reading (unknown, as from an older Oracle: allowed).
* `_agent_out` counts what each machine answers for this one's agents, `_agent_lock` lets one request choose at a time.
* If the other machine doesn't answer or answers 4xx/5xx, llama-server here gets the request. Nothing is tried again
  after the first byte. An answer from another machine has the header `X-Oracle-Machine` (its name, percent-encoded).
* `GET /api/agents` (any paired device, never an API key): the page's data. `recent` is kept in memory only and holds no
  text of a request. Web: `ui/agents.js`, `ui/agentstate.js`. Tests: `tests/test_agents.py`, `tests/web/agents.test.mjs`.

## The shared folder (`sharedFolder`, `sharedFolderPath`)

* **Where.** `sharedFolderPath` or `~/Oracle Shared` (`sharedfolder.default_path`). A path set by
  hand must pass `workfolders.folder_problem` (not a system folder, not Oracle's own). PC-only
  settings.
* **Roles** (`GET /api/shared` `role`): `home` on a machine that shows its own chats
  (`chatsHome == ""`): it holds the main copy and answers the routes below. There
  `App._shared_setup` adds the folder to the work folders as "Shared" with "edit" (once; the
  person can change or remove it like any other). `copy` on a machine that shows another one's
  chats: `sharedfolder.Mirror` keeps its copy in step with the home's.
* **Routes on the home** (any paired device; the mirror is the paired device the home made for
  that machine, through the home gate): `GET /api/shared/index` (every file with SHA-256; hashes
  cached by size and mtime), `GET /api/shared/file?path=`, `POST /api/shared/upload` → pieces →
  `/done`, `POST /api/shared/delete`. Every change names its `base` (the version it replaces):
  409 `changed` when the file isn't that version any more. A finished upload is checked (size
  and SHA-256, else 422 `broken`) and moved into place from `.oracle-uploads/` inside the folder
  (same disk). A replaced or deleted file is moved to `<data>/shared/trash/<time>/…` first,
  emptied after `TRASH_DAYS`.
* **Paths** (`clean_rel`): "/" between parts; every part must be a name Windows and macOS both
  allow (no `<>:"|?*\`, no control characters, no trailing dot or space, no CON/NUL/…), no `.`/`..`;
  hidden and temporary names (`skipped`) are never shared; `path_of` also checks the real path
  stays inside the folder (a link out is refused).

### The mirror (every `SYNC_SECONDS`, or `poke()`)

`state.json` (`<data>/shared/`) keeps `base`: per file, the SHA-256 both sides had when they last
agreed, for one home (another home starts afresh) and for one folder on each side (`here`, `there`:
`Folder.identify`, an id in `.oracle-folder.json` inside the folder, with the folder's place; a folder
in another place, one that was made again or an empty mount point gets a new one; then both sides are compared afresh, so an empty new folder is
filled instead of emptying the other side; since 3.12). Each round: this side's index (L), the home's
(R), and for every path:

| L vs base | R vs base | What happens |
|---|---|---|
| L == R | | nothing (base = L) |
| changed | same | upload L with base R (or delete there with base R when L is gone) |
| same | changed | download R and put it in place if the file here is still L (or trash it here when R is gone) |
| changed | changed | L gone: the home's comes back. R gone: this one goes back. Both there: this side's file is renamed `conflict_name(...)`, the home's is downloaded under the name; the conflict copy goes to the home in the next round as a new file. |

A missing file counts as deleted only when it is known to be gone (3.12). `Folder.scan` also says
what it could not read (`unread`: a file open in another program, a folder that can't be listed),
what became a link, what is over `MAX_FILE_BYTES` (`tooBig`) and whether there are more than `MAX_FILES` (`tooMany`);
`Listing.unsure` leaves those paths alone on both sides. The home sends the same with its index; one
before 3.12 doesn't, and is then believed as before. When the folder's id isn't the same any more at the end of
the scan (a drive that was pulled out), there is no listing at all. A `state.json` without the ids (from before
3.12) counts for nothing: once after the update both sides are compared afresh.

A file that can't be replaced here (Windows: it is open) is tried again after `HELD_SECONDS`, and
leaves nothing in the trash. A 409/422/404 for one file is left for the next round; a home that can't be reached ends the
round. At most `ROUND_BYTES` are copied per round (then the next round starts at once). States:
`off`, `alone` (this machine shows its own chats), `syncing`, `ok`, `offline`, `homeoff` (404
`off` from the home), `old` (the home has no such route), `problem`.

## Limits

* Whole files are copied; there is no watching of the disk (a 10-second compare instead).
* Two mirrors may race on the same file: the home's `base` check makes the second one's change
  a 409, and its next round sees a both-changed file and keeps both versions.
* Native iPhone and Android apps have neither the Monitor parts nor the settings.
* Copying chats was not tried on real machines: the tests run two Oracles with their gateways and
  the home gate on one computer. Sending a reply to another machine was, with 3.8.0 (December 2026):
  while a Mac mini wrote for a chat on a Windows PC, the PC's next reply was written by a MacBook's
  copy of the same model.
