# Machines: how Oracle joins computers (oracle/cluster.py)

The user guide is [docs/MACHINES.md](../MACHINES.md). This page is for people changing the code.

## Roles

* The **user** is the machine you chat on. It runs llama-server as always; a model that runs
  across machines gets `rpc = 127.0.0.1:<port>,...` in its section of `presets.ini`, one
  address per ready machine (`Cluster.endpoints()`).
* A **helper** (lending machine) answers on the network, and runs llama.cpp's `rpc-server` on
  127.0.0.1 when a user needs it. `rpc-server` has no password of its own, so it never listens
  on the network: Oracle's tunnel stands in front of it.

Any machine can be both. Nothing assumes a number of machines: `Store.helpers` and
`Store.users` are maps, and every view is built from them.

A paired user can use a helper in two ways (the tunnel's `service`):

* **rpc**: the helper's memory, for a model that runs on the user (above).
* **router** (2.9): the helper's own llama-server and its models. The user lists them as
  `<model id>@<12 hex of the helper's id>` (`oracle.engines`), and each chat with such a model
  runs there. See "Models on another machine" below.

## Ports

| Port | What |
|---|---|
| UDP 8486 (`CLUSTER_PORT`) | Discovery: a broadcast `{"oracle": 1, "ask": true}` gets `{oracle, id, name, os, version, port, pairing}` back (`_answer`). Only answered while lending. |
| TCP 8486 | The machines API, `/cluster/...` (JSON, aiohttp). |
| TCP 8487 (`CLUSTER_PORT + 1`) | The tunnel (both services). |
| 127.0.0.1:<free port> | On the helper: `rpc-server -H 127.0.0.1 -p <port>`, and the router gate in front of llama-server. On the user: per helper, one relay that llama-server's `--rpc` connects to and one that `engines.MultiClient` sends that helper's model requests to. |

## Pairing (SPAKE2 with a six-digit code)

1. The helper opens a `PairingWindow`: a random code for `PAIR_SECONDS` (600), and its SPAKE2
   half `B = g^y · N^w` (w = the code as a number, `code_scalar`), offered in `GET /cluster/hello`.
2. The user, with the code typed by the person, computes `A = g^x · M^w`, the shared value,
   and `pair_keys(shared, w, transcript)` → (confirmation key, long-term secret). It posts
   `POST /cluster/pair {protocol, id, name, os, session, A, proof}`; `proof` shows it knows the
   code (HMAC over the transcript, label "user").
3. The helper checks the proof, keeps the user (`User`: id, name, os, secret) in
   `machines.json`, and answers with its own proof (label "helper"), which the user checks
   before keeping the helper (`Helper`: id, name, address, port, secret).

The group is RFC 3526 group 14 (2048-bit MODP); M and N are hashed into the group
(`_hash_to_group`), so nobody knows their logarithms. A listener learns nothing; a machine in
the middle can test one guess of the code per attempt. Attempts are spaced by at least a
second, and `PAIR_FAILURES` (5) wrong codes close the window. The code works once.

## Signed requests

Every request after pairing (`/cluster/status`, `/cluster/forget`) carries:

* `X-Oracle-Id`: the user's id; `X-Oracle-Time`: Unix seconds (`SIGN_WINDOW`: ±300 s);
* `X-Oracle-Nonce`: random hex, remembered (`NonceCache`) so a request can't be replayed;
* `X-Oracle-Proof`: `HMAC(secret, "request" | METHOD | path | time | nonce | sha256(body))`.

The answer is signed too (`X-Oracle-Proof` = `HMAC(secret, "reply" | nonce | sha256(body))`).

`NonceCache` never forgets a nonce before its time is up: when it is full of unexpired ones it
refuses new requests instead (a flood can't make room for a replay).

A search answer can't move a paired machine by itself: discovery is not signed. `search()` and
`find_again()` call `_move_if_proven`, which tries the answer's `candidates` (up to 8 addresses
a machine answered from, `_Collector.seen`) and keeps one only where a signed
`/cluster/status` comes back with that machine's signature (`_proven_at`, 3 s).

## The tunnel

The user's relay connects to the helper's port 8487 and sends `TUNNEL_MAGIC`, then a framed
JSON hello `{id, nonce, tag}` plus `service: "router"` for the router (`tag`: the llama.cpp
build it runs; the RPC protocol changes between builds). Both sides add `|tag` (rpc) or
`|router` to the data the proofs cover, so nobody on the way can swap the build or the
service. The helper answers with its nonce; the user proves it holds the secret
(label "tunnel-user" over both nonces and ids); the helper starts `rpc-server` of that build
and proves itself ("tunnel-helper"). (The helper gets that build by itself as soon as a
user's signed `/cluster/status` names it: `EngineHooks.want_build`; until then the user shows
"Getting llama.cpp … to match this machine".) From then on, every chunk in each direction is sealed (`Sealer`): XOR with a
SHAKE-256 key stream, HMAC-SHA256 over the sequence number, length and ciphertext. Keys come
from HKDF over the secret and both nonces, so each tunnel has its own. Only hashlib and hmac
are used: no extra library. Each direction ends with `Sealer.end()`, a signed empty chunk;
`Sealer.read` raises if a stream stops without it, so a connection cut on the way can't pass
for a finished answer.

**The quick seal (3.9, `oracle/seal.py`).** One core seals about 180 MB/s that way, which was
the limit of a loan over Thunderbolt or 10-gigabit Ethernet (a real one, December 2026: 178 MB/s).
`QuickSealer` is AES-256-GCM from the `cryptography` package: 4 bytes length (signed too), the
encrypted text, 16 bytes tag; the nonce is the chunk's number, and each direction of each tunnel
has a key of its own from HKDF under a label only this seal uses, so no nonce meets a key twice.
How two machines agree on it:

* The helper names it in its signed status (`"seals": ["aes256gcm"]`), so nobody on the way can
  hide it. The user's `HelperLink._quick()` is true when it is there and this machine has it as well.
* The user's hello then says `"seal": "aes256gcm"`, and both put `aes256gcm|` in front of the data
  the proofs cover. Taken out, put in or changed on the way, the proofs don't match and the tunnel
  doesn't open. (Nonces are hex, so the older data can't begin like that.)
* A machine before 3.9, or one where `seal.available()` finds that the library is missing or gives
  wrong results, is used with `Sealer` as before. `quickSeal` in `/api/machines` says which it is.
* A machine put back to an older Oracle ignores the new word in the hello, so its proof check fails.
  `HelperLink._open` then asks for its status again and goes by what that says. The refusal alone
  never leads to the older seal: anyone on the way could send one.

`Sealer` stays: the two seals are the same to `relay()`. `tools/seal_speed.py` measures both between two
machines, with made-up data, and says whether every byte arrived as it was sent.

For rpc, a helper serves one user at a time (`_tunnel_refusal` → "busy", also while its cache
is being emptied). `rpc-server` is stopped after `RPC_IDLE_SECONDS` (600) without a tunnel,
and only if it is still idle when the timer fires (`RpcServer.stop_if`). Router tunnels have
no such limit: any number, from any number of machines, next to one rpc user.

## rpc-server

`RpcServer.ensure(program, devices)` starts it with, in order, the first command line that
works: `--device CPU,CUDA0 -c` (Settings.lendMemory on a PC with an NVIDIA card: lend the RAM
too), `-c` (keep received model parts in `LLAMA_CACHE`, `<data>/rpc-cache`), then no options
(older builds). The cache can be emptied from Settings → Machines.

3.1: such a PC runs a second rpc-server when asked (`Cluster.rpc_gpu`, `--device CUDA0`, same
cache): the cards alone. The user asks for it with `"only": "gpu"` in the tunnel's hello,
which both sides sign (`…|<tag>|gpu`), and only when the status says the helper has the
choice (`memory.gpuOnly`). `CPU` comes first in the list of both on purpose, see below.

## Smart split (3.1, `oracle/split.py`)

What llama.cpp does by itself (read in its source, `src/llama.cpp`, `src/llama-model.cpp`,
`common/fit.cpp`, December 2026; none of it measured on real machines here):

* Devices are listed RPC servers first (in `--rpc` order, each server's devices in its
  `--device` order), then this machine's own.
* If the model fits when spread **in proportion to each device's free memory**, that is the
  split (`--fit` returns "no changes needed"). With the context on Auto, `--fit` first grows
  the context until everything offered is used.
* Otherwise `--fit` fills the list **from the back**: this machine, then the last RPC device,
  and so on, each up to its free memory less `--fit-target` (1024 MiB by default, one value
  per device in list order).

So a model that needed 6 GB more than the Mac mini had put about a quarter of itself in the
PC's RAM just because it was offered. `split.plan(need, own, lenders)` offers only what the
model needs (`models.needed_bytes` less `models.own_bytes`):

1. graphics memory: one machine if its `usable()` share (90% less 1 GiB) is enough, machines
   on a quick link before slow ones, bigger before smaller;
2. ordinary memory for what is left, with `fit-target = "<MiB>,1024"`: the first device (the
   PC's `CPU`, hence its place in `--device`) keeps free all but 1.5 × what the plan needs
   there + 3 GiB. Only with exactly one machine's RAM, and only when its status says
   `memory.ramFirst`;
3. everything, when even that isn't enough by this count, or when the context was set by hand
   above 32K or to the model's maximum (`split.roomy`: that room can't be counted, and `--fit`
   doesn't shrink a context set by hand).

`--rpc` is ordered slowest first, so `--fit`'s fill from the back reaches the slowest last.
`App._write_presets_locked` writes each pooled model's plan (`rpc`, `fit-target`) and keeps it
in `App._plans` for `Model.poolText` / `Model.poolWarning`. Settings.smartSplit false =
`split.plain` (everything, in id order, as in 3.0). A helper with Oracle 3.0 reports no
`gpuBytes`/`lentRamBytes`: `HelperLink.lender()` works them out from `kind`, with no graphics-only
door and no target. The plan uses only sizes, kinds and the link's class, never a measured
delay: llama.cpp unloads a model whose preset section changed.

## Connection check (3.1)

`HelperLink._ping` (every `PING_SECONDS` = 30 s, after a poll, in a thread) times a bare TCP
connection to the helper's machines port: the quickest of 3 (`connect_ms`). The median of the
last 8 is `delayMs`; `link_class` calls it "slow" at ≥ 2.5 ms (after 3 measurements), "quick"
at ≤ 1.5 ms, and in between it keeps its class. The two marks are a judgement (a cable at home
answers well under 1 ms, Wi-Fi rarely under 2), not something measured on many networks. A
change between quick and slow calls `Cluster.changed()` (the plans prefer quick links).

## Models on another machine (2.9)

* **The key.** The helper's llama-server needs its API key. A user's signed `/cluster/status`
  gets `router: {running, keyNonce, key}`: the key XOR an HKDF stream over the pairing secret
  and the nonce (`seal_router_key` / `open_router_key`). A listener can read the answer but
  not the key, and can't change it (the answer is signed).
* **The gate** (`oracle/gateway/routergate.py`, `RouterGate`). A router tunnel ends at the
  gate on 127.0.0.1 (`EngineHooks.router` → `App._own_router()` → (gate port, key)), never at
  llama-server itself. It lets through only `GET /health`, `GET /models`,
  `POST /models/load`, `POST /models/unload`, `GET /props`, `POST /tokenize`,
  `POST /v1/chat/completions` and `.../input_tokens`; anything else is 403
  ("…can use the models here, but not change them"). It checks the key, allows images only
  as `data:` URLs, and counts chats in flight (`in_flight`), which makes this machine's own
  `_model_busy()` say "machine" so it doesn't switch models under someone.
* **The list.** `engines.MultiClient.models()` lists this machine's models and every ready
  helper's at once (`REMOTE_LIST_TIMEOUT` 4 s each). A helper that is slow or away keeps its
  last list (`Remote.listed`) instead of vanishing from the picker. Download and delete refuse
  remote ids.
* **Loading.** `App._switch_to` loads a remote model with `POST /models/load` there, never
  writes `presets.ini` for it, and unloads on that machine only models this machine loaded
  there itself (`App._remote_mine`), so it never stops a model the other machine's person is
  using. When the helper's llama-server says "model limit reached" past the deadline, the
  person gets `MSG_MACHINE_FULL`. A remote model's settings keep only sampling and the system
  prompt (`_REMOTE_KEYS`): memory, thinking and placement are the other machine's business.
* **Council.** Seats on different machines run at the same time with "Run seats at the same
  time" (`councilSideBySide`); `councilModelsAtOnce` limits each machine on its own.

## machines.json

`Store.load` retries a file it can't read right now (5 times, 0.2 s apart) and then raises
rather than start empty; `Cluster.start` then runs with a new id and `Store.frozen`, so
`save()` never overwrites the real file. A file that isn't JSON (or isn't an object) is set
aside as `machines.json.broken` and Oracle starts empty. `apply_settings` is serialized
(`_apply_lock`) and catches up with the latest setting, so switching lending on and off fast
ends where the person left it.

## How much memory, and what fits

* `model_memory(hw)`: what a machine offers: its graphics cards; on a Mac, 3/4 of its memory;
  without a graphics card, 70% of its RAM; with `lendMemory`, cards + 70% of RAM. 3.1:
  `Cluster.lent_memory()` adds `gpuBytes`, `lentRamBytes`, `gpuOnly` and `ramFirst` for the
  user's plan.
* The user adds up what the ready helpers report (`lent_bytes`), and `models.fit_verdict(size,
  moe, hw, lent)` says `pool` / `pool-partial` / `too-big` (shown in the model picker).
* `App._use_pool`: placement "pool" or "local" decides; "auto" uses the machines only when the
  model wouldn't run well here alone (an MoE model that fits here with its experts on the
  processor stays here).

## Status, API and UI

* `Status.machines` (`MachinesSummary`): counts for badges.
* `GET /api/machines`: the whole page (`Cluster.view`): `this`, `machines`, `users`, `found`,
  `pool`, `tag`, and `pairing` (the code) only for the machine itself.
* Changes only from the machine itself (`MSG_PC_ONLY_MACHINES`): `POST /api/machines`
  (address, code), `POST /api/machines/search`, `POST|DELETE /api/machines/pairing`,
  `PATCH /api/machines/{id}` (`enabled`), `DELETE /api/machines/{id}`,
  `DELETE /api/machines/users/{id}`, `DELETE /api/machines/cache`. See docs/API.md.
* Web: `ui/settings.js` (Machines page), `ui/machinestate.js` (pure helpers, tested in
  `tests/web/machines.test.mjs`).

## Tests

* `tests/test_cluster.py`: the SPAKE2 group and key agreement, pairing (right and wrong codes,
  expiry, five failures), signed requests (unsigned, changed, old and repeated ones are
  refused; a full nonce cache refuses), the sealed tunnel (any change, and a stream cut short
  without its end mark, is noticed), machines on 127.0.0.1 pairing and using each other
  through the tunnel with a stand-in for `rpc-server` (its command lines), the router service
  and its key, lending switched off (also switched quickly on and off), removing a machine,
  `machines.json` that can't be read or isn't JSON, a search answer that moves a machine only
  where it proves itself, no new user while the cache is being emptied, and the views.
* `tests/test_routergate.py`: what the gate lets through and refuses, the key, images,
  streaming, and the in-flight count.
* `tests/test_app.py` (`with_mac`): a paired machine's models in the list, loading there,
  a machine that goes away or answers slowly, a model the other machine uses itself is left
  alone, remote settings.
* `tests/test_council.py`: seats on different machines run at once, and take turns without
  "Run seats at the same time".
* `tests/web/smoke.mjs`: "machines: the models on another machine" (the grouped picker and
  the model page).
