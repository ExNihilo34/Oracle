# Oracle Java v2.17.0

For the Windows package, close older Oracle Java windows and use the launcher below. If you downloaded source code from GitHub, [build the application first](TESTING.md#building-from-source). This desktop edition is independent of the existing Python, iOS and Android clients.

**Double-click [Start Oracle Java v2.17.0.cmd](Start%20Oracle%20Java%20v2.17.0.cmd)** to open the blue desktop window. This release runs local AI chat on Windows with 64-bit Java 8 Update 321.

Version 2 uses the same Java v1 chats, projects, model settings and saved notes. It leaves the original Oracle installation and previous program folders in place.

**Web search starts on.** Before sending anything private, uncheck **Web search** next to the model. Oracle may send up to 180 characters from your current message to Bing and, if necessary, Wikipedia. A short question can be sent in full. Attachments, projects and previous messages stay out of the query. Automatic filters can miss personal details. The desktop shows the public query as you type. Editing the draft never starts a search. Search choices stay with a draft while you switch chats. Project chats and messages with pictures skip web search. When a retry could repeat a public search, Oracle shows the exact query again. Choose **Retry locally** to keep the new attempt offline. Source links appear with the reply. If suitable results are unavailable the app marks the answer as local.

![Oracle Java desktop with the model and web search controls](examples/desktop.png)

[Compact view](examples/compact.png) · [Engineering review](GENERATION-REVIEW.md)

## Desktop tools

- **Council** (Ctrl+3) asks local models or several perspectives on one model to work through a question. Try **Review** first. See [Council](COUNCIL.md).
- **Voice** (Ctrl+4) reads selected draft text, your draft or the latest answer. Start dictation manually and review the text before inserting it.
- **Screen** (Ctrl+5) lets you select a region and review a proposed pointer action. It requires approval for each move, click or scroll. See [Voice and Screen](VOICE-SCREEN.md).
- **Pair devices** (Ctrl+6) opens a separate text chat for a Tailscale device you approve. It starts off. See [Pairing](PAIRING.md).

Press **F1** or select the question mark beside Oracle to search for actions and see their keyboard shortcuts. Use the arrow keys and Enter to choose one.

Press **Ctrl+Shift+P** for six prompt starters, from a first explanation to a checklist. They insert editable text into your draft without sending it. Replace the selected placeholder with your topic, check the web search switch, then send.

## First conversation

1. Choose a model beside the message box. If the list is empty, open **Settings → Add folder**, choose a folder containing your GGUF models and click **Save**. Choose **Rescan** after adding files to an existing folder.
2. Type a question and press **Enter**. The model may take a moment to load for the first reply. **Shift+Enter** starts a new line. The message box expands for longer drafts, then scrolls. **Ctrl+Z** undoes an edit and **Ctrl+Y** redoes it. Unsent text stays in memory when switching conversations. Undo history clears on a successful send or chat change. Close Oracle to clear desktop drafts. **Esc** in the message box stops a reply.
3. To ask about an image, select **Ask about an image** or use **Ctrl+O** in the message box. Attach one PNG or JPEG up to 5 MiB and 25 megapixels. Use a model with vision support and its matching projector. Switching chats clears an unsent attachment.
4. Use **Copy** to copy a reply or **Retry** to request another answer. The desktop displays the latest 150 messages and shortens messages beyond 48,000 characters. Copy preserves the full reply.

**Ctrl+B** hides or restores the sidebar. **Ctrl+N** starts a conversation. **Ctrl+K** searches chat titles and previews. Press Enter to open the first match or Esc to clear the search. To search through older messages too, type the search words and click the magnifier or press **Ctrl+Shift+F**. Choose a result to open it. The browser shows messages older than the desktop’s 150-message window. **Ctrl+1** focuses the message box. The falling-code button on a new chat switches digital rain on or off.

While a saved chat is idle, press **Ctrl+R** or use the pencil in its header to rename it, star it or set instructions for that conversation. Use the star by **Recent chats** to filter the list.

After you retry a reply, select **Version** below the answer to return to an earlier version. Its follow-up messages come back with it. Switching versions does not call the model.

**Ctrl+S** saves all visible conversation turns, including earlier messages outside the desktop window, to a new UTF-8 text file. The file omits model reasoning, hidden instructions and picture bytes. It can still contain personal details. Keep it private and choose an unused filename.

## Models and memory

Oracle uses the local llama.cpp engine and model files already installed on this PC. Keep them in place. It checks the usual model caches and `E:\Local AI`, along with any folders you add. Removing a folder from Settings leaves its files on disk.

Choose **Think** or press **Ctrl+T** for thinking effort. **Auto** follows the model. A higher choice can take longer on supported models. The choice is saved with the next message or retry in that chat.

**Monitor** displays CPU, RAM, graphics usage and model activity. In **Settings**, start with **Auto** for context size. A larger context keeps more conversation available to the model and uses more memory. If another program needs the graphics card, choose **Unload now**. The next message loads the model again.

## Projects and documents

Select **Projects** or press **Ctrl+P** to create a project, start a chat in it or reopen its conversations. The folder icon marks project chats. Project conversations skip public web search. Select **Browser** to add documents and project instructions, manage saved notes, review feedback, use artifacts and adjust advanced model controls. The browser and desktop use the same local server. The browser also shows older messages.

Projects can read text from PDF, Word, Excel, PowerPoint, EPUB, HTML and plain text files. Scanned pages need text recognition first. To set a reminder, try `/remind 15m Check the oven` and keep the browser page open for the notification.

## Trinity is a separate program

Oracle handles questions about attached images. **Trinity** creates and edits pictures and video. Oracle runs independently when Trinity is absent.

When a trusted `Trinity-v2.x.y` folder sits beside `Oracle-Java-v2.17.0` and contains the matching executable JAR, restart Oracle to see **Open Trinity** in the [desktop sidebar](examples/desktop.png). **Ctrl+2** opens the same shortcut. Oracle prefers the highest installed numeric v2 release, then v1.1.0. Install only trusted programs in this folder. It launches a separate window without passing a message, attachment or chat history. To reuse a reply, copy the text you want and paste it into Trinity.

In Trinity, **Refine with Oracle** asks your selected local model to suggest a better prompt. It sends only text to Oracle on port 18484. Review the suggestion in Trinity before generating. This request is independent of your chat history.

Existing v1.0.0 output files remain in `%USERPROFILE%\AppData\Local\Oracle-Java-v1\media\renders` if you used that feature. Oracle leaves them in place.

## Closing Oracle and keeping your data

Close the main window or right-click the Oracle Java tray icon and choose **Quit Oracle Java**. Closing a browser tab leaves the local server running.

The default data folder is `%USERPROFILE%\AppData\Local\Oracle-Java-v1`. Files are local and unencrypted. Browser drafts can also remain on this PC. Keep private credentials out of messages and files. The [local server](http://127.0.0.1:18484/) is available to other programs on this PC without sign-in. Keep its port private.

See [Setup and verification](TESTING.md) for the runtime, dependencies, launch options and automated checks.

## Compatibility

Use the original Oracle for per-agent credentials, its original device protocol and automatic updates. This release does not migrate those pairings. The Windows Java app leaves the Mac service and existing agent configurations in place.
