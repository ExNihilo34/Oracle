# Oracle Native 4.0.3 for Windows

Extract **Oracle-Windows-v4.0.3-x64.zip**, open the folder and double-click **Oracle-Windows-v4.0.3.exe**. Keep the files together. This unsigned Windows x64 app requires the [.NET 10 Desktop Runtime](https://dotnet.microsoft.com/download/dotnet/10.0). Compare the ZIP's SHA-256 with the supplied checksum before opening a transferred copy.

## Search while Oracle controls the screen

Use **Ctrl+Shift+O** for Workspace. This feature needs the Oracle 3.6.2 service on Windows with Web search enabled under **Settings → Tools**.

1. Start a fresh Workspace chat. In **+**, turn on **Screen control**. If prompted, check this PC and test your selected vision model under **Settings → Tools**. The test uses a drawing. Seven correct targets out of nine are required.
2. Choose **Parallel search** in **+** or the title bar. In compact windows, use **F6 → Parallel search**. Type only public search terms. Click **Search on next run** to approve one Bing search. The approval expires after five minutes. **Search now** works independently, including during a run.
3. Leave the panel open or minimized and send the screen task in Workspace. Return to the panel for up to four text excerpts. You can cancel while queued. A query already sent cannot be withdrawn. Closing the panel clears its contents.

The model cannot request this search or read the results through a tool. The panel excludes its contents from supported Windows capture APIs, rejects Oracle-generated input and has no links, clipboard actions or chat history. Windows capture protection has limits. Do not enter confidential information. Keep the screen task separate from public information. Every real screen action still requires approval. Press **Esc** to stop screen control. Using your own mouse or keyboard can pause the run.

## Quick controls

**Ctrl+Shift+P** finds commands and shortcuts. Use the arrow keys and Enter to choose an action. **F11** hides the sidebar and background effects. Press **Esc** to leave focus after stopping any active reply. **Ctrl +** and **Ctrl −** adjust reading size and **Ctrl 0** restores the default. Windows 4.0 builds share a profile. Close an earlier 4.0 window before opening a newer patch.

## Send your first message

1. Choose a model under the message box. If no server is ready, press **Ctrl+M** for **Local models**. Start a model you trust. Gemma 4 E4B with its matching vision file was used for the release test.
2. Review the engine path, model size, available memory and photo option. You can also select a GGUF file and llama-server.exe in **Settings** or connect to a compatible server on this PC. **F5** refreshes the model list.
3. Type a message. **Enter** sends, **Shift+Enter** adds a line, and **Esc** stops a request. If a reply is interrupted, you can retry. Check the model and destination before sending. You can type your next draft during a reply. Send it once the current reply finishes. Stopping a reply keeps your unsent draft.
4. Press **Ctrl+J** for the session monitor. Use **Local models → Unload** to release the model or close native chat. Servers you started separately stay running.

The download contains no AI weights or llama.cpp engine. Discovery checks the Oracle engine folder under %LOCALAPPDATA%, common Hugging Face, LM Studio and llama.cpp caches, and Local AI folders on fixed drives. File size is only a guide to memory use. Model discovery does not run the files it finds.

The local library shows file sizes and remembers which model is running. With more than three models you can filter by name, folder or capability. Check the file path and photo setting. A replacement is checked before the existing engine unloads, but actual loading can still fail. **Ctrl+J** graphs the app’s CPU and memory use over the last minute and lists the separate local engine memory.

## Bring material into a chat

You can drop one supported local file directly onto the message box. Dropping a photo previews it, and dropping a text file opens a review window. Neither action sends a message.

- Press **+** or **Ctrl+O** to attach a JPEG or PNG to a vision model. A follow-up uses prior text without sending the previous photo again.
- Press **Ctrl+Shift+I** for local UTF-8 text, Markdown, CSV or log files up to 32,000 characters. Review the preview and insert the text or a selection into the draft. This turns Web off. You still choose when to send.
- Turn **Web** off to skip public search. When on, review, change or skip the proposed Bing search terms. Photo messages skip search. Search results can be incomplete or misleading. Check important claims against the linked sources.

## Organize your chats

Use **Ctrl+N** for a new chat. Press **Ctrl+K**, type a title, message or model name, and press **Enter** to open the first match. **Ctrl+F** jumps to a message in the current chat. **Ctrl+B** toggles the sidebar. **F2** renames a saved chat.

Open **…** or **Ctrl+.** for pinning, branching, archiving and other actions. A branch saves a separate copy through the chosen message. Restore a chat from Archive or delete it there after confirmation. **Ctrl+Shift+S** exports text and references without photos or unsent drafts. Press **F1** for help.

**Earlier chats** opens compatible v1 native conversations read-only. Choose **Continue in a new chat** to work with a copy. Saved messages, photos and references are unencrypted under `%LOCALAPPDATA%\Oracle-Windows-v4\Direct`. Unsent drafts stay in memory. Keep secrets out of prompts, photos and files. Automatic checks cannot catch everything.

**Ctrl+Shift+N** starts a temporary chat with Web initially off and no saved native conversation. Closing or leaving it discards its contents. Your chosen server or an external service you use can still keep records.

## Original Oracle tools

Choose **Workspace** or **Ctrl+Shift+O** for the original chats, projects, model downloads, Council, machines and other tools. This separate window requires WebView2 and a compatible Oracle 3.x workspace service. Use **Start Oracle** there if an installed service is stopped. **F6** opens the workspace menu. **Ctrl+Shift+D** returns to native chat.

Use **Ctrl+,** for connection settings. Java on port 18484 is optional. Check helper routing before sharing data with another machine. Existing servers can have their own routing policies. Pairing and memory pooling are separate settings.

Keep the previous program folder if you need to switch back. Back up personal history separately. Program archives exclude profiles and models.

Chakra Petch and Share Tech Mono include their OFL licenses in assets/fonts. The WebView2 license and notices are beside the executable.
