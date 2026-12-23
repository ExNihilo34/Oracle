# Oracle Java v2.157.0 release review

[Open the guide](README.md) · [Build and test](TESTING.md) · [Earlier engineering review](GENERATION-REVIEW.md)

December 22, 2026

## What's new in v2.157.0

[Machines](README.md#borrow-memory-and-run-a-second-chat) brings the original Oracle borrowing protocol to the Windows desktop and browser. Sharing is optional. Use existing pairings, select trusted computers and choose automatic memory placement or a second reply with the same model. A loopback adapter connects llama.cpp to authenticated helper tunnels. Changing preferences closes the old tunnels. After a model startup failure, Oracle tries one local launch before submitting the request.

## Appearance in v2.156.0

The desktop, browser and paired device view now share two offline typefaces. The Matrix setting uses Chakra Petch for replies, with Share Tech Mono for code. The other three reply styles remain available. Changing font or text size preserves text selection. Oracle uses a system fallback for characters outside the bundled fonts.

The Windows launcher, chat and browser share a thinner ouroboros with a solid angular head and a wider opening. The ring darkens from green to black as it reaches the tail. The launcher contains ten sizes from 16 to 256 pixels.

## What changed since v2.17.0

The Windows app opens with a centered message box, a collapsible sidebar and a local model picker. After you send a message, the composer moves below the conversation. Choose a local model and thinking effort beside Send. The layout keeps the reading column narrow on wide screens.

| Releases | Main changes |
| --- | --- |
| 2.18–2.29 | New desktop layout, browser themes, keyboard shortcuts, library and versioned text artifacts |
| 2.30–2.46 | Project imports and instructions, linked sources, pinning, archiving, quoting and editable message versions |
| 2.47–2.63 | Paged conversations, local search, reading preferences, tables and picture attachments |
| 2.64–2.85 | Picture preview, gallery and export, draft recovery during the session, formatted replies and local model search |
| 2.86–2.108 | Project creation, document review, long-message navigation, sidebar actions and draft protection |
| 2.109–2.130 | Project filters, artifact revision comparison, source previews and an expandable message box |
| 2.131–2.154 | Model filters, slash commands, question navigation, local feedback, saved-message search and responsive reply controls |

## What was checked

- The Windows launcher reported 64-bit Java 8 Update 321. The Java build checks class version 52 and verifies both dependency files.
- All 45 offline suites passed. Five new suites cover machine settings, matching, concurrency, signed exchanges, streaming, cancellation, memory allocation, relay cleanup and desktop controls. Earlier checks cover bundled font loading, multilingual text, zoom, saved reading choices, the gap in the icon and the fade to black. The tests use disposable data. They cover sending, streaming, canceling, retrying, editing, switching versions, restoring saved chats, loading projects and retaining the right draft.
- The native checks cover 790 × 568, 1274 × 816 and 3440 × 1440. Separate checks exercise narrower panels, search across a 305-message conversation, code and table formatting, and the revision editor. The [compact view](examples/compact.png), [chat](examples/chat.png), [search](examples/search.png) and [feedback](examples/feedback.png) examples use synthetic content.
- The optional browser checks exercise four themes, keyboard navigation and 13 viewport sizes. All 96 packaged web assets matched the build, including the fonts and updated icon. An earlier end-to-end run used the Java service and a local test model. Sending and retrying made two generation requests. Moving between versions and reloading restored the chosen answer without another generation.
- The review found that after a retry the browser could cut off a button at 320 pixels wide and the timestamp at 390 pixels. The controls now wrap and the timestamp stays with the model information. Both widths passed a new layout check and a repeat of the browser conversation.

## Limits and privacy

The Windows app keeps Oracle's local engine and features. Model behavior depends on the installed weights, available memory and model support for images and thinking controls. The optional browser and native app have different controls. Neither requires a hosted model account. Trinity remains a separate program.

**Web search starts enabled.** Check the displayed query before sending or switch search off. Local profiles and exports are unencrypted. Keep the local port private. Native project files and text artifacts open as readable text. When a project document contains only scanned pages, use text recognition before importing it.

In additional development checks, two existing Mac helpers answered a Windows status request. One served a test greeting with its loaded model and lent memory for a separate 26B model launch and reply. The concurrency check used a simulated matching model. These checks did not benchmark answer quality, exercise microphone or screen control, or install a Mac version of the Java app. The [setup guide](TESTING.md) distinguishes earlier model checks from the reproducible offline tests.
