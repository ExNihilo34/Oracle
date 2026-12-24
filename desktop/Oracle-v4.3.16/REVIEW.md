# Oracle 4.3.16 verification

In 4.3.16, the Windows checks compare rendered frames at 94, 201 and 260 pixels. A separate offscreen window exercised the published ring through 16 intervals, scrolling, visibility changes, resizing, minimizing, restoring and unloading. The sidebar stayed still. No change to chat data, tools or service settings was needed. The live service and model checks below are from earlier builds.

The Windows release build and synthetic checks passed with .NET 10. Tests covered local storage, transcript export, engine ownership, loopback access, web results, Java history, service records, project assignment, stale model selection, cancellation and chat permission cleanup.

- A new coordinator delivers each library source independently, rejects obsolete snapshots and combines overlapping reads. Tests exercise partial failure, concurrent edits, lost save prevention, direct and service chat switching, and long replies with older pages open.
- The sidebar tests cover the default list, explicit All chats, pinned project rows, search, clearing the query, refresh, ongoing project replies and reopening a project conversation with a draft.
- An offscreen Windows test creates a project chat against an in-memory HTTP fixture, sends a synthetic message, receives a partial reply, types another draft, completes and reopens the chat and verifies that no service conversation was copied into local storage.
- The Windows layout checks exercise compact and desktop views, the project library, model controls, Delphi, keyboard navigation, earlier read-only chats, focus mode, attachments, draft retention, the welcome ring and its motion lifecycle.
- The 4.1.0 baseline with local Gemma 4 E4B passed text, retry, generated-image interpretation, saved history and cleanup. A bad model replacement left the working model available.
- The optional live library probe verified service and project summaries, representative chat decoding, Java history, model flags and Delphi monitoring through read-only requests. No personal conversations, screenshots or destinations are packaged.
- In the 4.1.0 baseline, six isolated Python tests covered the Delphi helper. Its startup flags were also checked on the paired server.
- The service source also corrects a voice typing startup race by retaining the active CPU worker after a GPU startup failure. The Windows ZIP contains the desktop client only. Running services are left unchanged.
- The build runs the existing embedded-browser exclusion check before compilation and packaging.

The checks did not exercise a live screen-control session in this new Windows client or send a message to a personal project. The service requires a matching model test. Global model changes, remote control and public search are never enabled by the release checks. The Windows app can now answer supported program and file requests in an existing service reply. The service integration test used an isolated chat and mock model. The Windows client parsed the service’s pending step and constructed the decision. The allowed arithmetic program ran in the test profile, yielding 391. Denial prevented the second run. No live user requests were answered. The desktop app does not supply a model downloader or Council editor.
