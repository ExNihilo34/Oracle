# Oracle Native for Mac · v1.0.0

Oracle Native runs on Apple Silicon with macOS 14 or later. A SwiftUI window brings together the local Oracle workspace and a second, independent native chat client. You can switch between them with **⌘1** and **⌘2**.

## Start here

1. Start your existing Oracle service on this Mac. The default address is **127.0.0.1 on port 8484**. The app does not install a model or replace the service.
2. Open **Oracle-Native-v1.0.0.app**. It checks the service’s identity at `/api/status` before opening the workspace.
3. On a successful connection, choose an existing conversation, **New chat** or **Projects**. If the server is still starting, the app offers **Retry now**, **Server settings** and **Use Native Chat instead**.
4. Choose **Workspace** in the Mac menu bar to switch views or jump to an Oracle tool. **⌘ ⇧ ,** opens the connection settings from either view.

| Action | Where to find it |
| --- | --- |
| Oracle Workspace | ⌘1 |
| Native Chat | ⌘2 |
| New chat | ⌘N |
| Search chats | ⌘F |
| Settings for the current view | ⌘, |
| Projects, Monitor, Models, Council, Tools, Voice, Machines | Mac **Workspace** menu |
| Attach a picture in Native Chat | ⌘O or the plus button |
| Export a Native Chat | ⌘ ⇧ E or the share button |

## Oracle Workspace

The main view loads the actual local Oracle interface inside macOS WebKit. The design and command routes target Oracle 3.5.0. Your server supplies its own models, tools, permissions, history and interface. Installing a different server version can change the available controls. This app does not bundle a second inference engine.

- **History and projects** use the connected service’s real data. Editing, deleting or moving an item here changes it on the service. Native Chat has its own history.
- **Monitor** toggles the sidebar’s live charts and jobs. The model picker and **Council** use the server’s installed models and current capabilities.
- **Files and pictures** use the workspace’s original attachment controls. A macOS picker lets you choose the actual files to provide. The original interface decides which formats are accepted. When exporting Markdown or artifacts, choose a new filename. The app does not run exports.
- **Voice** uses Oracle’s speech tools. Microphone requests from the main Oracle page require WebKit and macOS consent. Camera capture is denied. macOS microphone permission can be managed in System Settings → Privacy & Security → Microphone.
- **Screen tools and Machines** remain controlled by the original service. The Mac app does not grant screen recording, accessibility, remote control or lending permissions. Check the service’s settings and confirmations before using them. Operating system support varies.
- **Settings** controls the workspace’s own search, models, downloads and tools. The connected service may use the internet, other computers, project files or other features according to its configuration. Native Chat’s Bing review does not govern the workspace.
- **Reconnect** reloads WebKit. Save drafts and finish voice input first. The web session is temporary. Settings stored only in browser storage can reset on reload or quit. Saved conversations and server preferences remain on the service.

### Connection boundaries

The integrated workspace accepts an Oracle server at a selected port on `http://127.0.0.1`. Choose a service you trust. The status check detects the expected API shape and name, but cannot authenticate a program listening on that port. The app does not collect API keys or import browser cookies. Servers requiring prior authentication may need their normal paired client.

The WebKit session uses a nonpersistent data store. Top-level navigation is restricted to Oracle’s local page and hash routes. A content filter limits network resources to that exact loopback origin. External HTTPS links clicked in the main page require confirmation and open in the default browser. Other schemes and arbitrary pop-ups are blocked. Some externally hosted content may therefore be unavailable. No native JavaScript bridge is exposed.

## Native Chat

Native Chat is an independent SwiftUI client. It is useful for a separate history, direct local models or a server without Oracle’s web workspace.

1. Choose a model. The first connection prefers the server’s current model, then an already loaded one, then the first usable model. Changing this menu does not request a global model switch. A later chat request can still load a model and displace another one in memory.
2. Type a message. **Return** adds a line. **⌘ Return** opens the web review when **Web** is on, or sends directly when it is off. You can keep drafting while the response streams. **⌘ .** stops the request.
3. For a vision model, use **+** to add one JPEG, PNG, HEIC or WebP. Files up to 25 MB and 50 megapixels are converted to a JPEG with a longest side of at most 1,600 pixels. The app sends the image with that message only. If the model list lacks capability information, the server may still reject pictures.
4. Click the speaker by a completed reply to hear it using macOS speech. Click again to stop. This does not need the microphone. The other reply controls copy text or return a question to an empty draft.
5. Search history with **⌘F**, toggle the sidebar with **⌃ ⌘ S**, or refresh models with **⌘R**. **Export Chat as Markdown** saves the conversation and citations, with a note in place of any picture.

### Optional web review

**Web** starts on. Opening the review sends nothing to Bing. Type separate public words, confirm the exact text shown and choose **Search Bing**. Bing receives those words over HTTPS and normal connection information including your IP address. The app does not include a conversation, attachment or model ID in that request. Avoid private details. The filter catches common sensitive patterns but cannot recognize every personal reference.

Review up to four excerpts. **Send with sources** adds these to the local model request. **Send without sources** omits them and also works when Bing’s RSS service is unavailable. **Cancel** preserves the draft. Canceling cannot retract a search already sent. The model is asked for numbered citations. Verify important claims against the original sources. Turn **Web** off for direct local messages.

### Server choices and local files

**Oracle 8484** uses the local service’s `/api/models`. **Java 18484** selects the corresponding Java server port. **OpenAI-compatible** uses `/v1/models` on your chosen local port and opens Native Chat. Both protocols use `/v1/chat/completions`. The name “OpenAI-compatible” describes a local protocol. There is no paid fallback or automatic connection to a cloud model. A server controls its own logging and routing. Earlier chats remain attached to their server type and port.

Native Chat keeps owner-only plaintext history in `~/Library/Application Support/Oracle Native/history-v1.json`. It includes sent messages, responses, model choices, timestamps and accepted source titles and links. It excludes the picture bytes and unsent drafts. It does not import data from earlier test builds. Avoid entering secrets. Backups and server logs may retain copies after deletion.

Only complete recent turns enter follow-up context, working backward within a 20,000-byte UTF-8 text budget. The newest question is kept whole up to the 64,000-byte composer limit. Length-limited or interrupted replies remain visible. The model’s own context limits also apply.

## Build and test

Use Apple’s current Command Line Tools or Xcode on an Apple Silicon Mac. From this `macos` directory run

```bash
bash Build-and-Test-v1.0.0.sh
```

The script runs the offline tests, builds the arm64 application, bundles the Oracle icon and local fonts, and checks its ad-hoc signature. It creates `build/Oracle-Native-v1.0.0.app`. A rebuild first creates a verified ZIP of the previous app in the separate `Backups/` folder. The script does not install or launch the app. The output is locally signed and has no public notarization.

For tests and source type-checking only, run

```bash
bash Build-and-Test-v1.0.0.sh --test-only
```

These checks use synthetic models and histories, a simulated response stream, a synthetic Bing feed and the bundled icon as an image fixture. They check the workspace URL rules, model selection, image conversion and message shape, export content, private history, cancellation and failed requests. They never open a window, contact a real service, grant permissions or read personal conversations. Live WebKit, voice, file pickers and server tools need a separate end-to-end check on the target Mac.

Chakra Petch and Share Tech Mono licenses are included under `Resources/Fonts/`.
