# Oracle v2.9.0

Oracle is your own private AI on your own computers, powered by llama.cpp. Version 2.9.0 brings
Oracle to the **Mac**, and lets your computers **work together**: chat on your PC while your Mac
does the work, run different models on different machines at the same time, or add their memory
up so a model too big for any one of them runs across them.
Everything still runs on your own computers, with no account and nothing to pay for. Nothing has
to be set up again on your PC.

**Download**
* `Oracle-Setup-v2.9.0.exe`: the Windows installer (recommended). Oracle isn't signed with a
  paid certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v2.9.0-portable.zip`: Windows without an installer; unzip anywhere and run
  `Oracle.exe`. The portable copy tells you about new versions but doesn't install them:
  download the new zip when it says so.
* `Oracle-v2.9.0-macOS.dmg`: the Mac app (Apple silicon, macOS 13 or newer). Drag Oracle to
  Applications. It isn't notarized by Apple (that needs a paid developer account), so the first
  time macOS says it "could not verify" Oracle: click **Done**, then **System Settings → Privacy
  & Security → Open Anyway**. Step by step: the
  [Mac guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP-MAC.md).
* `Oracle-v2.9.0-macOS.zip`: the same Mac app, which Oracle on a Mac uses to update itself.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later on your PC? It installs this update by itself (**Settings →
About → Updates** shows it). From an older version, run the new installer over it: there is no
need to uninstall or quit Oracle first, and your chats, projects, models, settings and paired
devices are kept. The native iPhone app doesn't need to be built again for this version.

**New in 2.9**

Oracle on the Mac
* The same chat app as on Windows, in its own window, with an icon in the menu bar. The first
  start walks you through checking the Mac, installing llama.cpp and picking a model.
* It can open when you log in (**Settings → General → Open at login**) and updates itself from
  this page, as on Windows. It has the same features as on Windows; the microphone and screen
  control ask for macOS's permission the first time you use them.
* This is the first Mac version. It is built and tested on GitHub's Macs; if something doesn't
  work on yours, **Settings → Logs** says what happened.

Your computers together (**Settings → Machines**)
* **Pair** two machines once with a six-digit code shown on the one that lends itself. Only
  machines you paired this way can use each other, and everything between them is checked and
  scrambled, so nobody else on your network can read or change it.
* **Use the models on another machine.** The models on your Mac appear in your PC's model list
  under the Mac's name. Pick one and the Mac does the work while your chats stay on the PC, and
  the PC's own model stays loaded. Your PC can only use those models: it can't download, delete
  or change anything on the Mac, and it never unloads a model the Mac is using for itself.
* **Several models at once.** Each machine runs its own model. In a Council, seats whose models
  are on different machines answer at the same time when **Run seats at the same time** is on.
* **Add their memory up.** A model too big for any one machine runs across them, each holding a
  part. Oracle decides by itself when that's needed (or choose per model: **Where it runs**).
* **Both ways at once.** For your PC to use the Mac's models *and* the Mac to borrow the PC's
  memory, pair in both directions (the [machines guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/MACHINES.md)
  shows how).
* A machine that lends itself stays awake while it's plugged in, so your other machines can
  always reach it (**Settings → Remote access → Keep this PC awake**).
* Good to know: all machines need Oracle 2.9 and the same home network, and a network cable is
  much faster than Wi-Fi. A PC can lend its computer memory (RAM) as well as its graphics
  card's only with an NVIDIA card. This is the first version with machines: if something
  doesn't work, **Settings → Logs** on both machines says what happened.

llama.cpp updates itself
* About once a week, while Oracle has nothing to do, it installs the newest llama.cpp that has
  been out for a day. If the new one doesn't start, Oracle goes back to the one from before by
  itself. Switch it off in **Settings → llama.cpp**. Machines that lend themselves get the same
  build as the machine using them, by themselves.

For apps that use Oracle's API (2.9)
* Nothing changed for existing apps. New: `"machines"` in `Status.features`, `Status.machines`,
  `/api/machines` (and its pairing, search and cache routes, PC only for changes), the settings
  `lendMachine`, `machineName`, `lendMemory` and `engineAutoUpdate`, `ModelSettings.placement`,
  the fit verdicts `"pool"` and `"pool-partial"`, and models on another machine
  (`"<id>@<machine>"`, `source: "machine"`, `machine`). See the
  [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

**New in 2.8** (if you skipped it)

Oracle's personality
* Every model now reads the same short set of instructions first, in every chat, project chat
  and thread: be warm and direct, explain jargon in plain words, lead with the answer, think
  hard problems through and keep simple answers simple, and above all be honest (never claim
  to have done something it didn't, and say "I'm not sure" when it isn't).
* See it and change it in **Settings → Personality**. `{name}` in the text becomes your name from
  **Settings → General**. **Reset to default** puts Oracle's own text back, and a switch turns
  the personality off.
* It is kept short on purpose: small models follow a short, clear list better than a long one.
* A model's own **System prompt** (Settings → Models) still works. It comes right after the
  personality, so where the two differ, the model's own prompt wins. Oracle's tool, project and
  memory instructions come after both, as before.

**Fixed in 2.7.4** (if you skipped it)

Small models sometimes write "I've set a reminder for 3 PM" or "I searched the web" without
doing it: they describe the action instead of carrying it out. Version 2.7.3 fixed this for
threads in a project. This version covers everything else a model can claim.

* **Done for real** when the reply only talks about it: setting a reminder, saving to memory,
  and sending a message to a thread. These are safe to do afterwards and can be worked out from
  what the reply says.
* **Pointed out plainly** under the reply when it didn't happen: a web search, running a
  program, reading or changing a file in a connected folder, cancelling a reminder, clicking or
  typing on your screen, and making an artifact. For example: "No web search was made for this
  reply, although it says so. What it says comes from the model itself and may be out of date."
* Oracle never changes or deletes a file afterwards on the strength of a sentence: a misread
  sentence must not be able to harm your files.
* Models are now told from the start to say they did something only when they did, and to say
  so when they can't.
* If a reminder or note still can't be made (the model can't use tools, or a limit is reached),
  the line under the reply says so. A claim is never left standing alone.

**Fixed in 2.7.3** (if you skipped it)

Threads in a project
* In a project chat, a small model could write "I have started the thread" without starting
  one, so no thread appeared. Oracle now makes the model start it for real before the reply
  ends, and says plainly under the reply when it still couldn't.
* When the thread tools didn't fit in a small context, the model was still told to use them. Now
  it is told that it can't start threads itself, and suggests a title and task for you instead.

**Fixed in 2.7.2** (if you skipped it)

Learning from your feedback
* A thumbs up or down given to a reply in a chat you hadn't written in since Oracle's last look
  back was never seen, so Oracle couldn't learn from it. That's the usual way to rate a reply:
  read it, then rate it. Oracle now notes every chat you rate and reads it at its next look back.
* When the model was unloaded during a look back, or gave no answer, the replies it was shown
  counted as done and were never looked at again. Now they wait for the next look back, and
  **Settings → Learning** says what happened.

**Fixed in 2.7.1** (if you skipped it)

Slow models
* A model that writes only a few words a second (usually because it doesn't fit in your graphics
  card's memory) could think for the whole 15 minutes a reply with tools may take, and then end
  with "The model tried to use a tool but wrote the request in a way Oracle couldn't read". The
  real problem was the time, so the reply now says that, and its **Retry** offers less thinking.
* Oracle now remembers how fast each model writes. When a model is slow, its thinking is kept
  short enough that it still has time to answer, so replies finish instead of running out of
  time.
* The first time a model writes fewer than 6 tokens a second, a quiet line under the reply says
  so and what usually helps: a smaller model, or a smaller **Context size**.

**New in 2.7** (if you skipped it)

Oracle learns from your feedback
* When your PC has been quiet for a while (and at most every few hours), Oracle looks back at
  the replies you rated with a thumbs up or down (and what you said was wrong), the ones you
  asked it to **Retry**, and the ones you corrected in your next message ("No, I meant…").
* From those it writes a few short **lessons** for itself, such as "Lead with the answer and keep
  it under 150 words". Every reply after that follows them, in every chat and with every model.
  A lesson the cases show to be wrong is dropped again.
* Only what **you** did counts. A reply nobody reacted to teaches nothing, and a lesson about
  web addresses, passwords, tools, permissions or "ignoring rules" is thrown away, so a web page
  quoted in a reply can never teach Oracle anything. Lessons only change how Oracle answers;
  they never allow anything that would otherwise ask you first.

Settings → Learning
* **Learn from your feedback:** **Learn by itself** (the default), **Suggest, I decide** (new
  lessons wait for you to **Keep** or **Turn down** them), or **Off**.
* Every lesson, with where it came from. **Pause**, **Edit** or **Delete** any of them, or
  **Add a lesson** of your own ("Use metric units"). Oracle never drops your own lessons.
* **What changed:** every lesson learned, dropped, kept, edited or deleted, each with **Undo**.
* **Review now** looks back at once (the model has to be loaded).
* **How replies were rated:** each model's thumbs up and down, retries and corrections, a tip
  when one model clearly does better at code, writing or questions than another, and how replies
  were rated before and since Oracle began learning.
* On a phone, the Home Screen app has **Settings → Learning** too. The native iPhone and Android
  apps don't show it yet, but their chats follow the lessons like every other chat.

For apps that use Oracle's API (2.7)
* Nothing changed for existing apps. New: `"lessons"` in `Status.features`, `Status.lessons`,
  the setting `selfImprove` (`auto`, `ask` or `off`), `GET/POST /api/lessons`,
  `PATCH/DELETE /api/lessons/{id}`, `POST /api/lessons/review` and
  `POST /api/lessons/changes/{id}/undo`. See the
  [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

**New in 2.6** (if you skipped it)

These work in any ordinary chat with a model that can use tools, loaded with a context size of
12K or more. There is nothing to switch on in the chat; each has a switch in **Settings → Tools
→ In every chat**.

The date and time
* The model now knows today's date and the time on your PC, in every chat, even with web search
  off. "What day is it?", "how many days until the 24th?" and "next Friday" work as you'd expect.

Your earlier chats
* Mention something from another conversation ("what did we decide about the roof?") and the
  model searches the text of your earlier chats and answers from what it finds. A chat in a
  project searches that project's chats.
* The chat list's search box finds words **inside** chats too, as you type, listed under
  **Found in the text** with the line that matched. Until now it only looked at titles.

Memory on request
* "Remember that I'm vegetarian" is saved to Oracle's memory at once, and the model can look up
  what is saved. Oracle still learns by itself after each reply, as before.
* A safeguard: in a reply where the model has just read a web page, a file or an earlier chat,
  it can't save to memory, so a page can never plant something there. Ask again in your next
  message if you do want it saved.

Reminders
* "Remind me tomorrow at 9 to call the dentist." When the time comes, Oracle writes the reminder
  into that chat, shows a notice in every open Oracle window, and shows a Windows notification.
* **Settings → Tools** lists the reminders that are waiting; delete any you no longer need, or
  ask the model to list or cancel them. A reminder is shown once; repeating reminders ("every
  Monday") are not there yet.
* Oracle has to be running when a reminder is due (it starts with Windows). If it wasn't, the
  reminder is shown as soon as Oracle starts and says that it is late. A phone shows the
  reminder in the chat, not as a phone notification.

Running programs (off until you switch it on)
* With **Settings → Tools → Run programs** on, the model can write a short Python program and
  run it on your PC for an exact answer: sums with many numbers, dates and time zones, counting,
  sorting, working through data. Nothing has to be installed.
* **It asks every time.** The reply shows the whole program with **Run it** and **Don't run**
  (on the PC, the phone and the iPhone app). There is no "always allow", and no answer in 10
  minutes means no. Your answer only ever counts for the program you were looking at, and a
  program with invisible characters in it is refused before it is shown. A program runs for 2
  minutes at most; if it is stopped, you still see what it had printed.
* Please read this once: a program can do what you can do on the PC (read and change your
  files, use the internet), and Oracle does not fence it in. That is why you see it first, and
  why only the PC itself can switch this setting on.

On your phones
* Native iPhone app (build it again from this release with Xcode): the run-a-program question
  with the program and its two buttons, and what the program printed.
* Oracle for Android shows these steps but can't answer the question yet; answer it on the PC
  or in the browser.

For apps that use Oracle's API (2.6)
* New: `"ownTools"` in `Status.features`, the settings
  `tellTime`, `chatSearch`, `reminders` and `codeRun` (PC only), `GET /api/chats/search?q=`,
  `GET /api/reminders`, `DELETE /api/reminders/{id}`, `POST /api/reminders/{id}/seen`,
  `Status.reminders`, `reminder` on a message, and the step kinds `chats`, `memory`, `code`
  (with `code`, `output`, `problem`, `askOnce`) and `reminder`. A waiting step now has
  `askId`; send it back with the answer (needed for a program, optional for a folder change). See the
  [API guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/API.md).

**Fixed in 2.5.1** (if you skipped it)

One window after an update
* The window from before an update now loads the new version by itself, and the new Oracle no
  longer opens a second window next to it. This takes effect from the next update after 2.5.1:
  an update from 2.5.0 or older may still leave the old window open one last time. Close it
  with the **×** in its corner.

**New in 2.5** (if you skipped it)

Folders on your PC
* **Settings → Folders** (on the PC): add a folder and choose **Read only** (Oracle can look at
  the files) or **Read and edit** (it can also make, change, move and delete files). Only the PC
  itself can add a folder or allow changes. Whole drives, your whole user folder and Windows'
  own folders can't be shared.
* **In a chat**, the **+** button has a switch for each folder, and a pill shows which are on.
  A project can link folders on its page, so every chat and thread in it can use them.
* Oracle can list a folder, search file names and text, and read text files, PDFs, Word,
  Excel, PowerPoint and EPUB files.
* **It asks first.** Before a change, the reply shows exactly what will change, with **Allow**,
  **Allow all in this reply** and **Don't allow** (also on your iPhone). No answer in 10
  minutes means no. In **Settings → Folders** you can choose to be asked only before deleting.
* **Undo.** Oracle keeps the old version of every change for 7 days; each change in a reply has
  an **Undo** button.
* Native iPhone app (build it again from this release with Xcode): answer Oracle's questions,
  see the change and undo it. Oracle for Android doesn't show these questions yet; there a
  change simply doesn't happen.

For apps that use Oracle's API (2.5)
* New: `"folders"` in `Status.features`, `Status.workFolders`, `/api/workfolders`,
  `POST /api/chats/{id}/steps/{step}/answer`, `folders` on chats and projects, the setting
  `folderAsk`, and folder steps (`kind` "folder", with `diff`, `change`, `undone`).

**What's in it**
* Windows PCs and Apple-silicon Macs. Pair your computers to use each other's models, run
  several models at once, or run a model too big for one of them across them.
* Starts with Windows (or when you log in on a Mac) and opens the chat window straight away;
  type while the model loads.
* Updates itself, and installs and updates llama.cpp for you, picking the right build for your
  graphics card.
* Finds models already on your PC and suggests downloads that fit your hardware.
* One-click model switching from the message box or the tray, and the context size right next
  to it.
* A clean chat app with chat history, search, starred chats, pictures (for models that can see),
  code blocks, the model's "thinking", a Thinking level per chat, and message actions (copy,
  edit, retry, thumbs up or down, delete).
* The Council: several models answer together, in six styles, with the seats you choose.
* Voice typing, voice conversations and Read aloud, all on your PC.
* Web search, Projects with files and instructions, and screen control that asks before every
  action (PC only, off until you switch it on).
* Folders on your PC the model may read and, if you allow it, change: it asks first, with Undo.
* The date and time, a search through your earlier chats, reminders, and (if you switch it on)
  short programs that run only after you say yes.
* Artifacts, a project chat that starts threads, and a memory Oracle keeps up to date itself.
* Lessons: Oracle learns how you like to be answered from your thumbs up and down, retries and
  corrections, and gets better over time. You see and can undo every change.
* iPhone: add Oracle to the Home Screen, or build the native app in `ios/` with Xcode.
* Access from anywhere through Tailscale. Every new device is paired with a short-lived code
  shown on the PC (valid for 10 minutes; it works up to three times, so the same code also
  connects the Home Screen app).
* Use Oracle from other apps (editors, scripts) with an API key from Settings → Connect iPhone →
  Create an API key. It works with Oracle's OpenAI-compatible API only.

New to Oracle? Start with the [setup guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP.md).
