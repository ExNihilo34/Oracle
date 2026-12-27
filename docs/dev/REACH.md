# Working on your other machines (Oracle 3.3)

A reply can use folders and the screen of another of the person's machines. Code:
`oracle/reach.py` (both ends), the "reach" service of `oracle/cluster.py`, the routing in
`oracle/tools/folders.py`, the chat answers in `oracle/screen.py`, the wiring in `oracle/app.py`
and `oracle/toolkit.py`. Tests: `tests/test_reach.py`, `tests/test_reach_app.py`,
`tests/web/reach.test.mjs`.

## Who reaches whom

The machine that runs the reply (A) reaches the machine that is worked on (B). With "one set of
chats on every machine" replies run on the home, so A is the home. B must be a machine A *uses*
on its Machines page: B lends itself to A (`lendMachine`), the two paired with a code, and A
polls B's signed `/cluster/status` every five seconds.

B decides what it shares, in its own settings `shareFolders` and `shareScreen` (default false,
PC-only: only B's own page can change them).

## The link

`Cluster._h_status` on B adds `reach` to its status answer for A: `{"on", "folders": [{"id",
"name", "access"}], "screen": {"on", "why"}, "keyNonce", "key"}`. `key` is a token made for A
alone, sealed with the pair's secret (`seal_router_key` with `REACH_KEY_INFO`, so a router key or
a chats token can't be read as one). `cluster.read_reach` on A opens it and keeps only what has
the expected shape.

`HelperLink` on A listens on a 127.0.0.1 port (`reach_port`) and relays each connection through
the sealed tunnel, service `"reach"`. B's `Cluster._reach_tunnel` ends the tunnel at B's
`ReachGate` on 127.0.0.1, and only while B lends itself, offers something and still knows A.

## B: the gate

`reach.ReachGate` is a small HTTP server on 127.0.0.1. Every request carries A's token. It runs
B's *own* tools:

* `POST /folders/run {tool, args, folders: [{id, name}], chat, step, run}`: B builds its own
  `FolderKit` from those of its folders that are in its list now (under the names A gave them,
  which is what the model writes paths with) and runs the tool. So path checks, the history for
  Undo and the "ask before" setting are B's.
* `POST /commands/run {tool, args, chat, step, run}` (3.7): `run_command` or `running_programs`, only
  while B's `shareCommands` and `codeRun` are on, and only for the machines in B's `shareCommandsWith` (3.12:
  a list of `<id>@<when paired>`, empty until the person chooses, so that a new pairing starts without it; when it is
  taken away, `end_commands` stops that machine's commands and programs). A needs no `codeRun` of its own: with it off, the chat's
  tools offer B alone (`ShellKit.here`). `listed` in the body carries A's "Always ask about" words; B looks for
  those and its own, so what a command starts on B is found by either list. The question shows in the chat on A with the whole
  command. B says how risky it is (`risk` on the step, a word of `oracle/risks.py`, since 3.8) and A, whose
  chat it is, decides by its own mode whether the person is asked. A question from an older B, without
  `risk`, is read on A; what that command starts can't be seen from A, so A asks unless it only shows
  something. Whoever may write in a chat on A uses A's right, so also a phone or another machine that shows A's
  chats. When the connection breaks after a command was handed over, A tells the model
  that its end is unknown and to look before it runs it again (`MSG_UNKNOWN_END`). A remembers which machines let it (`remote-commands.json`), to say that one is off; a "no" counts
  only after 30 seconds (`COMMANDS_NO_SECONDS`), because a machine that is shutting down says no for a moment. "Allow all" never answers it, and A sees only the programs it started itself.
* `POST /changes/{change}/undo`: B's own Undo.
* `POST /screen/open`, `/screen/step`, `GET /screen/wait`, `POST /screen/close`: one
  `ScreenSession` of B's own `ScreenController` (`remote=<A's name>`), with B's blocked programs,
  limits, bar, keys and Esc. `max actions` is never more than B's setting.
* Work runs as a job: `GET /jobs/{job}?after=n` (long poll) gives its step changes and its
  result; `POST /jobs/{job}/answer {askId, answer}` answers its open question; `/cancel` stops it.

A run nobody asked about for `HEARTBEAT` seconds ends (A went away). Switching `shareScreen` off
ends the runs at once (`forget_runs`); removing A on B forgets its token (`forget`).

## A: the client

`reach.Reach` lists what the paired machines offer. A remote folder has the id
`<machine id>.<folder id there>`, the name `"<name> on <machine>"` (unique among A's own), and
`remote` (the machine id). `GET /api/workfolders` lists them after A's own. A chat may switch
them on (`App._clean_folder_ids`); a project may not.

`FolderKit.remote` (set by `App._folder_kit`) is `Reach.runner(...)`. Each folder tool is a
`_Routed`: the first path segment says which computer the call is for. `move_file` across two
computers is refused; `find_in_folder` without a place asks every computer.

`Reach._follow` follows a job on B. A question of B's (`status: waiting` with `askId`) is asked in
A's chat through A's `Asks`, so `POST /api/chats/{id}/steps/{step}/answer` answers it, and the
answer goes back to B. "Allow all in this reply" holds on both. Which machine a change was made
on is noted in `remote-changes.json`, so Undo in the chat goes to that machine.

A chat is switched on for B's screen with `POST /api/chats/{id}/screen-machine`
(`Reach.arm`, off again 30 minutes after it was switched on or last used). `Toolkit.plan` then
makes the usual screen plan with `RemoteComputerTool` and `RemoteScreenSession`. The model must
pass the same checks as for A's own screen (`Toolkit.remote_screen_problem`). The run's
screenshots are saved on A under `screens/<chat>/<run>/` with a file `remote`, which is what lets
the gateway serve them to the person's other devices.

Since 3.12 no chat has to be switched on: every ordinary reply gets the `computer` tool with all the screens
it may use (`Toolkit._computer`, `oracle/screenuse.py`), the one of the machine the person writes from first.
Such a run is opened with `mixed: true` (no limit of actions; `actions`: those the reply did before), and each
step carries `askApps` (A asks once for each program) and `listed` (the person's own list on A). What the person
allowed is kept on B. An older B ignores all of these and asks before every action.

## What is different from a machine's own screen (on purpose)

* A question of a remote run can be answered from the chat (`ScreenSession.answer`, only when
  the session has `remote`, or the person wrote from another device: `chat_answers`). A run the person
  asked for at the machine itself still needs a physical key there.
* `gateway.public_step` passes a step with `remote` whole (ask, typed text, picture) to every
  device, and such a reply keeps its thinking.

## Limits

* The native iPhone app draws the screen answers since 3.12; the Android app doesn't, and neither has the menu rows.
* Tried on real machines with 3.8.0 (December 2026): a chat on a Windows PC ran commands on a Mac through
  the tunnel, in Ask, Auto and Bypass. The folders and the screen of another machine: only on one
  computer so far.
