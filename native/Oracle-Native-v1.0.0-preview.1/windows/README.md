# Oracle for Windows · 1.0.0-preview.1

This is a separate **64-bit Windows review build** written in C# using WPF. It needs the x64 .NET 10 Desktop Runtime. It has no installer or automatic updates. Keep all files in the distribution folder together. The models and llama.cpp are separate.

## Start

Double-click **Oracle-Windows-v1.0.0-preview.1.exe** inside the versioned distribution folder. Until you choose and save a connection, the preview checks only the local Oracle Java identification endpoint at 127.0.0.1 port 18484 first. If Oracle Java is running it becomes the initial connection. Otherwise the preview looks for a local server on port 8080. A missing server on first launch is expected if you have not started one yet. Open **Settings** to choose a connection.

1. **Local server** connects directly to an OpenAI-compatible server on this PC. Start your usual llama.cpp server, set its port here (8080 by default), then apply. Use a trusted server that offers GET /v1/models and POST /v1/chat/completions without authentication. The application targets 127.0.0.1 and disables HTTP redirects. No Java or Oracle service is required.
2. **Load a GGUF file** starts your own trusted llama-server.exe with a GGUF you choose. Review the executable path before confirming. It starts offline on a free loopback port with an 8,192-token context. Use a recent llama.cpp release that accepts --offline, --no-webui, --log-disable, --parallel and --alias. Loading may take time. Esc stops a load. Choose a different connection or close this preview normally to release the model. Your chosen file paths are not remembered. An external server stays running.
3. **Oracle Java** uses an already-running Oracle Java server on port 18484. Refresh after it starts. Select a model in the top menu before sending. This preview keeps its own conversation list and does not import Java chats, settings or pairing files.

## Use

**Enter** sends, **Shift+Enter** adds a line and **Esc** stops the current request. A server may continue processing briefly after disconnection. **Retry** requests another answer to the last question and replaces that answer on success. The preview provides the most recent 24 messages, starting at a user turn. Very long inputs can exceed the server's context.

**Ctrl+N** starts a new conversation. **Ctrl+K** searches the local titles and message text. **Ctrl+B** toggles the sidebar, **Ctrl+1** focuses the composer, **Ctrl+,** opens Settings, **F5** refreshes the model list and **Ctrl+8** opens Machines. Click a saved title to reopen the chat. Delete removes that preview conversation after you confirm.

In Settings, adjust the text size, reply length, temperature, digital rain and default search preference. The Matrix appearance includes the original Oracle mark, Chakra Petch and Share Tech Mono. Font licenses accompany the app.

**Open Oracle Java** in the sidebar checks the running Oracle Java service on 127.0.0.1 port 18484 and opens its local browser interface. Start Java first. This button leaves the preview connection and chat history unchanged.

## Privacy and connections

- Only use trusted local servers. A local server could itself forward prompts elsewhere. A server change affects your next message and the recent history included with it.
- **Web search** starts on. Each request opens a review where you can edit the exact public terms, choose **Search and send**, choose **Send without search**, or cancel. No public request is sent before you approve the terms. Bing receives the approved terms over HTTPS. No chat history is added to that search. Public title and snippet text is passed to the chosen model. Numbered source links open only after confirmation. If Bing RSS is unavailable or no results are usable, you can still send to the model without web results. Turn the composer switch off to skip search for the chat. Settings lets you turn it off for new chats.
- **Machines** needs the Oracle Java helper API. Pair machines and enable lending in the original Oracle application first. In this preview choose the Java connection, open Machines, refresh and select your trusted helpers. Applying changes updates the Java server's shared borrowing settings. Remote models may receive conversation data. Memory pools receive model layers and computation data and may fetch a matching engine. This client requests helper routing only for Java. An older server may lack routing or pooling.
- **Local files** are ordinary unencrypted JSON under %LOCALAPPDATA%\Oracle-Windows-Preview-v1. Conversation files contain message text, model labels and the saved web references. Unsent drafts are held in memory. A damaged chat is skipped. The size limit is 16 MiB per saved conversation. Never paste sensitive credentials. Automatic detection can miss them.
- The review build is text-only. It does not implement image attachments, native pairing, Java chat sync, projects, voice, screen tools or the full Java feature set. Formatting supports selectable text and fenced code. There are no bundled weights, managed model downloads, account services or signing certificate.

## Build and verify offline

From the **windows** source folder, run **.\Build.ps1** with the installed .NET SDK, .NET 10 targeting packs and Windows Desktop Runtime. The local NuGet configuration has no feeds. The script runs synthetic checks and creates **dist\Oracle-Windows-v1.0.0-preview.1**. The distribution folder can be copied intact.

Tests use a disposable profile, an ephemeral loopback server and in-memory transport fixtures. The layout fixture loads WPF resources and measures eight synthetic views in memory without showing windows or running startup. Real model inference, helper hardware, public search availability, OS window behavior and DPI scaling require separate review.
