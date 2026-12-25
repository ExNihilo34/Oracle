# Oracle 4.6.1 verification

The 4.6.1 checks run on a Windows machine at GitHub for every change (`.github/workflows/windows-app.yml`): the core suite, the interface tests, the Delphi helper tests, the published program's offline start and the package. New in this version:

- `LiveReplyChecks` runs a reply in a window that is never shown: the words change and are typed, the clock counts, uneven pieces of text become an even flow of letters, and a finished reply is complete within a second. With Windows animations off, everything appears at once.
- The Ask, Auto or Bypass button fits at 478 and 1,280 pixels, says what an older service needs and never shows Auto or Bypass while the service can't be reached. The permission choices are checked with a current and an older service.
- The Machines page is checked with a Mac, a second Mac, a PC, no machine at all and at compact width. Adding a machine never stores or logs its code.
- `test_together.py` runs the Windows app's own client, a paired phone and the Mac's page against real temporary services, on one machine and on a PC linked to a Mac mini. One chat shows the same on all three. A permission request waits and any device can answer it. A message waits its turn. Folders, Undo, thinking levels and a new answer work from Windows. The model is a stand-in.
- The folder, folder access and thinking windows are rendered and checked offscreen.
- The service's own tests cover the rules of Auto and requests that wait for an answer.

- Voice: `VoiceWorkflow` fails when a voice button goes missing. The rules for turns and sentences have the test vectors of the web and phone apps. Not checked by a machine: a person really speaking, and sound from a loudspeaker.
- Council and project files: `CouncilTests`, `ProjectFilesTests`, `CouncilChecks` and `ProjectSheetChecks`, and `test_together.py` with a real temporary service, on one machine and on two that are linked.

Results below are from earlier versions unless they name 4.6.1.

## Earlier: 4.4.0

The 4.4.0 core suite passed 4,659 synthetic checks. The Windows interface tests covered interrupted answers, retry, tool transitions, approvals, quiet refresh with a selected draft, stop confirmation, shortcut ownership, table and link rendering, update controls and the new close choices. Separate storage tests covered 30 large photos, damage, old inline images, draft recovery and conflicting writers. Five tests exercised tool decisions against the isolated Python service. Six Delphi helper tests passed. The optional live Gemma test could not start because its model and vision files were unavailable. No personal chat was used as a fixture.

The Windows checks compare rendered frames at 94, 201 and 260 pixels. In 4.3.16 a separate offscreen window exercised the published ring through 16 intervals, scrolling, visibility changes, resizing, minimizing, restoring and unloading. The sidebar stayed still. The live service and model checks below are from earlier builds.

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

## Update rehearsal

The updater installed a disposable 4.4.1 test build from an in-memory release feed, verified the local package and returned to 4.4.0. Both programs passed their offline startup check. The rehearsal used the real update and rollback code without changing a desktop shortcut or installing a test version on the user’s profile. A future live update requires a published Windows release with assets.
