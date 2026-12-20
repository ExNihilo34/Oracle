# Oracle 2.10: one set of chats on every device (design draft)

Ask: every Oracle (PC, Mac mini, MacBook Air, iPhone, Android) shows the same chats and
projects, updated live, like the Claude app.

## Today (2.9.7)
* Each desktop Oracle keeps its own `chats/`, projects, artifacts and memory.
* Phones and browsers paired to one Oracle already see that Oracle's chats live
  (`/api/events` + `/api/chats/{id}/stream`).
* iPhone offline chats live on the phone only.

## Design: one "home" Oracle
* Settings → Sync: **This Oracle is home** (default) or **Use chats from <machine>**,
  picked from machines paired on the Machines page (same SPAKE2 pairing, no new codes).
* A linked Oracle's window shows the home's chats, projects, artifacts and memory through
  the sealed machine link, so every change appears everywhere at once (same live events the
  phones use). Nothing is copied, so there is nothing to conflict.
* Replies are still written by whichever models the home can use: its own and those of
  paired machines (2.9 router tunnel), so the PC's and Air's models stay available.
* Things that belong to one computer stay local: Settings for this machine, Machines,
  screen control, work folders, llama.cpp/engine.
* **Offline**: if home can't be reached, the linked Oracle switches to its own local chats
  and says so. Chats started while offline get new ids, so when home is back they are
  moved home whole (no merging of the same chat from two places). Same for iPhone
  offline chats.
* One-time import: turning on "Use chats from <home>" offers to move this machine's
  existing chats and projects home.

## Open questions
* Which machine is home (Jake's card; recommended: Mac mini).
