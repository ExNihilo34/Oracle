# Using your computers together

Oracle can join your computers, Windows PCs and Macs mixed, small or large:

* **Use the models on another machine** as if they were on this one. That machine does the
  work, your chats stay here, and the model on this machine stays loaded meanwhile: several
  models run at once, one on each machine.
* **Add up their memory.** A model that is too big for any one of them runs across them,
  and you chat with it from one machine as usual.


## How it works, in one minute

* The machine you chat on **uses** the others. Every other machine **lends** itself.
* A model is made of layers. When it doesn't fit on the machine you chat on, llama.cpp (the
  engine inside Oracle) puts some layers on other machines. Each message then flows through
  the machines in turn, like a relay race: more machines hold a bigger model, they don't make
  it faster.
* **Only what the model needs (Oracle 3.1).** The machine you chat on comes first. Of the
  others, a model gets the graphics memory first (one machine if one is enough, and a machine
  on a quick connection before one on Wi-Fi), and a PC's ordinary memory, the slowest place
  there is, only for what is still left. Settings → Machines → **Use my other machines
  sparingly** switches this off (then a model spreads over everything that is lent, as before
  3.1). A model's settings show which machines it uses under **Where it runs**.
* The model file stays on the machine you chat on. It sends each machine its part the first
  time, and every machine keeps its parts for next time ("Model parts kept here").

## What you need

* Oracle on every machine (Windows 10/11 PC, or a Mac with Apple silicon), the same
  version on all of them.
* All machines on the same home network. **A network cable is much faster than Wi-Fi.**
  Oracle measures the connection to each machine (Settings → Machines shows "Quick connection"
  or "Slow connection … looks like Wi-Fi" under its name) and a model that runs over a slow
  one says so.
* llama.cpp installed on the machine you chat on (Settings → llama.cpp). The other machines get
  the matching llama.cpp by themselves.
* The lending machines awake. While a machine lends itself and is plugged in, Oracle keeps it
  from going to sleep by itself (Settings → Remote access → **Keep this PC awake**, on unless
  you switch it off). A machine you put to sleep can't be reached until it wakes up.

## Setting it up

**On each machine that will lend itself:**

1. Open Oracle, then **Settings → Machines**.
2. Switch on **Let my other machines use this one**.
   * On Windows, a firewall window may ask whether Oracle may use the network: tick
     **Private networks** and press **Allow**.
   * On a Mac, allow incoming connections if asked, and allow **Local Network** access
     (System Settings → Privacy & Security → Local Network).
3. Press **Show pairing code**. A six-digit code appears for 10 minutes.

**On the machine you chat on:**

4. Open **Settings → Machines** and press **Add a machine**. The lending machine appears under
   **Found on your network** (if it doesn't, type its address, for example `192.168.1.20` or
   `mac-mini.local`).
5. Pick it, type the code it shows, and press **Pair**.
6. The page now shows the memory of all your machines together, and the other machine's
   models are in your model list under its name (see below). The model picker marks the
   models that need several machines ("Across your machines").

That's all. A model that wouldn't run well on this machine alone now runs across them by
itself. To choose for one model, open **Settings → Models**, pick the model, and set
**Where it runs**:

| Choice | What it does |
|---|---|
| Auto | Across your machines only when it wouldn't run well on this machine alone. |
| This machine | Always on this machine alone, even when it doesn't fit well. |
| All machines | Always across your machines that are ready. |

## Use the models on another machine

Every model a machine that lends itself has is in your model list too, in a group with that
machine's name (in the model picker and in **Settings → Models**). Pick one, and that machine
does the work while your chats stay on this one. This machine's own model stays loaded, so
switching back is instant.

* **Several models at once.** Each machine runs its own model. In a Council, members whose
  models are on different machines answer at the same time when **Run seats at the same
  time** is on (Settings → Council).
* **Set them up over there.** A model is downloaded, deleted and loaded (context size, GPU
  layers, thinking) on its own machine. Here you choose its sampling settings and its system
  prompt.
* **What runs there stays there.** Oracle only unloads a model on another machine that it
  loaded there itself: a model that machine is using for its own chats stays.
* **Look, don't touch.** A machine using the models of another can list, load, unload and
  chat with them, nothing else: it can't download, delete or change anything there.
* llama.cpp must be running on the other machine (it is whenever Oracle runs there).

**Both ways at once.** To chat on your PC with the Mac's models *and* let the Mac borrow the
PC's memory for a model too big for it alone, pair twice: once with the Mac lending itself and
the PC adding it, once the other way round. The PC then sees the Mac's models, and a big model
the Mac spreads over both machines is in that list too: the Mac runs it, with part of it on
the PC. (The PC's own model needs memory there as well: unload it first if the big one
doesn't start.)

## Which machine to chat on

Where you chat doesn't change the speed: what counts is the machine that runs the model.
Oracle keeps your chats, projects and memory on the machine it runs on, and its folder
access and screen control work on that machine. Since Oracle 3.0 your machines can share one
set of chats instead (below).

For a model spread across machines, the machine that runs it should be the one with the most
memory for models, so the fewest layers travel over the network. A Mac can use about three quarters of its memory for models; a PC counts its graphics
card (or, without one, part of its memory).

A PC with an NVIDIA graphics card can also lend its regular memory: switch on
**Lend this computer's memory too** on that PC. Much bigger models fit, but answers come more
slowly. Best when nobody needs that computer for other work.

**Example.** A Mac mini with 64 GB, a PC with an 8 GB graphics card and 32 GB of memory, and a
MacBook Air with 24 GB. Chat on the Mac mini, which offers about 48 GB. The PC lends its 8 GB
graphics card, the MacBook Air about 18 GB: about 74 GB together, enough for GPT-OSS 120B
(about 65 GB). With "Lend this computer's memory too" on the PC (about 22 GB more), Qwen 3.5
122B-A10B (about 77 GB) fits as well.

## One set of chats on every machine (Oracle 3.0)

Pick the machine that is on most of the time as the **home** of your chats, for example the
Mac mini. On each other machine: **Settings → Machines → Your chats on every machine → Show the
chats of** → that machine. Every machine, and every phone connected to any of them, then shows
the same chats and projects as they happen, and replies are written on the home with the models
it can use.

* The chats and projects already on a machine move to the home the first time (a copy stays).
  Memory stays on each machine, and what it learns is added to the home's notes.
* While the home can't be reached, a machine shows its own chats again; new ones move home
  when it's back.
* On the home, "Let my other machines use this one" must be on, and "Share this machine's
  chats" (on by default). Every machine needs Oracle 3.0 or newer.
* Settings stay per machine: the ones used for a reply (personality, web search…) are the
  home's. Screen control uses the screen of the machine you write from, once that machine allows it
  ("Use this screen" under "Let my other machines work on this one").

How it works inside: [dev/SYNC.md](dev/SYNC.md).

## Work on another machine: its folders and its screen (Oracle 3.3)

A chat can read and change files in folders on another of your machines, and use that machine's
mouse and keyboard, with you approving in the chat.

The machine that writes the replies reaches the others. That is the machine you chat on, or,
when your machines show one machine's chats (the section above), that **home** machine. The
machine you want to work on must be listed on the home's Machines page (it lends itself to the
home), and it decides for itself what it shares:

1. On the machine you want to work on: **Settings → Machines → Let my other machines use this
   one**, then pair it with the home machine if it isn't yet (make a code there, type it on the
   home).
2. On that same machine: **Let my other machines work on this one** → **Work in these folders**
   (add folders: read only, or read and edit) and, if you want, **Use this screen**. Both are off
   until you switch them on, and only the machine itself can switch them.
3. In a chat, open the **+** menu. The folders appear as "Notes on Gaming PC"; the screen as
   **Screen of Gaming PC**.

* **Files.** Oracle asks in the chat before it changes or deletes a file and shows the change, unless you chose Auto or Bypass under **+ → Permissions**.
  Undo works for 7 days; the old versions are kept on the machine the file is on. A file is not
  moved between two computers in one step.
* **Screen.** Every action is shown in the chat with **Allow** and **Skip**. The bar on that
  machine's own screen answers too, and **Esc** there stops the run. The model needs to have
  passed "Test this model" on the home machine, and that machine "Check this machine".
* **Different from a machine's own screen:** there, only a key on the computer itself allows an
  action. For another machine's screen, any of your paired devices can allow it from the chat,
  and the screenshots are kept with the chat on the home machine.
* **Commands (Oracle 3.12).** "Run commands here" lists your paired machines, and only those you switch on
  may run commands on this one: none until you choose. "Run programs and commands" (Settings → Tools) must be on
  here too, but not on the machine that keeps the chats. The chat's Permissions (Ask, Auto or Bypass) decide
  whether it asks. Trading, money and what is on either machine's "Always ask about" list are always asked about.
  Every step names the computer it ran on. When that computer is off, the chat and its **+** menu say so. Any of
  your devices that can write in a chat on the machine you chose can have commands run this way.
* The phone apps don't have these switches or the Allow button for screens yet; use the browser.

How it works inside: [dev/REACH.md](dev/REACH.md).

## Your machines as a team: sharing the work and one shared folder (Oracle 3.5)

**Share the work.** When the machine a chat's model is on is already writing a reply, a free
machine can write the next one. **Settings → Machines → Share the work → When a machine is busy**:

* **Same model only** (the default): only another machine's copy of the same model, loaded
  there. Download the same model on two machines (same name and size) and keep it loaded on
  both to use this.
* **Any free machine**: also a different model loaded on a free machine (the same model first,
  then the biggest).
* **Off**: every reply waits its turn.

A reply that moved says so under it. Only models that are loaded already are used, and a
machine that is doing anything at all counts as busy. Council replies and screen control stay
on the chat's model.

**Agents (Oracle 3.13).** Programs that use Oracle with an API key can be answered by another machine too: a free one
while this one is busy, or any that can when llama.cpp here stops. **Settings → Agents**, on the machine your agents
connect to, has a switch for each, and a choice for each agent:

| Choice | Who may answer |
|---|---|
| Same model only (the default) | Another machine's copy of the same model. |
| Any model | Also a different model that is loaded there, perhaps a weaker one. |
| This machine only | Its requests never leave this machine. |

The model must be loaded on the other machine already, and the request must fit its context size. The page lists the
last requests that moved, not what they said. If the computer your agents connect to is off, they can't reach Oracle.

**Shared folder.** Switch on **Shared folder** in the same place, on the home machine and on
each machine that should have a copy. Each one gets an "Oracle Shared" folder in its home
folder (**Change…** to put it elsewhere), kept in step with the home's copy every 10 seconds,
both ways. On the home the folder is also a work folder, "Shared", that a chat can switch on
in the **+** menu. A file changed on two machines at once is kept twice ("… (conflict,
Gaming PC …)"); anything a sync deletes or replaces goes to Oracle's own trash for 30 days.
Hidden and temporary files, links and files over 4 GB aren't copied. A file that another program has
open is left alone everywhere until it is closed. If you delete the whole folder on one machine, it
comes back; switch **Shared folder** off there instead.

**Monitor.** The Monitor's **Jobs** part lists every reply being written on any machine, and
**Shared folder** says whether this machine's copy is in step.

How it works inside: [dev/CLUSTER.md](dev/CLUSTER.md).

## What to expect

* **Speed.** Across machines, answers come more slowly than on one machine, because every
  word travels over the network. Wi-Fi is much slower than a cable. Models that fit on one
  machine stay there (Auto does that).
* **Best models to spread.** "Mixture of experts" models such as GPT-OSS 120B and Qwen 3.5
  122B-A10B only use a small part of themselves for each word, so they stay reasonably quick.
* **The first time** a big model runs across your machines, sending its parts takes a few
  minutes. After that, each machine has them.
* **One at a time, for memory.** A machine lends its memory to one machine at a time; another
  one sees it as "Busy". Using its models has no such limit.

## Is it safe?

* Only machines you pair with the code may use a machine. The code works once, for
  10 minutes, and five wrong codes close it. Pairing uses a method (SPAKE2) that lets
  nobody listening on the network learn the code or the key it creates.
* Everything the machines send each other is encrypted and signed with the key they agreed
  on when they paired.
* llama.cpp's helper program on a lending machine only listens inside that machine; Oracle
  passes the network traffic to it after checking who is asking.
* You can stop it at any time: switch off "Let my other machines use this one", press
  **Stop … using this machine**, or **Remove** a machine.
* A paired machine can use this one's memory and models, nothing else, until you switch on
  "Work in these folders" or "Use this screen" on this machine. Then it can do exactly that:
  work in the listed folders (the machine checks every path itself), and run screen control
  here under this machine's own rules (its blocked programs, its bar and Esc).

## When something doesn't work

| What you see | What to do |
|---|---|
| Doesn't answer | Check that the other machine is on, runs Oracle and is on the same network. A VPN can hide machines from each other. |
| Lending is switched off on … | On that machine: Settings → Machines → Let my other machines use this one. |
| Getting llama.cpp … to match this machine | Wait: the other machine downloads the llama.cpp version this machine runs. |
| Busy: … is using it | Another machine is using it. Wait, or stop it on that machine. |
| Too big even for all your machines together | Pick a smaller model, add a machine, or (on a PC with an NVIDIA card) lend its memory too. |
| None found | Type the other machine's address. On Windows, allow Oracle through the firewall for Private networks. |
