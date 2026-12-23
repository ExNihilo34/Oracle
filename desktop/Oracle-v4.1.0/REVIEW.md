# Oracle 4.1.0 verification

The Windows release build and synthetic checks passed with .NET 10. Tests covered local storage, transcript export, engine ownership, loopback access, web results, Java history, service records, project assignment, stale model selection, cancellation and chat permission cleanup.

- An offscreen Windows test creates a project chat against an in-memory HTTP fixture, sends a synthetic message, receives a partial reply, types another draft, completes and reopens the chat and verifies that no service conversation was copied into local storage.
- The Windows layout checks exercise compact and desktop views, the project library, model controls, Delphi, keyboard navigation, earlier read-only chats, focus mode, attachments, draft retention, the welcome ring and its motion lifecycle.
- Local Gemma 4 E4B passed text, retry, generated-image interpretation, saved history and cleanup. A bad model replacement left the working model available.
- The optional live library probe verified service and project summaries, representative chat decoding, Java history, model flags and Delphi monitoring through read-only requests. No personal conversations, screenshots or destinations are packaged.
- Six isolated Python tests covered the Delphi helper. Its startup flags were also checked on the paired server.
- Synthetic WebBrowser, WebView2 and Chromium dependencies were rejected by the architecture check.

The checks did not exercise a live screen-control session in this new Windows client or send a message to a personal project. The service requires a matching model test. Global model changes, remote control and public search are never enabled by the release checks. The Windows app does not supply work-folder or code execution approvals, a model downloader or a Council editor.
