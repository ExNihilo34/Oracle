# Oracle 4.7.0 for Windows

Open **Oracle-Windows-v4.7.0.exe** from its extracted folder. Keep the other files beside it. This unsigned x64 build needs the [.NET 10 Desktop Runtime](https://dotnet.microsoft.com/download/dotnet/10.0).

Click the version beside the Oracle logo or press **F1** for help with tools, projects, speed and keyboard shortcuts.

If an earlier version is already open, save your draft and finish any work there before closing it. Then open the new program again. Check the version beside the Oracle logo. Opening the same version twice brings your existing window forward.

## Keep Oracle up to date

Press **F1 → Updates & shortcuts** to create an Oracle desktop shortcut, check for a newer Windows release or go back to a verified earlier installation. Only an official Windows release with its ZIP and matching checksum can be installed here. A source tag alone does not appear as a release. The Windows app checks GitHub when open and idle. Turn this off in **Settings**. The check sends no conversation, model list or service credentials. You choose whether to install and restart.

Keep the version folders together. If you installed by extracting a ZIP, close Oracle and open the previous folder to switch back. An older build may skip conversations saved with separate photos or be unable to restore drafts. Reopen a version from 4.4.0 on to use those features.

## Find a reply in progress

While the window is visible and idle, the list and the open chat follow your other devices at once: a message, a reply or a permission question from your phone appears without reopening the chat. The app also checks every 30 seconds and when you come back. Your draft and reading position stay in place. For an accepted service reply without active web or screen permissions, choose **Close, let Oracle finish** and reopen the chat later. If it asks for permission, the request waits until you answer it. **Stop and close** waits for confirmation.

The mint **replies in progress** button appears above your chat list when the service reports active replies. It includes project conversations without moving them into General. Select a chat to check its current request, or press **F5** to refresh. You can also select **In progress** from the list menu. A running reply may still be writing or waiting on a tool.

## When a tool needs permission

A message saying that Oracle is about to use a tool does not mean it ran. While the open chat has a request you can review, its window is named **Review needed – Oracle** in Alt+Tab. Look for **Review** above the message box or press **Ctrl+Shift+Y**. Quick actions also offers **Review tool request** while a request is waiting. Use **Wrap lines** to see long commands without scrolling sideways. Wrapping changes only the preview. A program can change files or use the network. Check the full request, then choose **Allow once** or **Deny**. Closing the review gives no permission. A request waits until you answer it or stop the reply. It never expires by itself with service 3.7 or later. Reopen a pending chat to see a current request. Use **Stop** or **Esc** to stop it after confirmation. If the connection drops, Oracle keeps checking by itself and shows the request again when the service is back. It won’t automatically resend your message or your decision.

**Always allow for this reply** needs a second confirmation and is available only for eligible folder changes. It can allow later changes across all eligible folders, including deletions for the remainder of the reply, for up to one hour. Stop the reply to end that permission. For file edits, check the full folder and filename and the lines marked − for removal or + for addition. Programs always require a fresh decision. Requests without a safe complete preview or a verified identity can’t be approved here.

## Find a conversation

**Ctrl+K** searches from the sidebar. In General, an empty search keeps project chats out of your list. Typing includes project matches with the folder name below the title. Clear the search with **×** to return to your list. **Archive** and **Earlier chats** search their own local collections. If the service is offline, you can still search the available titles and local messages. Press **F5** to reconnect.

## Live replies

Shared chats can display incoming text before the reply is complete. If live updates are unsupported or stop arriving, Oracle checks for updates the usual way. It always reads back the final answer and verifies any approval request with the service.

## What actually ran

Expand **steps** below a finished service reply to see the recorded work. A timed-out approval is different from a program that started and then failed. A finished step only tells you the service finished processing it. Long lists show the most recent 40 steps. Commands, output and file contents are kept out of this panel.

**No recorded steps** means the service supplied no usable tool record for the reply. Expand it for details. A missed approval means the requested program didn’t run. A program stopped at its time limit may have made changes before it stopped. Check before repeating it.

The speed display uses the service’s own count of generated pieces of text, called tokens. A speed appears when the service reports one for at least 32 tokens. It measures generation and excludes time waiting for a decision. It does not tell you how fast a different model will be.

## Choose a speed

For a model you opened with **Local models**, choose **+ → Speed** below the message box. You can also press **Ctrl+Shift+P** and search for a mode by name. The change affects that model on this PC. It never reroutes a chat, sends a sample to the internet or downloads another model.

- **Standard** keeps the usual engine settings. It starts here by default.
- **Eco** reduces CPU workers, polling and the cache budget. This can leave more room for other apps.
- **Fast** looks for phrases the model has already seen and proposes up to six tokens at once. The same model checks them. It can be slower on novel text.
- **Turbo** tries longer predictions. It unlocks when the model beats Standard in the comparison and stays responsive.
- **Adaptive** uses the best qualified result, or Standard until one is available. Run the comparison again if conditions change.

Choose **Run benchmark** to compare modes with two sets of three writing tasks and an unscored warm-up. The second set changes the order and subject. Automatic selection requires a gain of at least 5% overall and in the middle result of each set, with limits on response time. The app briefly unloads and reloads only the engine it started for this model. Press **Esc** to cancel. The comparison measures time to first visible text and end-to-end time. Tokens per second include input processing. Peak RAM is a sample of the engine’s working set and excludes video memory. The result applies to this model and engine. Shared servers control their own launch settings.

## Your conversations

Oracle opens with **General chats** selected. Conversations filed in a project stay under that project. Recent projects appear above the list with their chat counts. Choose a project to open it, or use **View all** or **Projects** for the full library.

In a project, choose **New chat here** or press **Ctrl+N** to keep a new chat in that project. If opening a chat fails, the filter stays in place. Click the chat to retry.

To file an ordinary Oracle service chat, open the chat and choose **Chat actions → Move to project…**. Pick the project and confirm **Move chat**. Pick **General chats** to move it back. A move changes which files and instructions future replies can use. Clear chat permissions and wait for a pending reply before moving. Dedicated project chats and threads stay with their original project to protect their links. A chat title alone never triggers a move.

Choose **All chats** for the combined history. **Pinned** includes pinned project conversations. In **General chats**, press **Ctrl+K** to search across project names, titles and message text. Clear the search to return to the shorter list. Press **F5** to reconnect or refresh. In Projects, refresh keeps the project and filter you are using. If the service is unavailable, check the status before relying on the last list.

This release reads histories in place. No automatic conversion, merging by title, cloud upload or copying into a new database. Oracle 1 and Java conversations are read-only. Choose **Continue in a new chat** to make a separate local copy. An archived Java conversation stays in **Earlier chats**. An older Windows client may still have an unsent draft. Save your work before closing it.

Oracle stores service chats in the existing local Oracle service. Local chat history and photos in `%LOCALAPPDATA%\Oracle-Windows-v4\Direct` are unencrypted. Keep the JPG files with their chat files. Existing photos stored inside chats are read in place and saved separately on the next edit.

Windows protects a local recovery copy of eligible unsent text and pictures for your user account. Oracle checks for changes every three seconds and on close. A sudden power loss can still lose your last few keystrokes. Restoring a draft never sends it. Oracle skips likely credentials and temporary chats. **Ctrl+Shift+N** starts a temporary local chat. The selected server may still keep records.

## Direct replies and model folders

In **Settings**, select **Add a model folder** to include up to 12 local folders, including another drive. Choose the actual folder if a link was skipped. **Context size** controls how much fits in one request. Leave it on automatic unless you know the model’s limit. Oracle can leave older exchanges out of a request while keeping them in your chat. A larger response limit allows longer answers and can leave less room for earlier messages.

While a direct model works, Oracle shows thinking progress without saving its private reasoning. It waits up to ten minutes for a first response and then allows two minutes of silence between updates. If a connection breaks, look for the incomplete answer and choose **Retry**. The earlier answer remains available until a new one starts.

## Pick a model

- The switch above the message box shows whether you are using Oracle or a direct connection. Use it to start a new chat on either route. Direct connection settings do not reroute an existing project chat.
- **Models & tools** or **Ctrl+Shift+O** shows models, destinations, web access and screen checks. Choosing a service model can affect other devices. A paired computer can receive messages, photos and tasks. **Unload model** frees the memory of the loaded model until the next message, and **Context size** sets how much of a chat the model sees at once.
- **Local models** or **Ctrl+M** starts an installed model on this PC. **New local chat** in the menu uses the direct connection in Settings. Verify the selected endpoint before sending sensitive information.
- Press **Enter** to send, **Shift+Enter** for another line and **Esc** to stop. **Ctrl+F** finds a message, **F11** enters focus mode and **Ctrl+Shift+P** opens quick actions. The welcome ring gently breathes while you are on Home. It pauses out of view and stays still when Windows animations are off or high contrast is on.

## Ask, Auto or Bypass

The button below the message box shows how often Oracle asks for permission. Choose it, or press **Ctrl+Shift+A**, to change that:

- **Ask** asks before every change, program and command.
- **Auto** asks only about the riskiest actions: deleting for good, sending something out, passwords, changes to the computer, stopping programs, and anything that looks like trading or money. Then it says why.
- **Bypass** never asks, except about trading and money and what is on your list. A model can make mistakes, and a web page or an email can mislead it, so files can be deleted for good or emails sent without a question. The button stays orange while Bypass is on.

**Always ask about** is your own list of programs, folders or words. Oracle asks before it touches them, in every mode. Put the programs that handle your money on it, because Oracle can only recognize money by names and words.

The choice holds for all your devices and lives in the Oracle service. Auto needs version 3.7, Bypass and the list need 3.8. Steps that nobody was asked about say **Went ahead without asking**. You can undo a folder change for 7 days: expand the steps below the reply and choose **Undo**.

## Speak and listen

- **Speak instead of typing** with the microphone below the message box or **Ctrl+Shift+D**. The words appear in the message box and wait there until you send them.
- **Talk with Oracle** with the sound-wave button or **Ctrl+Shift+T**. A pause sends what you said, and Oracle answers aloud while it writes. Speak or click to interrupt it.
- **Read aloud** below a reply says it in Oracle’s own voice. Code is shown, not read.

The first time, Oracle asks before it downloads what it needs. Speech is understood and spoken on this PC, and no recording is kept. Speaking never answers a permission request: do that with the buttons.

## Council

**+ → Council…** lets several answers be weighed against each other in this chat. Choose a style there, or **Off**. While they work, you see who is writing. Expand the council below the reply to read what each one wrote and how the answer came about. It takes longer than one answer.

**Seats and models…** in that window chooses who sits on the selected council: add or remove seats, name them, give each a role, a model or your own words, and choose the chair. The Triumvirate and the Magi keep their three roles. This holds for every chat with that council, on all your devices. While the chats of another machine are shown, that machine answers with its own seats, so you choose them there.

## Project files and instructions

Open a project and choose **Files and instructions…**. Change its name, description and instructions, and add files with the button or by dropping them on the window. The window shows how much of the files the model reads. Choose a file to read it, save a copy or remove it. If another device changed a text meanwhile, Oracle keeps that one and tells you.

## Documents Oracle wrote

Ask for something worth keeping, such as a plan, a web page or a program, and the reply shows it as a card with its title. Choose **Open** to read it, step through its versions, copy it or **Save a copy…**. Ask for a change and the same document gets a new version. A page or drawing is shown as its code. Save a copy to open it in your browser.

**+ → Documents…** lists what was written in this chat, in its project, or everywhere. Deleting a document removes it on every device; the text stays in the chat.

## What Oracle knows

**+ → What Oracle knows…** (or **Ctrl+Shift+P** and a few letters of what you look for) opens one window with four parts:

- **Memory**: the notes Oracle keeps about you and how you like things. Read, change or delete any of them, add your own, and see what it learned lately. Two switches decide if it uses its memory and if it adds to it by itself.
- **Learning**: the lessons Oracle wrote for itself from replies you rated or corrected. Keep, pause, reword or delete each one, and undo a change.
- **Reminders**: what is waiting and what was shown in the last week. To set one, ask in any chat. When one comes due, it appears over whatever is open until you choose **Got it**, which closes it on all your devices.
- **Personality**: the words every model reads first. Change them, or go back to Oracle’s own.

If another device, or Oracle itself, changed a text while you were editing it, nothing is saved over it and what you typed stays in the window. When this PC shows the chats of another machine, the notes, lessons and reminders are that machine’s. Its switches and its personality are changed there.

## Folders, thinking and your next message

- **+ → Folders** chooses the folders this chat may work in. **Add a folder on this PC** shares a new one, as **Read only** or **Read and edit**. If your chats live on another machine, adding a folder here lets your paired machines work in the folders you add on this PC. The window says so first. Folders and screen control are not used in the same chat.
- **+ → Thinking** chooses how much the model thinks in this chat. More can help with hard questions and takes longer.
- **Open another chat while Oracle replies.** Another chat, a new one, a project or a page opens at once. The reply goes on, and its chat follows it again when you come back. A reply with web or screen access and a spoken conversation keep their window until they end.
- **See which chat needs you.** When a chat waits for a permission, a notice appears over the chat you have open (**Open chat** or **Later**), and the list says **Needs you**. The question waits for as long as it takes.
- **Keep typing while Oracle replies.** Press **Enter** and your message waits above the message box, then goes out by itself. **Edit** or **Remove** it there or on another device. After **Stop** it stays until you choose **Send now**. Answer a permission request first. Messages that need web or screen access can’t wait.
- **Retry** below the last reply asks for a new answer. The earlier one is kept. **‹ 1 / 2 ›** below a message switches between versions, including those made on another device.

## Machines

**Ctrl+D** opens **Machines**. Choose any Mac or PC you paired to see its CPU, GPU, memory, reply activity and model while the page is open. The **Models** button opens model selection. Check the destination before sending. Starting a new chat alone does not switch the service model.

**Add a machine** finds Oracle on your network or takes an address, and asks for the six-digit code that the other machine shows. **Let another machine use this PC** shows such a code here. The code works for ten minutes and stops when you close the window. **Pause** keeps a machine in the list without using it. **Remove** forgets it on this PC.

The Mac named Delphi has one more button for its startup settings.

**Server mode** uses an optional one-shot helper on the Mac. Choose **Check status** first. Both modes set Oracle to start at login and request wakefulness while serving. Server mode hides the startup chat window. Interactive mode opens it. Changing the setting does not restart the computer, unload models, sign in to macOS or change system power policy.

## Phones and running programs

**Ctrl+Shift+P**, then **Phones and other devices…**, lets an iPhone, another phone or a tablet use this PC’s Oracle:

- **Remote access** chooses how they reach it: through Tailscale, on your home Wi-Fi only, or not at all. If something else already uses this PC’s Tailscale address, the window says so and lets you keep both or replace it.
- **Connect a phone** shows a code to scan or type. It works for ten minutes.
- **Paired devices** lists who has access and when each was last used. **Rename** or **Remove** one there. A removed device needs a new code.

**Ctrl+Shift+P**, then **Running programs…**, lists the servers and other programs that Oracle started in a chat and left running. **Stop** ends one. The entry is there while Oracle may run commands.

## Get and delete models

**Models & tools → Get models…**, or **Ctrl+Shift+P**, then **Get models…**, downloads models to this PC:

- **Recommended for this PC** lists models with their size and whether this PC has the memory for them. Any other GGUF model on Hugging Face can be downloaded by its name.
- A download goes on when you close the window. **Cancel** stops it and deletes what is there so far. One that stopped by itself can be continued.
- **Downloaded models** lists what Oracle downloaded. The bin deletes one, after asking. Oracle never deletes model files of your own.

While this app shows another machine’s chats, look after models on that machine.

## Web and screen

1. Choose **+ → Check screen control** to open **Models & tools**. Check this PC, choose an eligible vision model and run **Test model**. The PC and model have separate results. The model test uses a sample image and requires at least 7 of 9 targets. Enable screen control only after both pass. The screen-control approval overlay and emergency stop remain in effect.
2. Type the screen task and choose **+ → Send with screen control**. Confirm only after checking what is visible. Keep private windows closed.
3. Use the **globe** in the composer to run **Parallel search** separately. You approve the public search terms. Bing receives the query. The lookup panel keeps its results out of chat and screen-control input. A queued search expires after five minutes.

Screen control and model-directed web search cannot be combined in one message. The service applies tool switches to a chat. Oracle checks for queued work and requests that switches be cleared again after use. Do not send to the same chat from a second device during a tool run. If a connection fails, press **Esc**, refresh with **F5**, check the chat and choose **Clear chat permissions** in the menu. This clears the chat’s web and PC screen switches. It does not change global settings or another device’s screen controls.

## Requirements and limits

This is a Windows desktop client with its own C# interface. Direct local chat can work independently. The shared library, projects, paired machines and tools require the compatible Oracle service at 127.0.0.1 on port 8484. Keep the service installation intact. If available, Oracle can start it in the background without opening its chat window.

The Windows package does not contain model weights or the service. The [current service source](https://github.com/ExNihilo34/Oracle/tree/main/oracle) includes the parallel lookup endpoint and Qwen pointing adjustments. Older services may lack them. Project chats use the project’s existing files and instructions. Downloading models and deleting a project are outside this release: use the Oracle page in your browser for them. Some advanced approvals require a supported device. Stop the task if there is no approval interface available.

## Check an installation without opening a second window

Run the executable with `--check` for a local launch check. Use `--check-library` to also check a running Oracle service on this PC. Both use an empty temporary profile, render the home and project views in memory and exit without taking focus. The service check reads the lists without opening messages or sending anything. Neither check starts a service or changes a chat. Exit code 0 means success, 1 means the application check failed, 2 means the arguments were invalid and 3 means the service or its library was unavailable.
