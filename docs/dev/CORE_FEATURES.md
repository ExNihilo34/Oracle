# What every Oracle version keeps

The owner asked for these five things and asked that no later version lets go of them. They hold
for the Windows app (`desktop/`), the service with its web and Mac app (`oracle/`) and the iPhone
app (`ios/`). A release that drops one is not finished. When a part moves, update this page.

1. **Auto permissions.** Next to "Ask" there is an "Auto" mode: low-risk actions go ahead without a
   question, everything else still asks. The rules live in one place, `oracle/autopilot.py`; every
   app only shows and sets the mode (`Status.approvals`, `PUT /api/approvals`). Deleting, sending,
   running programs, trading and money always ask. Tests: `tests/test_autopilot.py`.
2. **A live "thinking" readout.** While Oracle works, a small mark blinks and the words change, with
   the time so far. The words and the timing are the same in every app:
   `oracle/web/assets/ui/thinkingline.js`, `ios/Oracle/Support/ThinkingLine.swift`,
   `desktop/*/windows/src/ThinkingLine.cs`. All three have the same test vectors.
3. **Replies letter by letter.** Text rolls out evenly, never as whole words or lines at once, and
   never holds a finished reply back: `typewriter.js`, `Typewriter.swift`, `LetterFlow.cs`.
4. **One Oracle on every device.** Windows, macOS and iOS get the same features with the same words
   and work on the same chats. A change to one names what the others need.
5. **Any number of machines.** Not one fixed computer: any paired Mac or PC can be shown, used,
   paused, added and removed (`oracle/cluster.py`, the Machines pages).
