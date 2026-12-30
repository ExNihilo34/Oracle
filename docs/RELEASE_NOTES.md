# Oracle v3.13.0

**Your agents can use all your computers too. When one is busy or its AI stops, another one answers.**

## Agents and your other machines

* **A busy machine hands over.** Programs that use Oracle with an API key always waited for the computer they connect
  to. Now a free machine answers when it has the same model loaded.
* **When llama.cpp stops, another machine takes over**, even a busy one, as long as the answer hadn't begun. An answer
  that breaks off halfway isn't started again.
* **You choose, in Settings → Agents.** Switch either part off, and pick for each agent: same model only (the default),
  any model, or this machine only.
* **See what happened.** The page shows which machines could help right now, and the last requests that moved. It never
  shows or keeps what was asked.
* **Only your own paired machines are used**, never a paid service.
* **Good to know:** the other machine needs a model loaded already. If the whole computer your agents connect to is off,
  they can't reach Oracle. Install this version on every machine.

---

# Oracle v3.12.0

**Oracle can work for hours in one reply, use your screen when you ask it to, and run programs on another of your
computers from a chat. And its logo now shows what it is doing.**

## Replies that work for hours

* **One reply can work up to 8 hours by itself**, for example on a program. Before, it ended after an hour or 240
  steps. An hour without anything new still ends it.
* **Say how long, in English.** "Work on it for two hours", "keep going until 6 PM" or "work on this overnight" is
  taken at its word, up to 24 hours. "At most 10 minutes" is a limit.
* **A full memory no longer ends the job.** When a chat gets too long for the model, it writes itself notes that take
  the place of the older steps, and goes on. You can read them in the chat.
* **A question late in a long reply is shown.** From step 81 on, a permission question never appeared, so the
  reply waited forever.
* **Waiting for your answer doesn't use up the time**, unless you named a time of day. Nothing answers for you.

## Oracle's logo shows what it is doing

* **The logo takes the place of the small status dot.** It turns, glows and blinks, with its own look for
  starting, connected, writing a reply and a lost connection. The rings are green only while Oracle is connected or writing.
* **It no longer looks disconnected right after a start**, when only the model wasn't loaded yet.
* With **Reduce motion** on, it stands still.

## Screen control

* **Just ask, in any chat**: "open Notepad and write a shopping list". There is no switch in each chat any more, and it
  works beside web search, files and commands, also from your phone. Screen control must be on under **Settings → Tools**
  on the computer whose screen is used.
* **It can do more**: zoom in, drag, hover, hold keys, scroll sideways, type longer texts and use a second screen. The
  limit of 15 actions is gone.
* **Pictures are no longer black** because of a hidden window.
* **Fewer questions.** In Ask, Oracle asks once for each program in a chat. Deleting, sending with Ctrl+Enter and
  typing commands are asked about each time.
* **Trading and money are asked about every time, in every mode**, and so is everything on your "Always ask about" list.
  Oracle also asks when it can't tell what a click would do.
* **You stay in charge.** Press Esc, or move the mouse into a corner of the screen, and it stops.

## Programs on another of your computers

* **A chat can run commands and start programs on another paired computer.** Every step names the computer it ran on.
* **Off until you choose.** On the computer that should run them, open **Settings → Machines → Run commands here**
  and switch on the machines that may. **Run programs and commands** (Settings → Tools) must be on there too.
* **The chat's mode (Ask, Auto or Bypass) decides whether it asks.** Trading, money and what is on either computer's
  "Always ask about" list are asked about in every mode.
* **Good to know:** every device that can write in a chat on the machine you switch on, such as your phone, can have
  commands run this way.
* **Switching it off stops what is still running there.**

## Safer, and plainer

* **"Always ask about" also looks inside scripts.** A script that starts a program on your list by its name alone now
  asks first.
* **Oracle says plainly when it can't run something**, and what would change that, instead of the model claiming
  that it tried.
* **A computer that shows another one's chats stays connected.** Before, its connection broke off again and again while
  nothing changed. The old connections piled up on the other computer until the chats couldn't be shown at all. The
  computer that keeps the chats needs this version.
* **On Windows, a command only runs in a group that Oracle can end as a whole.** If Windows doesn't allow that, Oracle
  doesn't run it, or stops it at once, and says why.
* **The shared folder no longer takes a file for deleted when Oracle just can't read it**, for example because another
  program has it open, or when you choose another place for the folder. Before, such files went to Oracle's trash on
  your other computers. Once after this update, Oracle compares both sides afresh: a file you deleted in between may come
  back, and a file that differs is kept twice.

## Honest limits

* **Screen control hasn't been tried with a real model on a real screen.** Its clicking and typing were tried on a real
  Windows PC with fixed steps, in Edge, Chrome and Calculator. Opening things in File Explorer still has to be tried
  again. On a Mac it was tested only with made-up screens. Firefox wasn't tried.
* **Local models sometimes click the wrong thing**, and a step often takes 5 to 30 seconds. A web page could also try to
  mislead the model. Watch it with anything you couldn't easily undo.
* **Some ways of starting a program on your list from a script aren't noticed**, for example when the script gets the
  name from a file or from another program, or first enters a folder with a space in its name.
* **A long job ends when Oracle or the computer restarts.** Write "go on" and it continues from its last notes. A
  laptop with its lid closed sleeps.
* **Update all your computers**, first the ones that should run programs. An older version doesn't have the choice of
  machines.

# What came in 3.11.1

**Programs of any length, and far fewer permission questions in Auto and Bypass.**

## Programs of any length

* **The limit of 10,000 characters and 300 lines is gone.** A model can run as long a program as it can write: its
  own memory (the context size) is the limit now. The whole program is still shown on its step.
* **A long program is checked to its last line**, in a helper of its own, so Oracle never stands still over it. If the
  check can't finish in half a minute, Oracle asks you.
* **On the iPhone**, a button below a program copies all of it.
* **Two gaps are closed.** A trading program started from a very long line, or from a program with thousands of
  texts, could go unnoticed.
* **With web search on, one step may be as long as without it.** Before, a long program was cut off in the middle.

## Fewer questions

* **A word alone no longer asks.** "Trade", "trader", "crypto", "budget" or "stripe" in a game, an article or a commit
  message made Oracle ask, also in Bypass. Now they count only in a program that also goes online and signs in
  somewhere, or in the name of what is started.
* **A program that can only write files may mention a broker.** It can't trade.
* **Looking at another computer no longer asks**, in Auto and in Bypass: `ssh mini "ps aux | grep x"`, reading a file
  there, or an SSH tunnel that only brings a port to this computer. Oracle took those for a possible trading program.
* **A request to a program on this same computer** doesn't count as sending something out.
* **"Don't change anything" in a chat** still makes Auto ask, but no longer about commands that only look.
* **Still asked about, in every mode:** starting a trading program, orders, live mode, money limits, and brokers in
  anything that can reach them. Also a program that Oracle can't look into, such as one started on another computer.

# What came in 3.11.0

**Web search that searches the whole web, reads more kinds of pages, and looks again when the first try
doesn't answer. And photos that are part of a message.**

## Web search

* **What went wrong.** The search pages Oracle used (Startpage, DuckDuckGo and Mojeek) turn programs away. When
  all of them did, only news headlines and Wikipedia were left, so opening hours or a price couldn't be found.
* **The whole web, dependably.** Oracle now asks **Parallel**, **Exa** or **Tavily** first: search services made
  for programs, free, without an account or a key. When one doesn't answer, the next is asked.
* **More from each search.** Instead of two lines per result, the model gets the passages of the page that fit
  the question, with the page's date when it is known.
* **More than one try.** Up to 8 searches and 8 pages for one reply (before: 4 and 4), and the model is told to search
  again with other words, to check hours and holidays, and to look at dates.
* **Answers checked against what was found.** The model is told to give only numbers, dates and names that a source
  has, to work comparisons out from them, and to say what it couldn't confirm.
* **More pages can be read.** PDFs, and pages found by a search that need JavaScript or don't answer Oracle.
* **Places** without opening hours on the map: the model now looks them up on the web when web search is on.
* **No page can hold Oracle up.** A page made of a very long run of spaces could freeze all of Oracle for half a minute.

## Photos in messages

* **iPhone photos can be attached on the computer.** iPhones save photos as HEIC, which browsers can't show, so the
  file window hid them and dropping one did nothing useful. Oracle now turns them into JPEG itself, on your own
  computer. TIFF pictures work too.
* **On the iPhone, + starts with Camera, Photos and Files**, and Paste when you have copied a picture. Up to 8 photos
  go with one message.
* **A photo that can't be read is never dropped in silence.** Oracle says so, and a photo that is still coming from
  iCloud shows a placeholder until it is there.
* **Very large photos** are read at the size that is sent, with a fraction of the memory.
* **Photos open large**, on the iPhone, in Windows and in the browser: tap or click one in the message box or in the
  chat. Zoom, share and swipe on the iPhone, arrows and **Save photo** on the computer.

## Voice typing on a Mac

* **Voice typing can be set up on a Mac again.** With **Automatic**, Oracle asked for an NVIDIA graphics card, which
  Macs don't have. It now uses the Mac's own graphics. The first time, it downloads the voice model (about 574 MB).

## What leaves your computer

* **The search words and your internet address** go to the service that is asked, as with any search page. Your
  name, your chats and your files don't. For a found page Oracle can't read itself, its address goes there too.
* **These services may use searches to improve what they offer.** If you don't want that, switch off **Settings →
  Tools → Search the whole web with Parallel, Exa and Tavily**. Search is then as limited as before, unless you
  run a SearXNG of your own, which is always asked first.
* **Only pages that a public search or the news found** are ever asked for there. An address you type, your Gmail,
  Calendar and Drive, and the map of a way from your home go to their own site only. When a site refuses Oracle,
  nobody else is asked for that page.

## Honest limits

* The services set how many free searches they give and don't publish the number. When one is used up, Oracle
  leaves it alone for ten minutes and asks the next.
* A model on your own computer can still get a detail wrong, small models more often than large ones. The numbers in
  brackets lead to the sources.
* What a page says can be out of date or wrong, so check hours on a holiday with the place itself.

# What came in 3.10.0

**One Oracle for Windows again: the classic one, with what the native Windows app did better.**

## One Oracle

* **Oracle in the Start menu opens the classic Oracle.** So do the desktop and taskbar shortcuts called
  "Oracle", if they opened the native app.
* **The native app stays.** It isn't removed or changed, works on the same chats, and has its own shortcut in
  the Start menu: **Oracle native app**. If you point "Oracle" back at it, updates leave it that way.

* **Oracle keeps its own icon in the taskbar.** Its window counted as Microsoft Edge, so a pin turned into Edge's.
  Now it has Oracle's name and icon, and its pin starts Oracle. If an old pin shows Edge, unpin it and pin
  Oracle once more.

## New in the classic Oracle

* **Temporary chats.** **+ → Temporary chat** on a new chat: it isn't saved, nothing in it is remembered, and it
  is deleted when you leave it. You have a few seconds to go back, and **Keep this chat** saves it.
* **Continue in a new chat**, below every reply: a copy of the chat up to there, to try something else.
* **Speed modes** for each model (**Settings → Models →** the model): Standard, Eco, Fast and Turbo.
  **Compare speeds** times them on your computer and says which is quickest.
* **Text files into your message.** **+ → Add the text of a file**, or drop it on the chat.
* **Pictures in an unsent message** are still there after a restart, like its words.
* **Ctrl+K does more.** It starts with the chats that are writing or need your answer, and opens temporary chats,
  permissions, voice, thinking, the Council, the Monitor and **All documents**, a list of everything replies made.
* **New shortcuts:** Ctrl+Shift+Y goes to the question that waits for you, Ctrl+Shift+A opens permissions,
  Ctrl+Shift+D types by voice, Ctrl+Shift+L starts a conversation and Ctrl+J shows the Monitor.

* **Keys and passwords in replies are covered**, with **Show** below the reply. Copy leaves them covered too.
* **Links in replies show where they really go** before they open. **Always open this site** skips that for a site.
* **Separate search** (Ctrl+K) looks something up without a model and outside your chats, also while Oracle works.
* **How your always-on Mac starts Oracle** (**Settings → Machines**), if one was set up in the native app: with the
  chat window, or as a server without it.

## Permission questions

* **You see exactly what you allow.** The whole command or program is shown. Keys and passwords in it are
  covered until you ask, and characters that are invisible or change the reading order are written out.
* **"Allow all" for a folder asks once more**, because it can include deleting files.
* **The window's title says when your answer is needed**, without saying what about.
* **Three more ways of starting a trading program are noticed**: from the folder that a command was in before, with
  `..` from a folder that it has just made, and after copying it elsewhere with `tar`.
* **No needless question on a slow computer** about a command that first reads your own shell settings.
* **Know its limits.** A script in another folder that starts every program lying beside it isn't noticed yet, and a
  program written to hide what it starts can still do so. When every command should wait for your yes, choose **Ask**.

## Also

* **The sidebar lists only your own chats.** The chats of a project stay on the project's page.
* **Chats and projects that move to another of your computers stay the same ones**, so programs that opened them
  still find them. Both computers need this version for it.
* **A warning before you overwrite** project instructions or a memory note that changed while you were writing.

# What came in 3.9.1

**Oracle asks before many more ways of starting a trading program, and a Mac runs a model close to its limit
by itself, which is much faster.**

## Trading programs

* **Auto and Bypass ask about more ways to start one.** Oracle already asked about the usual ways. Some less
  usual ones, on Windows and on the Mac, went through without a question. Oracle now looks at every program of
  the folder that a command is given, whatever the command is, and reads what is in it.
* **Copying or moving a script no longer asks** when nothing starts it. Neither does a command that first reads
  your own shell settings, such as `source ~/.zshrc`.
* **Know its limits.** A program written to hide what it starts can still do so, and a few rare spellings are
  open. When every command should wait for your yes, choose **Ask**.

## Models

* **A Mac runs a model close to its limit alone.** Gemma 4 E4B on a MacBook Air with 24 GB borrowed memory from
  another machine for want of a little spare room, and wrote about three times slower for it. A large context
  size that you set yourself, and **All machines**, still borrow.
* **The note about a slow reply names the real reason** when the model uses memory of your other machines.
* **A big download borrows memory right after Oracle starts, too.** Until the list of models had been opened,
  Oracle could try to load it on one machine alone.
* **A click in the list of models isn't lost any more** when news of the computer arrives at the same moment.

## Oracle for Windows 4.7.1

* **Screen readers read the names of projects and chats** in the lists. They used to hear the program's
  internal text.

# What came in 3.9.0

**You can't miss a permission question any more, memory from your other machines arrives faster, and the
Windows app (4.7.0) shows what Oracle knows about you.**

## A question can't be missed

* **Every device shows which chat waits for your answer:** in the list of chats, as a notice over whatever
  chat you have open, and as a notification when no window is open. One tap opens the chat. The question
  still waits for as long as it takes.
* **Its buttons come into view.** With a long message or a small window they could be below the visible part
  of the page. If you are reading further up, the page stays there and a button says **Your answer is needed**.
* **Oracle knows when you said no.** It could answer that it still needed your permission, or ask in its own
  words whether it may go ahead.

## Auto

* **Auto asks about more ways to send something out.** It already asked for the usual ones, such as curl, scp
  or an upload with git. Now it also asks when a Python program, .NET, node or a less common command would
  send a file to another computer. Requests to this computer itself and downloads still go through.

## Lending memory

* **A quicker seal between your machines.** What travels between two machines is still sealed so that nobody
  else can read or change it, now with the method their processors have built in. Machines that both run
  3.9.0 use it by themselves. A machine with an older Oracle still lends its memory as before.

## Oracle for Windows 4.7.0

* **The open chat follows your other devices.** A message, a reply or a permission question from your phone
  now appears at once in the chat you have open. Before, you had to open the chat again to see it. Your
  draft and your place in the text stay.
* **Open another chat while Oracle still answers.** The reply goes on, and its chat follows it again when you
  come back. A new chat, a project and the pages open the same way.
* **A reminder that comes due appears in the app**, over whatever is open, until you choose **Got it**.
  That closes it on all your devices.
* **What Oracle knows** is a new window in the **"+"** menu:
  * **Memory:** read, change and delete what Oracle remembers, and add your own notes.
  * **Learning:** keep, pause, reword or undo the lessons it wrote for itself.
  * **Reminders:** see what is waiting, and delete it.
  * **Personality:** the words every model reads first.
  Until now this was only on Oracle's page.
* **Documents, pages and programs that Oracle writes** appear as a card in the chat. Open one to read it,
  look at its earlier versions, copy it or save a copy. **Documents…** in the **"+"** menu lists them all.
* **Phones and other devices** (**Ctrl+Shift+P**): show the code for a new phone, choose how phones reach this
  PC, and see, rename or remove the ones that have access.
* **Running programs** (**Ctrl+Shift+P**): see what Oracle left running, such as a small web server, and stop it.
* **Models & tools** can now **unload the model**, for example to free the graphics card before a game, and
  set its **context size**: how much of a chat it sees at once. While a reply is being written, both wait
  for its end.
* **Get models** (**Models & tools**, or **Ctrl+Shift+P**): download a recommended model or any other from
  Hugging Face, see how far it is, continue one that stopped, and delete the ones you no longer need.

## Oracle for iPhone

* **The open chat and the chat list follow your other devices at once.** They used to look every 20 seconds,
  and the open chat only when you came back to the app.
* **A reminder that comes due appears in the app** until you tap **Got it**, which closes it on all your
  devices.
* **Documents.** A document, page or program that Oracle writes as something to keep is a card with its
  title. Open it to read it, go through its versions, share or copy it. **Documents…** in a chat's menu
  lists them.
* **Settings → What Oracle knows:** the notes Oracle keeps about you, the lessons it wrote for itself and
  your reminders. Read, add, change and delete them from the phone.

## Also

* **A slow reply from another machine no longer blames a graphics card.** Oracle now says that the
  other machine may have been busy, or that the model doesn't fit in its own memory.
* **When a model can't be loaded, Oracle says why.** It used to blame the memory even when the file was
  damaged, didn't fit, or was too new for llama.cpp. Now it says which it is and what helps.
* **Oracle no longer forgets to learn from a chat** when the model is unloaded or Oracle restarts, for
  example for an update, before it got to it. It picks up where it was.
* **PDF files that only forbid printing or copying are read.** Oracle used to say it couldn't open them.
  A PDF that needs a password stays closed.

# What came in 3.8.1

**Oracle checks before it says something, carries on by itself when a model goes away, and shows a
permission question in words you can read. The Windows app (4.6.1) can listen and speak, has the Council,
and manages a project's files.**

## Oracle says what is true

* **"Let me check… found it" without a look is over.** A reply could describe a check it never made. Now
  Oracle notices, takes the made-up part back, really looks and answers again.
* **Oracle remembers what it ran.** The commands of earlier replies go back to the model as what they were,
  with their results, so it no longer learns to write down a check instead of making one.
* **A check that finds nothing proves nothing**, and Oracle is told so. It also knows where it answers
  itself, so it no longer looks for its own pages on the wrong port.

## Replies carry on by themselves

* **A model that restarts or loses its connection no longer ends your reply.** Oracle waits for it for up to
  five minutes, loads it again and goes on. Steps that are done are not done twice, and **Stop** always
  works. If you unload the model yourself, Oracle leaves it unloaded.
* **Long jobs with commands or folders go on.** They used to end after a set number of steps, and the model
  made up a "budget" to explain it. Now a job that is getting somewhere is carried through.
* **A machine that lent its memory and went to sleep** no longer leaves a model behind that looks loaded and
  can't answer. Oracle says which machine it was, unloads the model and loads it again when the machine is
  back.

* **A model that ran out of memory once no longer stays broken.** It looked loaded but answered every
  message with "Compute error" until you loaded it again. Now Oracle does that by itself and finishes the
  reply. If the memory runs out again right away, it says so instead of trying forever.

* **Commands work with the models you download on a Mac.** They ran with 8K of context, too little for
  Oracle's tools, and 16K was refused as "more than this model takes". Now a Mac starts them with 16K, the
  Context button offers what the model really takes, and when the room is too small, Oracle says so and what
  to choose.
* **Oracle always closes.** On a Mac, a question from macOS that nobody had answered could keep Oracle from
  quitting, and with it an update from being installed.
* **Oracle keeps learning.** Deleting a chat at the wrong moment could stop it from saving new memories until
  the next start.

## Permission questions you can read

* **A question is always shown.** Some requests came up as "cannot be shown safely", with nothing to decide
  on. Now you see what would run, and what is hidden in it is pointed out.
* **More ways to start a trading program are recognized,** and fewer everyday scripts are mistaken for one.

## Your machines together

* **A chat can use a folder of another machine.** The switch was there since 3.3.0, but Oracle refused it.
* **The Council says whose seats answer.** When a machine shows another machine's chats, that machine answers
  with its own seats. Oracle now says so, and where to choose them.
* **File names keep their letters** when an older Windows program prints them (é, ü, ß).

## Oracle for Windows 4.6.1

* **Voice.** Speak instead of typing (**Ctrl+Shift+D**), talk with Oracle (**Ctrl+Shift+T**), and let it
  read a reply aloud with its own voice. What you say stays on your PC, and no recording is kept.
* **Council.** Let several answers be weighed against each other: **"+" → Council**. You see who is writing,
  and can open what each of them wrote. **Seats and models…** there chooses who sits on each council: names,
  roles, models and your own words.
* **Project files and instructions.** Open a project and choose **Files and instructions**. Drop files
  there, read what the model reads, save a copy or remove them, and change the project's instructions.

# What came in 3.8.0

**Far fewer permission questions, and a way to switch them off.**

## Permissions: Ask, Auto or Bypass

Open the "+" menu and choose **Permissions**. In the Windows app it is the button below the message box.

* **Ask** asks before every change, program and command. This is how Oracle starts, and an update keeps
  your choice.
* **Auto now asks only about the riskiest actions.** It used to ask before every command and most
  programs. Now it goes ahead with ordinary work and stops only before it deletes for good, sends
  something out, touches passwords or keys, changes the computer or Oracle itself, stops a program, runs
  code straight from the internet, or does something that looks like trading or money. It says why.
* **Bypass is new.** Oracle does everything without asking, except trading and money, what is on your own
  list, and starting a program it can't look into. The message box shows "Bypass" for as long as it is on.
  One click turns it off.
* **A trading program is recognized by what it starts, too.** Oracle looks into the script, the shortcut or
  the program before it goes ahead, also when one command is hidden inside another. When a command doesn't
  say what it starts, Oracle looks through the project and asks only if it finds a broker, an exchange or
  an order there.
* **"Always ask about" is new.** Write the names of programs, folders or words there. Oracle asks before it
  touches them, in every mode. Put the programs that handle your money on it.
* **One choice for all your devices,** also for commands, folders and screens on your other machines.
* **Steps nobody was asked about say so:** "Went ahead without asking".

## Know this before you use Bypass

* **Bypass can do real damage.** A model makes mistakes, and a web page or an email can contain text that
  misleads it. In Bypass nothing stops it from deleting files for good or sending an email.
* **Oracle doesn't catch every trade.** It recognizes trading and money by names and words, in a command and
  in the files it starts. A program that hides what it does, or one that is started in an unusual way, can
  still get past that. So put the names and folders of programs that handle your money on your list, and
  use Ask when Oracle works near them.
* **Bypass asks a little more often than about money alone.** Some programs show nothing about what they do,
  and one of those could be trading. So Oracle also asks before it starts an unreadable program (some .exe
  and .jar files), a broken shortcut, a file it can't find, a scheduled task, a service or a Docker
  container by its name, or a program on another computer over ssh. Programs you have installed and
  everyday commands go ahead.
* **Auto goes by rules too** and can misjudge an action. A message such as "ask me first" in a chat makes
  Auto ask in that chat. Bypass doesn't stop for it.
* **Switches stay switches.** No mode turns on programs and commands, a folder or screen control for you, and
  the windows Oracle never touches stay untouched.
* **An older iPhone or Windows app** shows Bypass as "Auto".

## Three repairs

* **Mac: ending Oracle from outside no longer leaves its engine running.** When another program or a
  `kill` in the Terminal ended Oracle, llama.cpp stayed behind with the model still in memory, and the
  next Oracle had to use another port. Now that closes Oracle the way **Quit** does. (Force Quit still
  ends it at once.)
* **Windows: an update leaves your "Oracle" shortcuts alone** when they open the native Windows app.
  Installing 3.7.0 pointed the one in the Start menu back at the service.
* **Mac: llama.cpp waits for your answer to macOS.** After an update macOS can ask again whether Oracle
  may open a folder. Oracle used to give up after a minute, and no model could run on that Mac until you
  pressed Restart. Now it waits for as long as it takes, says so, and goes on once you have answered.

# What came in 3.7.0

**Let Oracle do small things without asking, see that it is working, and read replies that write
themselves out letter by letter. The Mac, the iPhone and the new Windows app (4.5.0) now do all of it
the same way.**

## Ask or Auto

* **Auto lets Oracle do low-risk actions without asking.** Those are small changes in folders you
  shared, and programs that only calculate. Turn it on in the "+" menu. It is off until you do.
* **Everything else still asks:** deleting, sending, controlling the screen, other programs, and
  anything that looks like trading or money. Then Oracle says why it asks.
* **What Auto allowed is marked** "Allowed by Auto" in the steps of the reply. You can undo folder
  changes for 7 days.
* **One switch for all your devices.** Turn it on or off on any of them.

## Questions wait for you

* **A permission question no longer runs out.** It used to count as "no" after 10 minutes, or after one
  to three minutes for screen control. Now it stays until you answer it, on any device, or stop the
  reply.
* **A late "yes" is checked.** If the file, folder or window changed while the question waited, Oracle
  does nothing and looks again.

## Oracle can run commands and servers

* **Commands in the terminal.** Switch on "Run programs and commands" under Settings → Tools, on the
  computer itself. A model can then make a backup, run a script or start a server for you.
* **You are asked every time.** You see the whole command, the computer and the folder first. Auto never
  answers for you here, and there is no "Allow all".
* **Servers keep running** until you stop them under Settings → Tools or Oracle closes. A command may
  take ten minutes.
* **On your other machines too,** if you switch on "Run commands here" on that machine.
* **No more pretending.** A model without these tools is told that it can't run anything, and a reply
  that says it started a server or made a backup when nobody did gets a notice.
* **A Python program that starts another one** no longer opens a second Oracle.

## The cable between two machines is used

* **Oracle moves to a quicker connection by itself.** With a Thunderbolt cable between two Macs, Oracle
  used to stay on Wi-Fi when it had found that first.

## You see that it is working

* **A small ring blinks and the words change** while Oracle works, with the time so far. When it uses a
  tool, the line says which. When it waits for you, it stands still.
* **Replies write themselves out letter by letter,** at an even pace, and never hold back a finished
  reply.

## Honest limits

* **A command runs as you.** It can change or delete anything you can, and Oracle can't undo it. Read it
  before you allow it.
* **Auto can misjudge an action.** Its rules are careful, but they are rules. Keep "Ask" for folders
  where a wrong change would hurt.
* **A question is lost if Oracle closes** on the computer that writes the reply. Ask again then.
* **While a question waits, Oracle doesn't update itself.** It does so once the reply is finished.
* **The two questions the computer itself shows** (a Yes/No window before a protected setting changes
  while screen control is on) still close after a minute and count as "no".
* **The iPhone app doesn't update itself.** Build it again in Xcode to get this version.

# What came in 3.6.3

**Places and directions that are what you meant: "the airport" and "the nearest gas station" work,
"Santa Fe" is the one in your own country, and a route ends where you can walk in.**

The live lookups were checked twice more on a real PC. Most answers were right. This release fixes the
ones that weren't, and names like them. There is nothing to set up: ask as before. It also fixes a
first-run setup that could get stuck, and brings what the new Windows app (Oracle 4.1) needs. There
are no releases 3.6.1 and 3.6.2: both are in this one.

## Airports

* **Oracle knows 750 airports** that airlines fly to, by the names people use: "O'Hare", "Heathrow",
  "Austin airport", "LAX". Before, "O'Hare" was a neighborhood of Chicago, and "Austin airport" an
  airstrip in Nevada.
* **"The airport"** is the one that most people near you use. If there is another one, the reply names
  it.
* **Directions end at the terminal,** not in the middle of the airfield, where the nearest road can be
  one behind the runways. Say which one ("JFK Terminal 4", "the McNamara Terminal at DTW"), or you
  are taken to the largest, and the reply names the others.
* **"Airports near me"** lists the ones with airline flights, not every small airstrip.
* **Ask how long a flight takes,** and you get a rough time and the two airports people would use.
  Oracle still has no flight schedules.

## Places

* **Towns that share a name are told apart.** Oracle used to take the nearest one or the first on the
  list, usually the largest: the Santa Fe in Argentina, the Valencia in Venezuela. Now it goes by
  what the name stands for, how large each town is and how far away. "Columbus" is the one in
  Ohio for somebody in Cincinnati, although a much smaller one in Indiana is nearer. And a town in
  your own country usually goes before one abroad.
* **When a name stays open, the reply says so.** Ask for the weather in Naples, and you get Italy's
  with a line that says "if Naples, Florida, United States was meant, its full name will find it".
* **"Petra" and "Alhambra"** are the sights in Jordan and in Spain. They were a village on Mallorca
  and a part of Phoenix. The "Grand Canyon" is where its visitors go, and not a spot in the wilderness
  60 km from there.
* **"Richmond, CA" is in California.** CA is short for Canada too, and Oracle went there: to
  Richmond near Vancouver, and for "Ontario, CA" to Toronto. In the same way "Salem, IN" was in India
  and "Trinidad, CO" in Colombia. Now the two letters are the American state, unless you are in the
  other country yourself.
* **Short forms** are understood: "Ft. Worth", "Mt. Vernon", and countries like NZ, PNG and KSA.

## Directions

* **"Directions to the nearest gas station"** go to the nearest one. So does "Costco", "a pharmacy near
  Union Station", and some 300 other names that stand on many doors.
* **On foot and by bike, over land.** The free route service treats a boat like a street: from Union
  Station in Chicago to Navy Pier it sent walkers on a river taxi, 59 minutes and a fare, where the
  walk takes 54. Now the way over land is the answer, unless it is much longer.
* **When a ferry is the better way,** the reply also says how long the way without it would be.
* **"Drive to Paris", asked in Dallas,** is answered with the way to Paris, Texas, and the reply says
  that no road leads to the one in France. Before, the answer was "no way was found", or worse, a
  drive that began in Portugal.
* **When a route stops short,** the reply says how far: no path leads to the Statue of Liberty.
* **A second service for walks and bike rides.** When the first one doesn't answer, Oracle asks
  [Transitous](https://transitous.org), the service that public transit comes from.

## Weather

* **"Rain" or "snow", by the temperature.** The forecast said "chance of rain or snow" on a day with
  13 °C (56 °F).

## First-run setup

* **It no longer gets stuck after the model download.** When the new model showed up a moment after
  its download was done, **Continue** stayed off for good. Now setup keeps looking for the model
  for up to a minute, and then goes on.

## For the new Windows app (4.1)

* **Its "Parallel search" works with this version.** The app asks Oracle whether web search is on,
  and whether screen control is on and running. Older versions couldn't answer, and the app said
  "Can't check Oracle permissions". These three answers are all it gets, and only on the same computer.

## Screen control

* **"Test this model" is closer to the real thing.** It uses the settings of a real run, counts only
  a single click that a real run would accept, and gives Qwen models clearer instructions. A model
  still has to hit seven of nine buttons. One that passed before keeps its result.

## What leaves your computer: a little more

* **To Wikipedia:** also a name that several towns share, and three letters like "LAX". It gets the
  name and never where you are.
* **To OpenStreetMap's search:** also such a name, when Wikipedia doesn't settle which town it is.
  Here too it is the name alone.
* **To OpenStreetMap's search and Photon:** the point of an airport, to find its terminals. And for
  directions to the nearest of a kind, what "near me" always sent: what you look for, and the starting
  point rounded to about 100 meters.
* **To Transitous:** the start and the end of a walk or a bike ride, when the first service doesn't
  answer or its way takes a ferry.

Which airport is meant is worked out on your computer, from a list that comes with Oracle. Its
three-letter code is then looked up like any name, for the exact point.

## Honest limits

* **The list of airports is Oracle's own,** written down from general knowledge and not taken from an
  airline or an authority. It can miss one, and it will not notice when an airport closes.
* **Oracle doesn't know which terminal your flight leaves from.** The airline does.
* **The nearest gas station is the nearest on the map,** in a straight line, and may be closed.
* **By car, the way around the water** is only known when it is nearly as quick as the ferry.
* **Oracle doesn't know when a ferry sails or what it costs.**
* **A name can still mean another place than you think.** The town, the state or the country behind it
  settles it: "Naples, Florida".

## How it was tried

* **On a real Windows PC, on December 21, 2026,** Oracle 3.5.1 (which 3.6.0 contains) looked
  everything up from the real services: 118 names and postal codes and 22 whole questions.
* **On the same PC, on December 22,** an earlier build of this version did it once more, with 139 names
  and 19 whole questions. That showed new mistakes: the drive that began in Portugal, a route that
  stopped short of the Statue of Liberty without a word, "Augusta" in Germany, "O'Hare" as a
  neighborhood. They are fixed here.
* **Those last fixes were tested with the recorded answers, not live.** The airports, their terminals
  and the way to the nearest shop are new since that check and were only tested against stand-ins. Two
  parts were checked for real, from a cloud computer: how the open map names the terminals of 40
  airports, and that the route service, given the point of a terminal, leads to its door (at O'Hare,
  Midway and Denver).
* **All 750 airports were asked for in every way we could think of:** their terminals in some 30 ways
  each ("the Delta terminal at LaGuardia"), and their names with an address behind them. None of
  these 172,000 phrases led to another airport, but for the codes MAO and GOA, which Oracle takes for
  the towns Maó and Goa. Another 33,000 questions went through the whole lookup, up to the point on
  the map, with the same result.
* **"Richmond, CA" and its like:** 91 American towns share their name and their two letters with a town
  abroad. Oracle 3.6.0 went abroad for 39 of them, this version for none when asked in the United
  States.
* **No recorded name got worse:** 287 names and codes, asked from 32 cities around the world.
* **For towns that share a name,** the public list that the lookup is based on (GeoNames) stood in for
  it, with 400 questions like "Columbus, asked in Cincinnati". Oracle 3.6.0 takes the wrong town in 67
  of them, this version in 3. What is right was decided by hand, so take it as a measure and not
  as a promise.
* **Walks and bike rides were tried with the real Transitous** in Chicago, Amsterdam and New York, from
  a cloud computer.
* **The setup fix was tried in a test browser,** with a model that shows up late, and not on a PC where
  somebody got stuck.
* **Damaged answers and nonsense words were tried too,** in more than 700,000 questions made up at
  random. The two faults they showed are fixed.
* **What the Windows app needs** was tested with Oracle's own tests, not together with the app.
* **Not tried on a Mac.**

# What came in 3.6.0

**Ask for a bus or train route and get one. And if you want, Oracle can use your Gmail, Google
Calendar and Google Drive, asking you before it sends or changes anything.**

## Public transit

* **"What's the best public transit route to…?"** now has an answer: up to four connections, with
  when to leave, the walk to the stop, the line and its direction, where to change, and
  when you arrive.
* **For a time you name:** "leaving tomorrow at 9", "arriving by 5:30 pm".
* **Nothing to set up.** No account and no key. The timetables come from the transit agencies
  through [Transitous](https://transitous.org), a free service run by volunteers.

## Gmail, Google Calendar and Google Drive (optional)

Sign in once under **Settings → Tools → Google**, on the computer that keeps your chats. Then ask in
any ordinary chat:

* **Gmail:** find and read mail and attachments; write, reply, forward and save drafts; archive,
  label, or move to the trash.
* **Calendar:** see what is on; add, move and delete events; answer invitations.
* **Drive:** find and read files (Google Docs, Sheets and Slides, PDF, Word and more); save a new
  document, sheet or text file.
* **It asks every time.** Before anything is sent, saved, changed or deleted, the chat shows
  exactly what, with **Allow** and **Don't allow**. There is no "always allow". No answer means no.
* **Between you and Google only.** You make the key file for this at Google yourself (free, about ten
  minutes, [step by step](https://github.com/ExNihilo34/Oracle/blob/main/docs/GOOGLE.md)). There is no server of
  Oracle's in between. The sign-in is kept on that computer, and **Sign out** ends it.

## Google Maps key (optional)

With a key of your own, places come with Google's ratings, prices and today's opening hours, and
driving times know the traffic. Google wants a payment card on file for this. Oracle counts its
requests and stops each month before the free amount is used up (900 place searches, 4,500
routes); then the free map services take over again.

## Honest limits

* **It needs a model that can use tools, and a context size of 16K or more** for Google and for
  directions.
* **Transit is only as good as the published timetables.** Not every city is covered, there are no
  fares, and flights are not included.
* **Oracle can't** edit Google Docs, Sheets or Slides that you made yourself, or share, move or
  delete files in Drive.
* **Google shows a warning** when you sign in ("Google hasn't verified this app"). The app is your own;
  the guide says what to press.
* **Small models make mistakes.** Read a mail before you press **Allow**.
* **iPhone app:** build it again from Xcode to see a long mail in full before you allow it. The
  **Android app** has no Allow button; use Oracle in the phone's browser there.

## How it was tried

* **Public transit against the real service:** twelve trips in Chicago, New York, San Francisco,
  Boston, Atlanta, London, Berlin and Paris, on December 21, 2026 (Pacific Time). Ten gave usable
  connections, some with live delays. New York to JFK airport gave none (the airport train is missing from the
  timetables; the subway to its station is there), and a trip through the Nevada desert rightly gave none.
  This ran on a cloud computer, not on a home machine.
* **Google was not tried with a real account or key.** Signing in, all ten Gmail, Calendar and Drive
  tools and Google Maps were tested against stand-ins that answer the way Google's documentation
  says. Your first sign-in is the first real one, so start with something harmless, such as
  "what's on my calendar tomorrow?".
* **The Settings page and the Allow buttons** were tried in a real browser at desktop and phone size.
  The iPhone app was built, but not run on a phone.

# What came in 3.5.1

**Ask about a place by the name you use for it, and Oracle finds the right one: Central Park,
Yosemite, the White House, LA, Bali.**

The live lookups that came with Oracle 3.4 were checked again on a real PC, this time with the
names people really use. Many led to the wrong end of the world: "LA" was a village in Cambodia,
"Vegas" one in Peru, and "Central Park" a hamlet in Washington State. This release fixes what
that check found. There is nothing to set up: ask as before.

## Places

* **A famous name means the famous place.** "Weather in Central Park" is New York's, "Yosemite"
  is the national park, "Hollywood" is in Los Angeles, "Wimbledon" in London, and "Bali" and
  "Bermuda" are the islands. Before, a small town of the same name could win, even on another
  continent.
* **Nicknames and short names work:** LA, SF, DC, Vegas, NOLA, Rio, KL, the Bay Area, the Twin
  Cities, and the former names Bombay and Saigon.
* **What is near you still comes first.** For somebody in Chicago, "Hyde Park", "Grant Park" and
  "Union Station" are Chicago's. To mean another one, add the town, the state or the country:
  "Hyde Park, London".
* **ZIP codes of the US territories are found:** Puerto Rico, the U.S. Virgin Islands, Guam, the
  Northern Mariana Islands and American Samoa.
* **A mistyped ZIP code is noticed.** When your country has no such code but another country
  does, the lookup now says so ("There is no postal code 12346 in the user's own country. This
  is 12346 in Ukraine"). Before, it passed that town off as the one you meant.
* **Exact names first.** When you look for a place by its name, the ones called exactly that
  come before those that only have the words in their name.
* **Lands are called by their names:** "Oranjestad, Aruba" and "Hamilton, Bermuda", where the
  reply used to say "AW" and "BM".

## News

* **"What's the news?" has a second source that works.** Google News turns programs away now and
  then. Bing News was meant to step in, but answered this very question with a web page that
  Oracle couldn't read. Now it can.

## What leaves your computer: one thing more, one thing less

* **More: Wikipedia is asked too.** For a name by itself that is no big town ("Central Park"),
  Oracle also asks Wikipedia what it stands for. Wikipedia gets the name and never where you
  are.
* **Less: OpenStreetMap gets a rougher idea of where you are.** So that what is near you comes
  first, its search is told an area about 300 km (190 miles) wide around you. Until now your
  exact place was the middle of that area, and the notes and the guide of 3.4 didn't mention
  it. Now the middle is rounded to about 10 km (6 miles), and the guide says so.
* The table in the notes of 3.4 further down is brought up to date.

## How it was tried

* **On a real Windows PC, on December 21, 2026,** Oracle 3.4 looked things up from the real
  services (30 lookups, 493 requests), and a second round of 215 requests recorded what each
  service says about names like the ones above.
* **The fixes were tested with those recorded answers, not live.** Played back to the new code,
  about 50 of 181 names and postal codes lead to a better place than before. The finished 3.5.1
  has not asked the live services itself yet, and a few of its questions (the nicknames, for
  example) were not among the recorded ones.
* **Damaged answers were tried too.** The recorded answers were broken at random, and all eight
  lookups had to cope with tens of thousands of them. The few things that could trip one up,
  such as half an emoji or a number hundreds of digits long, are fixed.
* **Not tried on a Mac.**

# What came in 3.5.0

**Your machines work as a team: a reply goes to whichever machine is free, and one shared folder
is on all of them.**

## Share the work

Until now every reply used the model you picked, on the machine it is on. When two replies were
wanted at once (a question from your phone while a thread is working, say), the second one took
turns with the first on that machine, even when your other machines sat idle.

* **When the chat's machine is busy, a free one writes the reply.** Before each reply starts,
  Oracle checks how busy each of your machines is and which models it has loaded. If the
  chat's machine is already writing something and another machine is doing nothing, that
  machine writes the reply.
* **Three choices,** in **Settings → Machines → Share the work → When a machine is busy**:
  * **Same model only** (the default): only another machine's copy of the very same model (the
    same name and the same size, for example both machines downloaded Gemma 4 12B Q4_K_M). The
    answer is just as good, only sooner.
  * **Any free machine**: also a different model that is loaded on a free machine, the same
    model first, then the biggest.
  * **Off**: every reply waits its turn, as before.
* **You always see it.** A reply that moved says so in a line under it ("Mac mini was busy, so
  MacBook Air wrote this reply with its copy of Gemma 4 12B"), and the reply's model name is the
  one that wrote it.
* **It never makes things worse.** Only models that are loaded already are used: Oracle never
  loads a model on another machine for this (that can take minutes and push out a model someone
  is using there), and a machine whose state can't be read in a few seconds is left alone.
  Council replies and screen control stay on the chat's model.

## One shared folder on every machine

* **"Oracle Shared" in your home folder, on each machine,** kept in step with the copy on your
  home machine (the one whose chats the others show, Oracle 3.0). Put a file in it on the PC,
  and a few seconds later it is on the Mac mini and the MacBook Air. Change or delete it
  anywhere, and the others follow. **Copy now** in Settings does it at once.
* **The model can use it.** On the home machine the folder is one of the model's work folders,
  "Shared", with "Read and edit". Switch it on in a chat with **+ → Shared**, like any work
  folder: a reply can read the files, and write new ones that then appear on your other
  machines. It asks before changing or deleting a file, as usual.
* **Nothing is lost.** A file changed on two machines before they compared is kept twice:
  the home's version under its name, and the other as "plan (conflict, Gaming PC 2026-12-21
  10.15).md" next to it. A file that a sync deletes or replaces is moved to Oracle's own trash
  first and kept for 30 days.
* **Switch it on on each machine:** **Settings → Machines → Share the work → Shared folder**, on
  the home and on every machine that should have a copy. **Change…** puts it somewhere else.

## The Monitor shows the team

The **Monitor** has two new parts at the top:

* **Jobs:** every reply being written right now, on every machine: the chat, the model, which
  machine it runs on and for how long, and when it moved to a free machine.
* **Shared folder:** how many files, and whether this machine's copy is in step (on the home:
  which machines copied it lately).

## Honest limits

* **Only loaded models are shared.** For "Same model only" the other machine needs the same
  model downloaded and loaded. If it is unloaded (Unload after idle), it isn't used.
* **Replies are still written on the home** (with one set of chats on every machine). Sharing
  the work changes which machine's model writes the text; the steps of a reply (web search,
  files, live lookups) run on the home as before.
* **The shared folder is copied, not streamed.** Each machine compares its copy with the home's
  every 10 seconds, and copies whole files. A huge file takes as long as your network needs.
  Hidden and temporary files, links, and files over 4 GB stay where they are; at most 10,000
  files are shared.
* **A machine that shows its own chats** keeps the folder to itself (it says so in Settings):
  the copies follow the home machine.
* **The iPhone and Android apps** don't show the new Monitor parts or switches yet; Oracle in
  the phone's browser does.
* **Not tried on your machines yet.** The tests run two real Oracles (the home and one other)
  on one computer, with real files and the real gateways; three or more real machines haven't
  been tried.

# What came in 3.4.0

**Oracle looks things up live, like the Claude app: the weather, places near you, the news,
directions, money, sports scores and the time anywhere. And its web search works again.**

Until now a local model could only answer "what's the weather?" by searching the web, and the
two search services Oracle used had started turning it away, so the model got Wikipedia pages
and had to say it couldn't tell. Oracle 3.4 asks the services that publish the facts and hands
the model the numbers.

## Live information

* **Just ask, in any ordinary chat.** There is no switch per chat. The model can look up:
  * **the weather** now and for up to ten days, with official US weather warnings and air
    quality ("do I need an umbrella tomorrow?");
  * **places** near you or anywhere: a café, a pharmacy, a shop by name, the nearest first,
    with the address, how far it is, and opening hours, phone and website when the map has them;
  * **directions** by car, on foot or by bike: distance, time and the turns, with a ferry on
    the way named;
  * **the date and time** anywhere in the world;
  * **money**: an amount in another currency (bitcoin and other cryptocurrencies included), and
    the price of a share, fund, index, commodity or cryptocurrency;
  * **sports**: scores, schedules and standings of a league or a team;
  * **the news**: the newest headlines about a topic, or the top stories.
* **You see every lookup.** Each one is a step in the reply with its own icon ("Checked the
  weather · Chicago"), and the reply cites where its numbers came from with numbered sources
  you can open.
* **It says so when it couldn't look.** When a service doesn't answer, the reply's summary reads
  "Couldn't check the weather" and a quiet line under the reply says that the answer comes from
  what the model already knows. The model is told that any number given without the lookup
  would be a guess.
* **Your units.** Degrees Fahrenheit and miles in the United States, Celsius and kilometers
  elsewhere, or choose in **Settings → Tools → Live information → Units**.
* **What it needs.** A model that can use tools, with a context size of 12K or more. Under 16K
  the model gets the four lookups asked for most (weather, places, news, time). Project chats,
  threads, Council seats and screen control don't use it.
* **On by default.** **Settings → Tools → Live information** switches all of it off.

## Your location

"Near me" and "here" need Oracle to know where you are. **Settings → Tools → Live information →
Your location** has three choices:

* **Find it automatically** (the default). Oracle asks a public service which town your internet
  connection is in. That is approximate: usually your town, sometimes the next one, and wrong
  behind a VPN. When the answer doesn't fit your computer's clock (a different time zone),
  Oracle doesn't use it and says so.
* **I'll type it.** A city, an address or a postal code. An address is the exact choice, and
  the best one for "near me".
* **Don't use my location.** The model then asks for a place when it needs one.

Whatever you choose, a place you name in your message always wins.

* **A ZIP or postal code is a point of its own,** inside its area, not the middle of the town
  it belongs to (in a big city those can be 10 miles apart).
* **A whole state is answered by its largest city, and the reply says so.** "Weather in
  Florida" has no single answer, so Oracle gives Jacksonville's and tells you to name a town
  for another part. The same goes for Canadian provinces, Australian states and the nations
  of the United Kingdom.
* **A whole country is answered by its capital, and the reply says so.** "Weather in Japan" is
  Tokyo's. Oracle knows the capitals of 235 countries and territories; where a capital is
  disputed it names none and answers for a point in the middle of the country, and says that.
* **A famous sight wins over a small far-away town of the same name.** "Central Park" is the
  park in New York, not a hamlet in Washington State (3.4 still got this one and many others
  wrong; 3.5.1 finds them); a town near you still wins over a far one. Add the state or
  country ("Paris, Texas") to pick another.

One location serves every device. Oracle runs on your computer, so "here" is where that computer
is, also when you write from your phone somewhere else. The phone's Settings page says so, and
the model is told when a message came from another device, so say where you are when you are
out. Your phone's GPS is not used.

If your machines share one set of chats (Settings → Machines), the chats run on the home
machine, so they use the home machine's location and its live-information settings. Change them
there.

## Web search works again, and Oracle says who it is

* **What went wrong.** DuckDuckGo and Mojeek, the two search services Oracle used, turn away
  programs that search for you, which left only Wikipedia. Tried from a home connection in
  December 2026, both refused every time.
* **Startpage first.** Startpage answered every time in the same trial, so Oracle asks it
  first. DuckDuckGo's two pages and Mojeek stay in the list behind it, for the day one of
  them answers again; a service that refuses is left alone for half an hour.
* **Oracle always says that it is Oracle.** Earlier versions asked DuckDuckGo and Mojeek the
  way a browser does. It didn't help, and Oracle shouldn't pretend, so 3.4 stops doing it:
  every service, the search pages included, is asked under Oracle's own name.
* When no search page answers, Oracle falls back to **Bing News headlines and Wikipedia**, and
  says so: a quiet line under the reply reads that web search was limited this time. Before, a
  reply built on Wikipedia alone looked like any other.
* **Settings → Tools → Test search** shows which services work from your connection.
  DuckDuckGo and Mojeek reading "resting" is normal; Startpage reading "working" is what
  counts. If you search a lot, a SearXNG of your own (its address goes in Settings → Tools) is
  asked before all of them and is the dependable choice.
* Web search is still switched on per chat (**+ → Web search**), or for every new chat with
  **Settings → Tools → On in new chats**. That setting is unchanged by this update. With it on,
  a model can also search for whatever the live lookups don't cover.

## What leaves your computer, said plainly

Your chats stay on your computer, as before. A lookup sends only what it needs, straight from
your computer to a free public service, with no account and no key. Each service also sees your
internet address, as any website does when you browse. None of it is written to Oracle's log.

| When the model… | …this is sent | …to |
| --- | --- | --- |
| checks the weather | a point on the map rounded to about a kilometer | Open-Meteo; in the United States also the National Weather Service (warnings) |
| needs to find a place you named | the words of the place ("Chicago", an address); so that what is near you comes first, OpenStreetMap's search also gets a wide area around your place, rounded to about 10 km, and Photon your place rounded to about a kilometer | Open-Meteo's place search, OpenStreetMap's search (Nominatim), Photon; for a name by itself that is no big town also Wikipedia, which gets the name and nothing else |
| needs to find a ZIP or postal code | the code and the two letters of your country, or of the US territory the code belongs to | Open-Meteo's place search and OpenStreetMap's search; Zippopotam when the map doesn't know the code or puts it in another town, and to confirm a US code only the map lists |
| looks for places nearby | what to look for (a kind of place or a name) and a point rounded to about 100 meters | OpenStreetMap's search (Nominatim), Photon |
| gets directions | the start and the end as exact points | OSRM (OpenStreetMap's routing service) |
| converts money or looks up a price | currency codes, a ticker symbol or a name ("apple") | Frankfurter, ExchangeRate-API, Coinbase, CoinGecko, Yahoo Finance |
| checks scores | the league or the team | ESPN |
| reads the news | the topic's words | Bing News, Google News |
| searches the web (when switched on) | the search words, and the addresses of pages it opens | your own SearXNG if you set one, Parallel, Exa or Tavily (can be switched off), Startpage, DuckDuckGo, Mojeek; last resort Bing News and Wikipedia |
| Oracle finds your location automatically | nothing but the request itself (the service reads your internet address) | ipwho.is, or when it doesn't answer GeoJS, ipapi.is, ifconfig.co, ipinfo.io |

* **Switch it off:** live information as a whole with **Settings → Tools → Live information**;
  only the automatic location with **Your location → Don't use my location** (or type a place);
  web search with **Settings → Tools → Web search**.
* Every service is asked under Oracle's own name (`OracleLocalAI`, with a link to this
  repository). Oracle never poses as a browser.
* The two news services offer their feeds for personal use. Oracle asks them only when you ask
  for news, at most 90 times an hour each.
* Oracle keeps manners with every service: a pause between requests, a limit per hour, and a
  rest of 15 to 30 minutes when a service turns it away.

## Honest limits

* **A small model decides when to look.** Larger models use the lookups more reliably. If a
  model answers from memory, say "look it up" or name the thing ("check the weather").
* **The map is OpenStreetMap,** made by volunteers: no ratings or reviews, and opening hours
  can be missing or out of date. Distances to places are straight lines, and places are looked
  for up to about 30 miles (50 kilometers) around. When there is no place of a kind that close,
  Oracle looks up to about 93 miles (150 kilometers) out and says how far the nearest ones are.
* **Directions know nothing about traffic,** closed roads or public transport. On foot in a
  big city, many paths on the map have no name: Oracle then gives the distance, the time, the
  named streets and the direction, and says that the rest is unnamed paths.
* **Share prices can be up to 15 minutes behind.** Exchange rates are reference rates; a bank
  or card adds its margin.
* **Free services come and go.** Each kind of lookup has a second service behind the first
  where one exists, and Oracle says plainly when none answered. News sections, for example,
  come from Google News, and from Bing News when Google News turns Oracle away.
* **The Android app** shows the new lookups as plain steps, without their own icons yet.

## How it was tried

* **On a real Windows PC, against the real services,** twice in December 2026. Oracle's own
  lookup code answered 269 questions of all eight kinds with 801 requests, and was asked for
  21 postal codes and 74 states, provinces and nations besides. In the second run every one of
  the 523 requests went out under Oracle's own name, and Startpage answered all 16 searches.
  What those answers showed is fixed in this release: the point of a ZIP code, the states, the
  famous sights, the news sections, the places far away.
* **A third run on December 21, with the published code,** made 30 lookups with 493 requests.
  Countries were answered by their capitals, the news sections were read, and made-up ZIP
  codes were turned down. Famous names, nicknames and "what's the news?" often went wrong:
  Oracle 3.5.1 fixes those.
* **The table of capitals** was compared with the list GeoNames publishes: 227 of 235 names
  are the same, the other eight were looked at one by one, and a capital that moved in 2026
  was corrected.
* **Not tried on a Mac.** The iPhone app's part was compiled, not run on a phone.

# What came in 3.3.0

**Oracle can work on your other machines: in their folders, and on their screens.**

Until now a chat could only read and change files on the machine that keeps your chats, and only
use that machine's own screen. Now a chat can reach the other machines you paired on the Machines
page, the way the Claude app works on a computer you are not sitting at.

## Folders on another machine

* **Share folders from the machine they are on.** On that machine: Settings → Machines → **Let my
  other machines work on this one** → switch on **Work in these folders** and add the folders
  (read only, or read and edit). Nothing is shared until you do this there; it can't be switched
  on from a phone or from another machine.
* **Use them in any chat.** They appear in the + menu as "Notes on Gaming PC". Oracle can list,
  search, open and (where you allowed it) create, change, move and delete files there.
* **Same safety as before.** Oracle asks in the chat before it changes or deletes a file, shows
  what changes, and every change can be undone for 7 days. The other machine itself checks every
  request against its own folder list, and keeps the old versions for Undo.
* A file can't be moved from one computer to another in one step: Oracle opens it on one and
  writes it on the other, and says so.

## The screen of another machine

* **Share the screen from the machine itself.** Same place: switch on **Use this screen**.
  Screen control must be on there and **Check this machine** must have passed there.
* **Switch it on in a chat.** + menu → **Screen of Gaming PC**. Any of your devices can do this,
  also a phone in the browser.
* **You approve every action in the chat.** Each click, key press and typed text is shown with
  **Allow** and **Skip** buttons in the chat, wherever you are. The bar on the other machine's
  own screen still works too, and Esc there still stops everything at once.
* The machine being controlled shows its bar the whole time and says which machine is using it.
  One run at a time; if the machine that started a run goes quiet for over a minute, the run ends.

## Setting it up

The machine that keeps your chats (your "home", for example the Mac mini) reaches the others. So:

1. On the machine you want to work on: Settings → Machines → **Let my other machines use this
   one** on, then make a pairing code.
2. On the home machine: Settings → Machines → add that machine with the code (skip this if it is
   already listed there).
3. On the machine you want to work on: switch on **Work in these folders** and/or **Use this
   screen**.
4. For screens: the model must have passed **Test this model** (Settings → Tools → Screen control)
   on the home machine, as for screen control before.

Every machine involved needs Oracle 3.3.

## Honest limits

* **Approving in the chat is a real change.** Until now an action on a screen could only be
  allowed with a key on that computer itself. For another machine's screen, any device paired
  with your Oracle can press Allow. That is what makes it usable from elsewhere, and it is why
  the switch is off until you turn it on at that machine.
* **Screenshots travel.** The pictures of a run on another machine's screen are kept with the
  chat on the home machine and can be seen on your other devices (pictures of a machine's own
  screen still never leave it). Typed text of such a run is shown in the chat as well.
* **The iPhone and Android apps** don't show the new switches or the Allow and Skip buttons for
  screens yet. Use Oracle in the phone's browser for those. Folder questions work in the apps.
* **Projects** can only link folders of the home machine. Folders on other machines are
  switched on per chat.
* A model that controls a screen over the network is slower than on its own machine: every
  step sends a screenshot across.
* This was tested with Oracle's own tests (two Oracles in one process, a real encrypted link,
  real files, a stand-in for the screen). It has not yet run on your real machines.

# What came in 3.1.1

**Oracle says when your model is unloaded, and models in a moved folder work again.**

* **The message box says when the model isn't loaded.** A line under it reads "Model unloaded ·
  loads when you send" with a **Load now** button, or "unloaded while idle" when llama.cpp freed
  the memory because the model wasn't used for a while. It also says when llama.cpp is starting,
  or has stopped (with **See why**). The model button shows a hollow dot meanwhile.
* **Model folders that are links work after an update.** If you moved models to another drive and
  left a folder link (a junction) behind, llama.cpp couldn't open it after Oracle had updated
  itself, and Oracle then listed no models at all. The cause was a Windows protection that the
  installer turned on and passed on to Oracle and llama.cpp. The installer no longer does that.
  If you updated from an earlier version, quit Oracle once (its icon next to the clock → Quit)
  and open it again.
* **Plain words instead of "exit code 1".** When Windows blocks such a link, Oracle names the
  folder and says how to fix it. Settings → Models and the model picker say "llama.cpp isn't
  running" instead of "No models yet", and that nothing was deleted.
* **No more stale copies of moved models.** A downloaded model whose files are gone (moved or
  deleted by hand) is no longer kept in llama.cpp's list, where loading it would have quietly
  downloaded it all again.
* **"Can't reach Oracle" no longer blames your PC on a Mac.** The screen now says to check the
  computer that runs Oracle (your PC or Mac).
* **Chats on every machine:** "Shown now on" (Settings → Machines) now lists only the machines
  that really show this machine's chats, not every machine that uses its memory or models. A
  machine that shows another one's chats lists that machine's models under its name, and its
  own under "This PC" or "This Mac" (before, the two were the wrong way round). Update both
  machines for these.
* **Honest limits.** The link fix was found on a real PC, but the installer change and the
  new message box were tested with Oracle's own tests only, not on your machines yet.

# What came in 3.1.0

* **Smart split.** A model too big for one machine now uses this machine first, then your other
  machines' graphics memory, and a PC's ordinary memory only for what is still left. A machine
  on a cable is used before one on Wi-Fi. **Settings → Models → a model → Where it runs** names
  the machines it uses. On by default; **Settings → Machines → Use my other machines sparingly**
  goes back to how 3.0 spread a model.
* **Connection check.** **Settings → Machines** shows how quick the connection to each machine
  is, and says when one looks like Wi-Fi.

**Download**
* `Oracle-Setup-v3.13.0.exe`: the Windows installer (recommended). Oracle isn't signed with a
  paid certificate, so you may see two warnings. If your browser says the file "isn't commonly
  downloaded", open its list of downloads, click **…** next to the file and choose **Keep**
  (Microsoft Edge: then **Show more → Keep anyway**). If Windows shows "Windows protected your
  PC" when you open it, click **More info → Run anyway**.
* `Oracle-v3.13.0-portable.zip`: Windows without an installer; unzip anywhere and run
  `Oracle.exe`. The portable copy tells you about new versions but doesn't install them:
  download the new zip when it says so.
* `Oracle-v3.13.0-macOS.dmg`: the Mac app (Apple silicon, macOS 13 or newer). Drag Oracle to
  Applications (replace the old one). It isn't notarized by Apple (that needs a paid developer
  account), so the first time macOS may say it "could not verify" Oracle: click **Done**, then
  **System Settings → Privacy & Security → Open Anyway**. Step by step: the
  [Mac guide](https://github.com/ExNihilo34/Oracle/blob/main/docs/SETUP-MAC.md).
* `Oracle-v3.13.0-macOS.zip`: the same Mac app, which Oracle on a Mac uses to update itself.
* `SHA256SUMS.txt`: checksums, to confirm the downloads arrived intact.

Already have Oracle 2.1.1 or later on your PC? It installs this update by itself (**Settings →
About → Updates** shows it). A Mac that has 2.9.0 needs a newer version installed by hand once,
because 2.9.0 closes before it can update itself. Your chats, projects, models, settings and
paired devices are kept. The native iPhone app works with this version as it is; build it again
from Xcode to get the new logo and the buttons for screen control questions.
