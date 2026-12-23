# Oracle Native for Mac · v1.0.0-preview.1

A native SwiftUI text chat client for Apple Silicon. It runs as a separate app alongside an existing local Oracle server. The Mac mini and MacBook Air can each use a server running on that same Mac.

## Start a chat

1. Start your existing Oracle server on the Mac. The preview defaults to **127.0.0.1 on port 8484**. It does not install a model or start the server.
2. Open **Oracle-Native-v1.0.0-preview.1.app**. The model menu remembers your selection. On first connection, it prefers the server’s current model, then an already loaded one, then the first usable model. You can choose a different one.
3. Type a question and click **Review** or press **⌘ Return**. You can search the web first or select **Send without sources**. Turn off **Web** for a direct **Send** button. Return alone adds a line. Answers appear as the model writes them.
4. To interrupt, press **⌘ .** or click **Stop**. The partial reply stays visible. You can type your next draft while a response is coming in.
5. Use **New chat** or **⌘ N** for a fresh conversation. Select an earlier chat in the sidebar to continue it. Click the trash icon and confirm to remove it from this preview.

The three suggested starting points fill an empty composer for you to edit. They never send anything. The arrow below a question puts it back into an empty composer. Use the copy icon for a whole reply or an individual code block.

| Shortcut | Action |
| --- | --- |
| ⌘ F | Search questions and replies in this preview |
| ⌃ ⌘ S | Show or hide history |
| ⌘ R | Refresh available models |
| ⌘ , | Open server settings and the Digital rain switch |

The welcome screen also respects the Mac’s Reduce Motion setting.

## Optional public web search

**Web** starts on and remembers your preference. It offers a review before each message. Opening the review does not run a web search.

1. Enter a few public words in the separate, initially empty search field. Check the exact words shown. These can differ from your question.
2. Only **Search Bing** sends them to Bing over HTTPS. Bing receives your query and normal connection information including your IP address. The preview sends no chat transcript, model information or files to Bing. Avoid personal details. The filter rejects many sensitive patterns, including email addresses, links, long numbers and credential terms, but cannot detect every private detail.
3. Review up to four public snippets. **Send with sources** gives these excerpts and your question to the selected model. **Send without sources** omits the excerpts. **Cancel** keeps your draft. After starting a search, canceling cannot retract words already sent to Bing.
4. The response lists numbered source titles and sites, with a button to copy each address. The model is asked to cite the snippets. Check any important claim, as citations can be incomplete or wrong. The preview does not fetch the linked articles.

If Bing’s RSS feed is unavailable, **Send without sources** still works. Turn **Web** off to skip the review altogether. The original Oracle browser app has separate search preferences.

## Connecting to the right server

Click the port at the top right or open **Settings**. Select the server type and port, then click **Connect**.

| Type | Example port | How the app finds models |
| --- | --- | --- |
| Oracle | 8484 | `GET /api/models` for Oracle’s model names and current selection |
| Oracle Java | 18484 | The **Java 18484** shortcut uses the same Oracle API |
| OpenAI-compatible | Your local port | `GET /v1/models` for a local server that speaks this protocol |

Both modes post a text conversation to `/v1/chat/completions` with the chosen model ID and streaming enabled. The model is checked against a fresh list before each message. Changing the selection does not change Oracle’s global default. Oracle may swap the model loaded in memory, which can affect other clients. The preview hides entries Oracle marks unusable or hosted on another machine.

In Oracle mode, **Settings → Check status** reads the local `/api/status` Machines summary when available. It shows how many helpers are ready and whether lending is on. **Open Oracle** opens the displayed local server in your default browser for pairing, borrowing, projects and other advanced features. The preview does not copy your chat into the browser or change machine settings.

**Only connect to a server you trust.** The address is fixed to `http://127.0.0.1`. The app refuses redirects and has no API key field, saved authentication, cloud fallback or sign-in flow. OpenAI-compatible here describes a local HTTP interface. A server can still relay, process or log data according to its own settings. The client cannot enforce the server’s internal routing.

- **Offline** means the app could not get a usable model list. Check your server, type and port, then refresh.
- **Sign-in required** means this local service requires authentication. Use its paired app. Keep its security settings intact.
- **Model disappeared** means the server’s inventory changed. Choose an available model and resend the recovered question.
- **Reconnect** appears when a chat belongs to a different server type or port. Confirm its original settings before continuing. Switching servers never forwards old chats on its own.

## History and privacy

This preview keeps its own history at `~/Library/Application Support/Oracle Native Preview/history-v1.json`. It leaves the original Oracle chat collection alone. The JSON file contains sent text, replies, model IDs and names, port preferences, timestamps and the titles and links of accepted sources. The app creates a private directory and sets owner-only file permissions. The file is plain text. Avoid entering passwords or other secrets. Mac backups may retain copies. Deleting a chat removes it from this file. System backups or server logs may retain copies.

Unsent drafts stay in memory per chat until you quit. Empty chats are omitted from disk. A failed question returns to an empty composer for retry. If the history is unreadable or changed by another process, the app displays a warning and keeps further changes temporary. Close extra copies and preserve the existing file before troubleshooting.

## Build and test on the Mac

Use macOS 14 or later on Apple Silicon with Apple’s current command-line tools or Xcode. In Terminal, change to this `macos` folder and run

```bash
bash Build-and-Test-v1.0.0-preview.1.sh
```

The script compiles a synthetic test executable, runs it, builds the arm64 SwiftUI app, bundles the existing Oracle icon and licensed local fonts, then signs and verifies the result locally. The output is `build/Oracle-Native-v1.0.0-preview.1.app`. Rebuilding keeps a checked ZIP of the previous build in `Backups/`. The script neither installs nor launches the app. It uses Apple tools and frameworks only. It needs no package manager, Java, Python, credentials or network service.

For synthetic checks and a SwiftUI type check without producing an app, run

```bash
bash Build-and-Test-v1.0.0-preview.1.sh --test-only
```

These checks use a temporary directory, simulated model server, sample Machines summary and synthetic RSS feed. They exercise port restrictions, request formation, model selection, stream parsing, Unicode, context trimming, failed replies, stop races, draft isolation, stale model protection, history permissions, interruption recovery, deletion, search filtering and source handling. They do not contact Bing or a live model, or inspect user chats. Ad-hoc signing is for local review. This build is not notarized for public distribution.

## Preview limits

- One response runs at a time. Stop cancels the client request. How quickly processing stops inside the server depends on its implementation.
- Context includes the latest question and recent complete exchanges, working backward within a 20,000-byte UTF-8 text budget. The newest question is kept in full up to the composer limit of 64,000 bytes. A small model may need a shorter conversation. Interrupted, failed and length-limited replies stay visible but are omitted from future context.
- Streaming expects standard single-line JSON events. A regular JSON completion is also accepted. Only visible reply text is rendered. The preview shows fenced code separately and leaves other markup as text.
- This client focuses on text chat with optional web excerpts. Existing server chats, paired-device access, helper management, file tools, projects, model downloads, vision, speech and media creation remain in their respective apps.
- The bundled Chakra Petch and Share Tech Mono font licenses are in `Resources/Fonts`.

