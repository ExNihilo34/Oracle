# Oracle v2.3.0

Oracle is your own private AI on your Windows PC, powered by llama.cpp. Version 2.3 adds the
**Council**: several of your models can now answer one message together. They draft, review,
debate or vote, and you can read every step while they work. Choose how the council meets for
each chat, which model sits in which seat, and how many seats there are. Everything still runs
on your own PC, with no account and nothing to pay for. Nothing has to be set up again.

**Download**
* `Oracle-Setup-v2.3.0.exe`: the installer (recommended). Oracle isn't signed with a paid
  certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.3.0-portable.zip`: no installer; unzip anywhere and run `Oracle.exe`. The portable
  copy tells you about new versions but doesn't install them: download the new zip when it says
  so.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later? It installs this update by itself (**Settings → About →
Updates** shows it). From an older version, run the new installer over it: there is no need to
uninstall or quit Oracle first, and your chats, projects, models, settings and paired devices
are kept. If you built the native iPhone app, build it again from this release with Xcode (see
"On the iPhone" below).

**What's new in 2.3**

The Council
* **Several models, one answer.** The **Council** button in the message box (next to
  **Thinking**) lets a chat's replies come from a council. The models in its seats work on your
  message first, each in its own role; then one model writes the reply from their work, the usual
  way, so web search, Projects, memory and artifacts all still work.
* **Six ways to meet**, picked per chat:
  * **Merge**: every seat answers, then the chair combines the best of the answers.
  * **Review**: one seat drafts, the others point out what is wrong or missing, the first one
    revises.
  * **Debate**: the seats answer, read each other's answers and improve their own (one to three
    rounds); the chair combines them.
  * **Route**: the chair picks the seat best suited to each question, and that seat answers.
  * **Triumvirate**: a Builder, a Reviewer and an Optimizer work like a careful engineering
    team. The Reviewer first writes down what a good answer must do; the Builder builds it; the
    Reviewer reports what it finds and the Builder fixes it; the Optimizer improves the approved
    answer with fresh eyes and the Reviewer checks only the changes. Every loop is limited, and
    the reply ends with the assumptions made, what still needs your decision and, when acting on
    it is hard to undo, a checklist.
  * **Magi**: the chair proposes a reply and three judges with different values vote on it:
    Melchior (a scientist), Balthasar (a protector) and Casper (an intuitive). Two of three carry
    it, but when a judge says the stakes are critical all three must agree, and one "no" stops
    it. A proposal that fails is amended once and voted on again; the reply tells you the outcome
    and who disagreed.
* **Watch it work.** A card above the reply shows each seat as it works. Open it to read every
  draft, review and vote as it is written; the Magi show their three votes and the Triumvirate
  its outcome.
* **Your lineup, for each style.** **Settings → Council** keeps a lineup per style. Add or remove
  seats at will (one to eight for Merge, Review, Debate and Route), give each a role (Analyst,
  Creative, Skeptic, Expert, Teacher or your own words) and pick its model from a dropdown, or
  leave it on the chat's model. The Triumvirate and the Magi have three set seats, each with its
  own model dropdown. **New chats start with** sets the style of new chats.
* **Made for one graphics card.** Your PC runs one model at a time, so seats on different models
  take turns, grouped so that each model loads once; seats that share a model are quickest. A
  council takes several times as long as one reply. On a computer with plenty of memory, **Run
  seats at the same time** keeps up to three models loaded together. Picking another model or
  **Unload model** while a council works waits until its reply is finished, as for any reply.
* **Works with everything from 2.2.** Retry a council's reply, or edit your message, and the
  council meets again; **‹ 1/2 ›** shows each version with the council that wrote it. In a voice
  conversation the council sits out so the answer comes right away, and the chat keeps its style
  for what you type.
* A seat whose model was deleted sits out (in the Triumvirate and the Magi the chat's model takes
  its place), **Stop** stops the council too and keeps what was written, and screen control
  replies never use a council.

Also in this version (from 2.2.1)
* **The model stays put while it works.** Picking another model, **Unload model**, changing a
  model's settings and installing a llama.cpp update wait until the reply being written is
  finished; a note tells you so, and the change happens by itself right after. A model in use
  can't be deleted until then, and updates wait for a voice conversation too.
* The message box on a project's page has the sound-wave button: talk in the project chat, or in
  a new chat of the project that is only made once you say something.

On the iPhone
* Home Screen app: everything above.
* Native app (build it again from this release with Xcode): the Council button with every
  style, the council's card with every seat's work, the Magi's votes and the Triumvirate's
  outcome. The seats and their models are set in Settings → Council on the PC or in the Home
  Screen app.
* The native app from 2.2 keeps working, without the Council.

For apps that use Oracle's API
* Nothing changed for existing apps; 2.3 only added parts: `"council"` on a chat, a send, a
  regenerate and a waiting message, the council's record on a reply, the `council` and
  `councilText` stream events, and the council settings. Since 2.2.1, `POST /api/models/select`
  and `POST /api/models/unload` may answer with `"notice"` (the change waits until a reply, or a
  council, is finished). They are described in the
  [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

**What's in it**
* Starts with Windows and opens the chat window straight away; type while the model loads.
* Updates itself, and installs and updates llama.cpp for you, picking the right build for your
  graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks, the model's "thinking", a Thinking level per chat, and message actions (copy,
  edit, retry, thumbs up or down, delete).
* The Council: several models answer together, in six styles, with the seats you choose.
* Voice typing, voice conversations and Read aloud, all on your PC.
* Web search, Projects with files and instructions, and screen control that asks before every
  action (PC only, off until you switch it on).
* Artifacts, a project chat that starts threads, and a memory Oracle keeps up to date itself.
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale. Every new device is paired with a short-lived code
  shown on the PC (valid for 10 minutes; it works up to three times, so the same code also
  connects the Home Screen app).
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
