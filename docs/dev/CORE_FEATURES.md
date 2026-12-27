# What every Oracle version keeps

The owner asked for these eight things and asked that no later version lets go of them. They hold
for Oracle on Windows and the Mac (`oracle/`, with its page in `oracle/web`) and the iPhone app (`ios/`). A
release that drops one is not finished. When a part moves, update this page.

Since 3.10 the page is Oracle for Windows again. The native Windows app (`desktop/`) is kept as a way back
(see `AGENTS.md`); the `desktop/` files named below are its parts of the same features.

1. **Permissions that don't get in the way.** Three modes, the same on every device: "Ask" (every time),
   "Auto" (only about the actions with the highest risk; the owner was asked far too often before 3.8) and
   "Bypass" (nothing, except trading and money and the person's own "Always ask about" list, which hold in
   every mode; a program nobody can look into counts as one that may trade). What is risky is in one place,
   `oracle/risks.py` (with `oracle/starts.py`, what a command starts), who answers in `oracle/autopilot.py`;
   every app only shows and sets the mode (`Status.approvals`, `PUT /api/approvals`): `approvals.js`,
   `Permissions.swift`, `PermissionChoice.cs`. An update never changes the mode. Before a new kind of
   question is added, it needs a risk there, or Auto asks about it too often. Tests: `tests/test_risks.py`,
   `tests/test_autopilot.py`.
2. **A live "thinking" readout.** While Oracle works, a small mark blinks and the words change, with
   the time so far. The words and the timing are the same in every app:
   `oracle/web/assets/ui/thinkingline.js`, `ios/Oracle/Support/ThinkingLine.swift`,
   `desktop/*/windows/src/ThinkingLine.cs`. All three have the same test vectors.
3. **Replies letter by letter.** Text rolls out evenly, never as whole words or lines at once, and
   never holds a finished reply back: `typewriter.js`, `Typewriter.swift`, `LetterFlow.cs`.
4. **One Oracle on every device.** Windows, macOS and iOS get the same features with the same words
   and work on the same chats. A change to one names what the others need. Test:
   `desktop/*/windows/tests/test_together.py`, one chat on Windows, a phone and the Mac.
5. **Any number of machines.** Not one fixed computer: any paired Mac or PC can be shown, used,
   paused, added and removed (`oracle/cluster.py`, the Machines pages).
6. **Permission requests wait.** A request for permission never runs out by itself. It stays until
   somebody answers it, on any device, or stops the reply. A yes that comes late is checked against
   what it was about: a file, folder or window that changed meanwhile is left alone. In
   `oracle/workfolders.py` (`Asks`), `oracle/tools/folders.py` and `oracle/screen.py`. Tests:
   `test_a_question_waits_for_as_long_as_it_takes`, `test_a_late_yes_does_not_reach_what_changed_meanwhile`,
   `test_a_question_waits_past_answers_that_do_not_count`. The same for macOS's own questions: llama.cpp's
   start waits for them (`Supervisor.WAITS_FOR_OWNER` in `oracle/llamasrv.py`). Test:
   `test_on_a_mac_a_start_waits_until_the_question_on_the_screen_is_answered`. Every app says which chat
   waits (`asking` in the chat list, 3.9), also over another open chat, and the buttons come into view.
   Test: `test_the_chat_list_says_which_reply_waits_for_an_answer`. What it asks about is shown whole, with keys
   covered and unseen characters written out (`shownrequest.js`, 3.10), and Ctrl+Shift+Y goes to it.
7. **Oracle really runs things, and says so when it can't.** Programs, terminal commands and servers, on
   this computer and on the person's other machines, and the question, when there is one (item 1), names the
   computer, the folder and the whole command. Never "Allow all". A reply that can run nothing is told so,
   and one that claims a deed nobody did gets a notice. One that writes "Let me check: ... Found it." without
   having looked is made to look, and what it had made up disappears (`claims.unchecked`, `RunPlan.insist`).
   Every app shows those notices and why a reply ended early. In `oracle/commands.py`, `oracle/tools/shell.py`,
   `oracle/reach.py`, `oracle/claims.py`, `desktop/*/windows/src/Approval.cs`. Tests:
   `tests/test_commands.py`, `test_a_command_is_read_and_allowed_on_windows`. It also carries on by itself:
   a model that went away is waited for and asked again, and a long job goes past the step limit. Tests:
   `test_a_reply_goes_on_by_itself_when_its_model_went_away`, `test_a_long_job_goes_on_past_its_share_of_steps`.
   Since 3.12 one reply can work for hours, also past a full context and with nobody there, and "work on it
   for two hours" is taken at its word (`oracle/worktime.py`, `RunPlan.total_seconds`). Tests:
   `test_oracle_works_for_two_hours_in_one_reply`,
   `test_the_clock_of_a_long_job_stands_still_while_it_waits_for_the_person`.
8. **Talking with Oracle.** Speaking instead of typing (the words go into the message box and wait there), a
   spoken conversation (a pause sends it, the answer is spoken while it is still being written, talking or a
   click interrupts it) and Read aloud, with Oracle's own voice, all on the person's own machine. The owner
   missed them in the Windows app and asked that every build keeps them. Speaking never answers, stops or
   runs out a permission request (item 6). The service part is `oracle/voice.py` and `oracle/speech.py`; the
   rules (when a turn ends, what is a sentence, no code read out) are the same in every app:
   `talkstate.js`/`voicestate.js`, `Talk.swift`, `desktop/*/windows/src/VoiceRules.cs`, with the same test
   vectors. Test that fails when a button is missing: `desktop/*/windows/tests/Layout/VoiceWorkflow.cs`. On a
   PC with Oracle: `Layout.csproj -- --voice-live` (real voice in, text out, no sound) and `--devices`.

When the lending machine goes away (it stops lending, sleeps, updates itself or the cable is pulled out),
the model that used it is unloaded at once, every app says why, and it loads again by itself when that machine
is back or with the next message (`App._lender_lost`, `_wait_for_lender`; `relay(..., lost)` in
`oracle/cluster.py`). It must never stay "ready" when it can't answer.
A lending machine that is joined by a cable (Thunderbolt) is used over the cable: `take_quicker_way` in
`oracle/cluster.py`, test `test_a_cable_is_taken_when_it_is_quicker_than_wifi_and_the_machine_proves_itself`.
