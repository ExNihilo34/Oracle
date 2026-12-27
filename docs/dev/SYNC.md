# One set of chats on every machine (Oracle 3.0)

Ask: every Oracle (PC, Mac mini, MacBook Air, and the phones connected to any of them) shows the
same chats and projects, updated live, like the Claude app.

## How it works

One machine is **home**: the one that is on most of the time (for the author's setup, the Mac
mini). Every other machine **shows the home's chats** instead of its own (Settings → Machines →
"Your chats on every machine" → *Show the chats of*). Nothing is copied back and forth, so nothing
can conflict: there is one copy of each chat, on the home, and every device looks at it.

```
 iPhone ─┐                                   ┌─ (Machines pairing, oracle.cluster) ─┐
 browser ┼─► PC's gateway ──► linked.py ─────┤ sealed tunnel, service "home"        ├─► homegate.py ─► Mac mini's gateway
 PC app ─┘     (its own settings,            └──────────────────────────────────────┘    (counts as the paired
               llama.cpp, downloads...)                                                    device made for the PC)
```

* **Pairing** is the Machines pairing of Oracle 2.9: the PC pairs with the Mac mini (Add a
  machine, the 6-digit code). No new codes or keys.
* **The token.** The PC's status question says whether it shows the Mac mini's chats
  (`"chats": true`, Oracle 3.1.1; `Cluster.user_chats` on the Mac mini, which is what "Shown now
  on" lists). A PC that says `false` gets no device; one that doesn't say (before 3.1.1) is
  treated as before. The first time the PC asks with `true`, the Mac mini makes a paired device
  "Gaming PC (Oracle)" in its devices list (`App._home_for_machine`) and sends its token in the
  signed status answer, sealed with the pairing secret (`seal_router_key(..., HOME_KEY_INFO)`).
  Removing that device on the Mac mini's Devices page, or removing the PC on its Machines page,
  stops the PC from showing the chats.
* **The tunnel.** `HelperLink` keeps a third local relay (`home_port`) next to the RPC and router
  relays. Each connection to it opens a sealed tunnel with service "home"; on the Mac mini that
  ends at `HomeGate` on 127.0.0.1, which passes the request to the gateway with
  `X-Forwarded-For` and a non-local `Host`, so it is never "this machine" (never local trust)
  and is only what a paired device may do. Pairing, signing out and the devices list never pass.
* **Which requests go home** (`oracle.gateway.linked.shared`): chats (also sending, the live
  stream of a reply, search, screenshots of a run, answers to a step), projects and their files,
  artifacts, memory, lessons, reminders, work folders, the model list and choosing the model.
  The model list comes back with `where` on each model (`linked.where_models_run`, 3.1.1): the
  home's own models run on the home, and this machine's (in the home's list under its key) here.
  Everything about the machine itself stays local: settings, llama.cpp, downloading and finding
  models, updates, machines, voice typing, Oracle's voice, screen control, devices, status.
  The request passes the local gateway's own checks first, so a phone paired with the PC reaches
  the home's chats through the PC and a stranger reaches nothing.
* **Live status.** `HomeSync` follows the home's `/api/events` and `App.status()` takes the parts
  about the chats from it (`merge_status`: model, threads, memory, lessons, reminders, work
  folders and the new `chats.version`; of `features`, what the chats can do there, while this
  machine's own updates, voice typing, Oracle's voice and the monitor stay this machine's, and
  screen control isn't offered). `Status.sync` says how
  it is going. A page that sees `chats.version` change asks for the chat list again at once
  (before 3.0 it asked every 15 seconds), on every Oracle, linked or not.
* **Replies** are written on the home with the models it can use: its own and, through the 2.9
  router tunnel, the models of machines that lend themselves to it (switch on "Let my other
  machines use this one" on the PC and pair the PC on the Mac mini to use the PC's models too).
* **This machine's own chats move home** (`Mover`): when it first shows the home's chats, and
  whenever the home is back after an outage, its own chats and projects (with files,
  instructions and memory) are sent there; each under the id it had (a new one
  if the home has that id already), so programs that know it still find it, kept once even if sent
  twice (`ChatStore.import_chat`, `importedFrom`), with the reminders that wait in it (they
  come due on the home from then on). A copy of everything moved stays in
  `<data>/sync/moved/`. A chat being answered, or a thread still at work, waits. A project that
  was half made there (the link broke) is finished on the next try, not made twice
  (`sync/state.json` remembers what went where, per home).
* **Memory** stays on this machine too (so it still knows it offline): what is new or changed
  in a note since it last went home is added to the home's note of the same name, line by line
  (`merge_lines`: a fact the home's note already has isn't added again).
* **Offline.** While the home can't be reached, this machine shows its own chats again (a toast
  and Settings say so), and what is made meanwhile moves home when it is back.
* **Loops.** A request passes at most 3 Oracles (`X-Oracle-Hops`); a home whose status says it
  shows this machine's chats, directly or through others (`Status.sync.chain`), is not followed
  (state "loop": on the machine that should keep the chats, set *Show the chats of* to *This machine*).

## Limits (honest list)

* Settings are per machine: the personality, the Council lineups, web search and the other chat
  settings that are used when a reply is written are the **home's**.
* Reminders pop up as a notification on the home (and in Oracle's window on every machine).
* Lessons (2.7) learned on this machine before it showed the home's chats stay here.
* While the home can't be reached, this machine shows its own chats, not a copy of the home's.
  If *Show the chats of* is set back to *This machine* later, the chats that moved home aren't
  brought back (their copies are in `<data>/sync/moved/`).
* The home must let other machines use it ("Let my other machines use this one": the Machines
  API only runs then) and run Oracle 3.0 or later; with an older one the state is "old" and
  says to update it.
* The iPhone and Android apps ask for the chat list every 20 seconds (and when they open), so a
  chat made on another machine shows up there within 20 seconds; a browser page asks at once.
  An open chat's reply streams live everywhere.
* Running programs acts on the machine that writes the reply (the home). Screen control (since 3.12) uses the
  screen of the machine the person writes from, when that machine shares it with the home (Settings →
  Machines → "Use this screen", see REACH.md), else the home's own.
* The iPhone app's offline (on-phone model) chats are not moved home yet; they stay on the phone.
* Nothing was tested on real machines in the cloud session: the tests run two gateways, the
  tunnel and the follower on one computer.
