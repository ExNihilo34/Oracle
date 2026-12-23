# Oracle Java v2.157.0

Oracle is a Windows desktop chat app for your own local AI models. Keep a project’s files and instructions together, ask about pictures with a vision model, or compare a few answers in Council.

[First conversation](#first-conversation) · [Find a chat](#find-a-chat) · [Projects and files](#projects-and-files) · [Model settings](#models-and-memory) · [Data and privacy](#closing-oracle-and-keeping-your-data)

## Borrow memory and run a second chat

Open **Machines** in the Windows sidebar or press **Ctrl+8**. The browser also has **Machines** in Settings. Pair the computers in the original Oracle first. Leave Oracle running with lending enabled on each helper. Select only computers you trust, turn on borrowing and choose **Apply**. New installations start with sharing off.

- **Automatic memory sharing** lets the local llama.cpp process place layers on another machine when a model needs more space. Large contexts can enlist multiple helpers. Oracle checks for the matching engine and the helper can fetch it. Reload an already open model to reconsider placement.
- **Same model** lets a second chat use an idle helper with that model already loaded. The name and quantization must match. If Oracle cannot confirm the match, the chat waits for this PC. Choose any-model routing only if receiving a different model's answer is acceptable.
- To run a whole chat on a particular helper, choose a model under its machine name. This can load a model on that machine. Its own model controls manage its settings. A computer can lend memory without serving a model list.

A whole reply sends the selected helper the request, including any instructions, relevant history, document excerpts and pictures. Memory sharing sends model layers and intermediate computations. The memory figure is an offer, not a promise of free capacity or a speed gain. Large models can take minutes to transfer on the first load. Turn off borrowing to disconnect. An in-progress shared generation may stop.

Oracle Java uses the original pairing file on this PC and stores only the sharing preferences and excluded machine identifiers in its separate profile. It does not accept inbound helper connections. Paired-device text and screen control cannot select a remote chat model. Local model computation can still be distributed when memory sharing is on.

## Open Oracle

[Download the Windows x64 ZIP](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-java-v2.157.0/java/packages/Oracle-Java-v2.157.0-windows-x64.zip) · [SHA-256 checksum](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-java-v2.157.0/java/packages/Oracle-Java-v2.157.0-windows-x64.zip.sha256)

Extract the entire folder before opening the app. The ZIP includes Oracle and its libraries. Install 64-bit Java 8 Update 321 separately. The local inference engine and AI models also stay separate. See [setup and verification](TESTING.md) for their locations.

For the Windows package, close older Oracle Java windows and use the launcher below. If you downloaded source code from GitHub, [build the application first](TESTING.md#building-from-source). This desktop edition is independent of the existing Python, iOS and Android clients.

**Double-click [Oracle.exe](Oracle.exe)** to open the desktop window with its green taskbar icon. If you need the command-line launcher, use [Start Oracle Java v2.157.0.cmd](Start%20Oracle%20Java%20v2.157.0.cmd). This release runs local AI chat on Windows with 64-bit Java 8 Update 321.

Version 2 uses the same Java v1 chats, projects, model settings and saved notes. It leaves the original Oracle installation and previous program folders in place.

**Web search starts on.** Before sending anything private, uncheck **Web search** under the message box. Oracle may send up to 180 characters from your current message to Bing and, if necessary, Wikipedia. A short question can be sent in full. Attachments, projects and previous messages stay out of the query. Automatic filters can miss personal details. The desktop shows the public query as you type. Editing the draft never starts a search. Search choices stay with a draft while you switch chats. Project chats and messages with pictures skip web search. When a retry could repeat a public search, Oracle shows the exact query again. Choose **Retry locally** to keep the new attempt offline. Source links appear with the reply. If suitable results are unavailable the app marks the answer as local.

![Oracle Java desktop with the model and web search controls](examples/desktop.png)

These examples use a test model and a made-up conversation.

[Compact view](examples/compact.png) · [Sample chat](examples/chat.png) · [Picture example](examples/pictures.png) · [Search results](examples/search.png) · [Feedback](examples/feedback.png) · [Release review](RELEASE-REVIEW.md)

### Quick start

1. Choose a local model beside the message box. If you see no models, open **Settings → Add folder** and select the folder containing your GGUF models.
2. Check **Web search** before entering a personal question. For a local answer, turn it off.
3. Enter your message. Use **Shift+Enter** for a new line and **Esc** to stop a reply.
4. Press **Ctrl+/** to find an action such as **Browse files**, **Find model** or **Monitor**.

## Start a draft

On desktop and in the browser, type **/** in an empty message or click **+** to open tools. Use **↑** and **↓** to choose an item, **Enter** to open it, or **Esc** to go back. Keep typing to enter a path like `/home/example`.

On desktop, type **/image**, **/web**, **/think**, **/files**, **/model** or **/prompt** in an empty composer. Press **Enter** to use the highlighted tool. **Esc** keeps a typed command as literal text. Pasting text never runs a command.

**/files** opens documents for the current project or all your documents outside a project. **/model** opens local model search. These tools also work from **+** while you draft. Choosing a tool never sends the message. Press **Ctrl+Shift+O** for saved files or **Ctrl+O** for the picture chooser from anywhere in the main window. Search actions using words in any order, including a shortcut. **Ctrl+/** or **F1** opens the full list of actions.

### Find a chat

The desktop uses the black and green Matrix theme. Use **Ctrl+K** to find a conversation by title, preview or project name. Use **Ctrl+Shift+F** in an empty search box to search all saved messages. Type your words and press **Enter**. In a regular sidebar search, **Shift+Enter** searches saved messages without opening the first title match.

Move through matches with the arrow keys and press **Shift+F10** for actions on the highlighted result. **Esc** clears the query. With an empty query, **Esc** returns to your draft. Use **…** on the selected chat, right-click a sidebar conversation, or press **Shift+F10** on a selected row to open its actions. **Ctrl+R** opens the current chat’s title, project, pin, archive and instructions. Press **Ctrl+S** in the editor to save. A failed save keeps your draft open.

### Drafts and model controls

Press **Ctrl+Shift+M** to expand the draft editor or return to the regular composer. Longer drafts also show a button in the upper right. The same text, selection and send key stay in place.

Press **Ctrl+M** to find a model. The current choice starts highlighted. In a results window, use **Page Up** or **Page Down** while typing to move a page. **Alt+Home** and **Alt+End** jump to the first and last matches. **Vision only** (Ctrl+I) filters for models with image input enabled. Sort by name, smallest model file or largest configured context. Unknown file sizes appear last. Type separate words to combine part of a model name with a capability such as Vision, in any order.

Press **Ctrl+T** to choose thinking effort beside the model selector. Use the arrow keys and **Enter** or click an option. **Esc** closes the menu without a change. Some local models ignore effort settings.

Press **Ctrl+Shift+D** or click the pencil beside Recents to show saved conversations with unsent drafts. Draft text, pictures and any thinking effort you picked for an unsent draft stay on this device for the current session. Click the pencil again to show all chats.

### Work with replies

Choose the thumbs up or thumbs down under a finished answer to rate it. Click the selected thumb again to remove your rating. Use the pencil beside the selected thumb to add or change a note of up to 500 characters. For a thumbs down, pick any reasons that apply, with or without a note. Press **Ctrl+Enter** to save. Clear the note and save to keep the rating alone. Removing the rating also removes its note. Feedback is stored locally with the chat and can guide the next model response.

When a reply cites three or more sources, click the source count below it to see the full list. Project sources open the local document preview. Web sources show the saved search excerpt and destination first. Choose **Open in browser** to visit the site.

Press **Ctrl+Shift+C** to copy a selected passage, a focused answer or the latest finished reply on the page. Copying a whole reply keeps the original Markdown.

Press **Ctrl+Shift+Q** to quote a selection, a focused reply or the latest complete reply on the current page. Your existing draft stays below the quote, and web search turns off.

**Ctrl+Shift+J** opens a searchable list of your questions on the current page. In a chat with several questions, you can also choose **Your questions** in the title menu. Press **Alt+Up** and **Alt+Down** to jump between your questions on the current page without moving the cursor in your draft.

**Ctrl+Shift+F** shows the best match in up to 40 chats. Filter the returned list by sender (**You**, **Oracle** or **Title**), displayed date or words from a title or excerpt. When you open a **Ctrl+Shift+F** result, Oracle highlights the exact phrase when it appears in the message, including on older pages. For a looser match, Oracle highlights separate words and a partially typed final word.

Choose **Reply outline** in the chat title menu when headings appear, or press **Ctrl+Shift+H**. Press **Alt+Shift+Down** or **Alt+Shift+Up** to cycle through formatted reply headings on the page you are reading.

In **Full message**, **Ctrl+F** searches across pages. **Enter** or **F3** goes forward. Hold **Shift** to go back. The reader lists up to 20,000 matches. Use **Ctrl+G** and enter a page number. **Alt+Home** and **Alt+End** go to the first and last pages. **Alt+Left** and **Alt+Right** turn one page.

### Projects and files

- Click **+** beside **Projects** or press **Ctrl+Alt+P** to create a project and open its library.
- In **Projects** (Ctrl+P), search by name or description. **Pinned** narrows the list. Use the arrow keys and **Enter** to open the selected project. Press **F2** to edit details and **Ctrl+S** to save.
- Press **Ctrl+Enter** in the project list or click **New chat** inside a project's library to start a blank conversation. Project chats keep web search off.
- Choose a project in **Chat details** (Ctrl+R) to move a conversation, or choose **No project** to remove it from a project. Either change turns off web search for this conversation.
- Choose **Only this project** from a sidebar chat’s **…** menu to limit recent conversations to its project. Click the **×** above the list to clear that filter.
- In a project chat, press **Ctrl+Shift+L** to open its files and instructions.
- In **Documents**, drop one local document onto the list or click **Add file**. You can create your first project here. Confirm the destination before adding the file. Canceling the import keeps the new project.

Select a passage of up to 8,000 characters in a project document and click **Ask about** or press **Ctrl+Enter**. Oracle quotes the selection in a new, unsent draft for the same project. Web search stays off. With no selection you get a starter for the whole document.

In **Your library**, sort the Chats, Documents and Artifacts tabs by date or name. Each tab remembers its own order until you close Oracle. While searching, use **↑** and **↓** to choose a match, then **Enter** to open it. **Page Up** and **Page Down** move through results while typing. Use **Alt+Home** and **Alt+End** to jump to the first and last results or preview pages. In Documents, press **Ctrl+I** to add a local file. Review the destination before confirming. Open a document or artifact and choose **Full text** (Ctrl+Shift+G) to read and search across pages. The reader uses the artifact version you selected.

In an artifact preview use **Alt+Page Up** for a newer version or **Alt+Page Down** for an older one. Choose an artifact version and click **Edit**. Select **Compare** or press **Ctrl+Shift+O** to put the starting version next to your draft. Choose a saved version under **Compare with** to review it without replacing your draft. Click **First change** (Alt+D) to jump both views to the first difference. Narrow windows stack the two views. Only the draft can change. Use **Ctrl+F** to find text, **Ctrl+Z** to undo and **Ctrl+Y** to redo. **Ctrl+S** saves a new version. If a different editor saved first, copy your changes before reopening the latest version. Oracle keeps up to 40 versions.

### Matrix typography

Oracle includes Chakra Petch for the interface and Share Tech Mono for code and status details. The fonts work offline on desktop, browser and paired devices. If a character is missing from a font, Oracle falls back to the available system fonts. [Font and library credits](THIRD-PARTY.md)

### Browser appearance

On a narrow screen, the buttons below an answer wrap so you can still reach the version arrows, feedback and retry controls. Long model details may be shortened. In the browser, open **Settings → Appearance → Theme** to switch between Matrix, Light, Dark and Blue. Each browser remembers your choice. Matrix and Blue support digital rain when your device allows motion. Changes to your theme keep the same chats, projects and local engine.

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
3. To ask about an image, select **Ask about an image** or use **Ctrl+O** in the message box. Attach one PNG or JPEG up to 5 MiB and 25 megapixels. Use a model with vision support and its matching projector. Press **Ctrl+M** to narrow the model list by name or feature. Use the arrow keys and Enter to choose. The model picker shows a check mark beside the current model and reports available details such as size, context length, loading state and vision support. Switching away keeps up to three recent unsent pictures in memory, each with its own chat draft. Oracle disables web search when you attach a picture or return to a picture draft. Removing the picture makes the switch available again and leaves it off until you turn it on. Older pictures are dropped from the draft cache. Closing the app clears these drafts. Use **Alt+Left** and **Alt+Right** to return to conversations you visited during this session. When a library document has focus, the same keys move between its pages. Look for **Draft** in the sidebar when returning to a chat with an unsent message. The label keeps your draft text private.
4. Use **Copy** to copy a reply or **Retry** to request another answer. Long chats open on the last 150 messages. Use **Older**, **Newer** and **Latest** above the conversation after a reply finishes. The keyboard shortcuts are **Alt+Page Up**, **Alt+Page Down** and **Alt+End**. Earlier pages are for reading. Sending a message continues from the latest conversation. The desktop shortens messages beyond 48,000 characters in the conversation. On a completed message longer than 8,000 characters, select **Read full message** to page through the entire original text. Use Alt+Left, Alt+Right and Ctrl+F to move between pages and search across the full message. When you open the message highlighted by chat search, the reader jumps directly to the first matching phrase, including beyond the shortened preview. Copy preserves the full reply.

To hide a conversation from desktop Recents and Pinned, open **Chat details** and choose **Archive in desktop sidebar** or press **Ctrl+Shift+A**. Find it in **Your library → Chats → Archived**. Open it and press the same shortcut to restore it. Archived chats remain available in full message search, projects and the browser.

Small Markdown tables in a reply use selectable cells. Columns become labeled rows when space is tight. Wide, long or uneven tables stay as plain text. **Copy** under the answer keeps the original Markdown.

To ask about part of a reply, select the passage and choose the quotation mark under it. With no selection, this quotes the entire reply up to 8,000 characters. Your text stays below the quotation. Web search starts off for this draft. Review and send when ready.

Choose **Edit** under your own message to revise it. Review it, then choose **Send edit** or press **Ctrl+Enter**. The new version keeps the pictures, turns off web search for that conversation and leaves your separate draft alone. Use the arrows under a message to move between versions, or select the count to jump to a version. This restores the corresponding conversation without asking the model again. Editing is unavailable while generating or once a message has ten versions.

Use **Ctrl++** or **Ctrl+−** to resize conversation and draft text in this desktop session. **Ctrl+0** restores the original size. Use **Ctrl+Shift+T** to cycle through Matrix, Serif, Sans serif and Monospace replies. You can also choose **Settings → Reading → Reply font**. New profiles use Matrix. Oracle keeps earlier saved font choices. Use **Ctrl+Shift+0** to remember the current font and size on this device for the next desktop session.

Open **Settings → Reading** to preview and save your preferred reply font and size. **Ctrl+,** opens Settings.

Open **Settings → Chat** to adjust how you send messages, the animated background, web search availability or its default for new chats. Choose **Save** to apply the changed preferences.

**Ctrl+Shift+E** switches the send key between Enter and Ctrl+Enter. This preference is saved with the local profile and shared with the browser. Shift+Enter always creates a new line and Ctrl+Enter sends when the tools menu is closed.

Paste a bitmap with **Ctrl+V** or drag one local PNG or JPEG onto the message area. Clipboard images are encoded as PNG in memory and must fit within 5 MB and 25 megapixels. Only an explicit paste reads clipboard content. Oracle checks the file and shows a preview. Select the thumbnail to inspect the image without sending it. Press Esc to close the preview. You can also click a loaded image in a saved chat, or focus it and press Enter. When a message includes several images, use the arrows beside the counter or Page Up and Page Down to move through them. GIF previews show their first frame. Scroll or press + and − to magnify the preview by up to 8×. Drag or use arrow keys to move around, then press 0 to fit. The preview is limited to 1,800 × 1,350 pixels. **Save image** (Ctrl+S in the viewer) saves the original bytes to a new file, including any embedded image metadata such as location. Existing files stay intact. Remove the image or send when ready.

Press **Ctrl+F** in an idle conversation to find messages containing a literal phrase. The search is local and checks up to 1,000 matching messages, newest first. Oracle marks the matching message and highlights the phrase where it appears in the displayed text. Select a short single line in a message before **Ctrl+F** to use it as your query. Enter or F3 moves to an older match, Shift+Enter or Shift+F3 to a newer match. Escape clears the search and returns to the draft.

**Ctrl+B** hides or restores the sidebar. **Ctrl+N** starts a conversation. **Ctrl+K** searches chat titles and previews. Use Up and Down to highlight a match without opening it. Press Enter to open the highlighted chat or the first match, or Esc to clear the search. To search through older messages too, type the search words and click the magnifier or press **Ctrl+Shift+F**. Refine the results by title or excerpt. Use Up, Down and Enter or double-click a row to open its page and highlight the matching message, including older messages. Use **Older** to browse the preceding page. **Ctrl+1** focuses the message box. The falling-code button on a new chat switches digital rain on or off. New profiles start with quiet digital rain. Oracle keeps your saved choice if you turn it off.

When a chat is idle, select its title or press **Alt+M** for conversation actions including search, pin, save and archive. Press **Ctrl+R** to edit its title and instructions directly. Use the pin in the chat header or **Ctrl+Shift+S** to pin or unpin directly. Select **Pinned** to see only pinned chats. Select it again for all recent chats. **Your library** (Ctrl+L) lists saved chats, project documents and artifacts. Select a category and type to narrow it down. With focus inside the library, **Alt+1**, **Alt+2** and **Alt+3** switch between chats, documents and artifacts. Press **Down** to focus the results. Press Enter or select Open. On wide screens you can read beside the chat. On small screens, close the panel to return. Documents and artifacts open as plain text. Press **Ctrl+F** in the reader to search the current page. Enter advances, Shift+Enter goes back and Esc closes the search. Move between 20,000-character pages with **Previous** and **Next** or **Alt+Left** and **Alt+Right**. Select an artifact card under a reply to open the exact saved version it references. Choose another saved version from the list without changing the latest one. If an older version has expired, open the latest one through Your library. **Edit** opens a plain text editor for artifacts up to 200,000 characters. Saving a changed copy adds a revision. Oracle retains up to 40 versions. If another edit arrives first, copy your work before refreshing. Replies display emphasis, nested bullets, numbered steps and read-only checklist markers. **Copy table** copies tab-separated rows even in the stacked view. Formula-like entries get a leading apostrophe to keep them as text in spreadsheets. Java, JavaScript, TypeScript, Python and JSON blocks get basic color cues for keywords, strings, numbers and comments. Coloring stops after 400 tokens and skips blocks longer than 18,000 characters. Long code blocks in replies start folded. **Show more** expands the block. Finding a phrase inside folded code temporarily opens the block. A block you opened yourself stays open. **Copy** includes the hidden lines in the displayed reply. No embedded code runs. **Copy page** puts the displayed page on the clipboard. **Save text** saves all the available extracted text or the exact artifact version as a new UTF-8 `.txt` file. Pick a new name because Oracle keeps existing files intact.

After you retry a reply, select **Version** below the answer to return to an earlier version. Its follow-up messages come back with it. Switching versions does not call the model.

**Ctrl+S** saves all visible conversation turns, including earlier messages outside the desktop window, to a new UTF-8 text file. The file omits model reasoning, hidden instructions and picture bytes. It can still contain personal details. Keep it private and choose an unused filename.

## Models and memory

Oracle uses the local llama.cpp engine and model files already installed on this PC. Keep them in place. It checks the usual model caches and `E:\Local AI`, along with any folders you add. Removing a folder from Settings leaves its files on disk.

Choose **Think** or press **Ctrl+T** for thinking effort. **Auto** follows the model. A higher choice can take longer on supported models. The choice is saved with the next message or retry in that chat.

**Monitor** (Ctrl+7) displays CPU, RAM, graphics usage and model activity. In **Settings**, start with **Auto** for context size. A larger context keeps more conversation available to the model and uses more memory. If another program needs the graphics card, choose **Unload now**. The next message loads the model again.

## Projects and documents

Select **Projects** or press **Ctrl+P** to create a project, start a chat in it or reopen its conversations. Select **Library** in the project window to browse the project’s files, artifacts and chats. The project is preselected when adding a file. Choose **Instructions** to edit guidance for future replies in that project. Press Ctrl+S to save or Esc to cancel. Clear the text and save to remove the guidance. **Show all** clears the filter. The folder icon marks project chats. Project conversations skip public web search. Choose a numbered file source below a reply to read the source text in the library. It opens only if the document is still in that project. For newer replies, the preview jumps to the supplied excerpt and highlights its start. Older sources without a saved position open at the beginning. Open **Your library → Documents → Add file**, select a local document up to 20 MiB, check its destination project, then choose **Add file** to save a copy. The original stays in place. Oracle opens the extracted text for review. **Ask about** starts a chat in that project with the file name in an editable draft. Finish your question and press Enter. Project context can include other files in that project. Select **Browser** to manage saved notes, review feedback and adjust advanced model controls. The browser and desktop use the same local server. The browser also shows older messages.

Projects can read text from PDF, Word, Excel, PowerPoint, EPUB, HTML and plain text files. Scanned pages need text recognition first. To set a reminder, try `/remind 15m Check the oven` and keep the browser page open for the notification.

## Trinity is a separate program

Oracle handles questions about attached images. **Trinity** creates and edits pictures and video. Oracle runs independently when Trinity is absent.

When a trusted `Trinity-v2.x.y` folder sits beside `Oracle-Java-v2.157.0` and contains the matching executable JAR, restart Oracle to see **Trinity** in the [desktop sidebar](examples/desktop.png). **Ctrl+2** opens the same shortcut. Oracle prefers the highest installed numeric v2 release, then v1.1.0. Install only trusted programs in this folder. It launches a separate window without passing a message, attachment or chat history. To reuse a reply, copy the text you want and paste it into Trinity.

In Trinity, **Refine with Oracle** asks your selected local model to suggest a better prompt. It sends only text to Oracle on port 18484. Review the suggestion in Trinity before generating. This request is independent of your chat history.

Existing v1.0.0 output files remain in `%USERPROFILE%\AppData\Local\Oracle-Java-v1\media\renders` if you used that feature. Oracle leaves them in place.

## Closing Oracle and keeping your data

Close the main window or right-click the Oracle Java tray icon and choose **Quit Oracle Java**. Closing a browser tab leaves the local server running.

The default data folder is `%USERPROFILE%\AppData\Local\Oracle-Java-v1`. Files are local and unencrypted. Browser drafts can also remain on this PC. Keep private credentials out of messages and files. The [local server](http://127.0.0.1:18484/) is available to other programs on this PC without sign-in. Keep its port private.

See [Setup and verification](TESTING.md) for the runtime, dependencies, launch options and automated checks.

## Compatibility

Use the original Oracle for per-agent credentials, its original device protocol and automatic updates. This release does not migrate those pairings. The Windows Java app leaves the Mac service and existing agent configurations in place.
