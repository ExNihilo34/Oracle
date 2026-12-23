# Design notes · Oracle Native 4.0.3

The Windows client should answer three questions before a message leaves the composer. Which model will receive it? Could another machine or public service see it? What will remain on disk? Each decision below has a corresponding implementation or test.

## Safe concurrent search

The model retains a single screen tool with the existing permission checks. Public terms come from a physical approval in a separate native window. The local read-only endpoint returns three booleans. A separate HTTP client sends a single query to Bing. The excerpts render as inert text and never enter the model context. This follows the separation of external content and human approval described by [OWASP](https://genai.owasp.org/download/43299/?tmstv=1731900559#page=9).

The Windows panel uses [display affinity](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-setwindowdisplayaffinity). It checks protection before showing the form and clears the form if protection is lost. This Windows feature covers supported capture paths only. The controller also masks Oracle windows by title, refuses their input targets, and tags its own generated input. The panel rejects that tag and has no clipboard, link, chat or automation bridge.

## Windows 4.0.3 visual system

The circular brand mark is drawn from 112 rippled strands and baked into the app at release time. Static wave geometry and a seeded star field frame the mark. The centre below it stays clear for the title and model name. Small windows trade the long tool list for four labeled icons. In full chat the background illustration gives way to the conversation.

The window keeps native resize, minimize, maximize and snap behavior. The Windows 11 frame uses [documented DWM attributes](https://learn.microsoft.com/en-us/windows/win32/api/dwmapi/ne-dwmapi-dwmwindowattribute) outside high-contrast mode. The action menu uses [WPF menu templates](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/controls/contextmenu-styles-and-templates) with visible shortcuts.

## Keep the human in control

[Microsoft Research's human–AI interaction guidelines](https://www.microsoft.com/en-us/research/blog/guidelines-for-human-ai-interaction-design/) informed the model chooser, interruption and correction paths. A missing preferred model requires a new choice. A failed retry restores the earlier reply. Reusing a prompt or branching from a message lets the user change direction while keeping the original. Search terms are reviewed separately, and the app asks before continuing when no results arrive.

The design follows [Windows keyboard guidance](https://learn.microsoft.com/en-us/windows/apps/design/accessibility/keyboard-accessibility) and [command bar guidance](https://learn.microsoft.com/en-us/windows/apps/develop/ui/controls/command-bar). Frequent tasks stay visible. In tight spaces, the actions menu and keyboard shortcuts keep the alternatives reachable. Enter in conversation search flushes the pending filter before opening the first match. A narrow sidebar temporarily disables the obscured composer.

[W3C guidance on status messages](https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html) informed live announcements for changes of state, with no announcement per streamed fragment. [Guidance on motion](https://www.w3.org/WAI/WCAG22/Understanding/animation-from-interactions.html) informed the optional green rain, its Windows animation check and the still high-contrast alternative. These are design references. Assistive technology still needs testing with real users.

## Spend time on visible work

Microsoft describes [WPF container recycling](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/advanced/optimizing-performance-controls), [dispatcher responsiveness](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/advanced/threading-model) and [lighter drawing primitives](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/advanced/optimizing-performance-2d-graphics-and-imaging). The sidebar recycles rows and waits briefly before re-filtering. A message page renders up to 60 saved turns and search can land directly on an older page. This limits displayed controls. The active history still uses memory for the underlying records.

Network parsing and durable message writes run away from the UI thread. A dispatcher timer batches streamed changes. The reply starts as selectable text, then switches to inert formatted paragraphs and code blocks. The background reuses frozen drawings at the edges, leaving the reading column clear.

## Handle interruptions explicitly

The [WHATWG event-stream parsing rules](https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation) informed byte framing across network reads, comments, CR and LF endings and multi-line events. The parser checks the model and finish signal. A dropped connection cannot replay a chat submission. [HttpCompletionOption documentation](https://learn.microsoft.com/en-us/dotnet/api/system.net.http.httpcompletionoption?view=net-10.0) explains why response body time needs separate handling. The gateway sets both a total deadline and an idle limit.

[Windows job object limits](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-jobobject_basic_limit_information) informed the guard for a model server launched by the app. Shutdown targets the child process and the live smoke test checks release of its port. [Hugging Face cache layout](https://huggingface.co/docs/huggingface_hub/guides/manage-cache) and [LM Studio model imports](https://lmstudio.ai/docs/app/advanced/import-model) informed bounded discovery. The picker avoids linked folders, ambiguous vision files and incomplete model sets. Manual selection remains available.

## Keep the full workspace separate

[WebView2 security guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/security) and [WebView2 threading guidance](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/threading-model) informed origin checks, disabled host objects, permission deferrals and rechecking the active document before honoring an approval. A temporary workspace fixture exercises routing, reconnects and draft retention independently of native chat. Native settings and messages use a separate v4 folder. A v1 chat can only be continued by creating a copy.
