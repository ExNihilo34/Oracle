# Design decisions in Oracle 4.4.0

## Windows updates and local inference

The [GitHub Releases API](https://docs.github.com/en/rest/releases/releases) distinguishes draft and prerelease versions. The [release assets API](https://docs.github.com/en/rest/releases/assets) supplies size, download location and digest. Check the stable Windows tag format, exact asset names, safe HTTPS redirects and a separate SHA-256 file. Also compare the asset digest when present. A checksum detects file changes but does not independently sign a publisher. Recheck the seven installed files before switching. Never update the service from this feed. The updater is the only automatic GitHub request and can be switched off.

The [llama.cpp server reference](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) describes model properties and the OpenAI-compatible response stream. Use reported context when available, keep the newest complete exchanges and allow one smaller request only after a definite context rejection. Activity during reasoning extends a stream without storing the reasoning. A disconnect is never a reason to send a second request.

No application dependency was added. The optional service tests ran in a disposable folder with Python 3.15, pytest 9.2.0, pytest-asyncio 1.5.0, aiohttp 3.14.5, Pillow 13.0.0, segno 1.6.6, pypdf 7.4.2, truststore 0.10.5 and tzdata 2026.6.

## Independent library refresh

The older startup path waited for chats, project metadata and model status before making local history useful. The new coordinator delivers each completed source on the owning UI thread, coalesces a burst into one trailing read, and drops snapshots invalidated by a local edit. The design follows Microsoft’s [WPF threading model](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/advanced/threading-model) and [asynchronous task patterns](https://learn.microsoft.com/en-us/dotnet/standard/asynchronous-programming-patterns/consuming-the-task-based-asynchronous-pattern). Progress and cancellation are tested through delayed, failed and overlapping reads. The [task cancellation guidance](https://learn.microsoft.com/en-us/dotnet/standard/parallel-programming/task-cancellation) also informs shutdown and request lifetime handling.

## Windows owns the interface

The main window, model picker, history, conversation renderer, search and service controls use WPF. The shared Oracle process provides structured data and inference. It does not supply a document, script or user interface to this application. The dependency lock contains no external packages.

A source check rejects known embedded-browser references and web application assets. [MSBuild target ordering](https://learn.microsoft.com/en-us/visualstudio/msbuild/target-build-order) lets the project invoke it before compilation. Build and packaging scripts also inspect the application output. The packaging allowlist contains only the executable, its application assembly, two runtime manifests, the guide and font notices. This check covers common accidental regressions. Review new dependencies and launch paths as part of every change.

## One window, several sources

A service identifier denotes a shared conversation, an empty service identifier denotes a draft and a missing one denotes a local conversation. The service record is never serialized through local conversation storage. Only the default, empty-query sidebar filters out conversations with a project ID. The complete index remains available for search, the project page, pins and the All chats collection. A chat without an assigned project stays visible even if its title mentions a project. Search joins title and project matches with service search IDs and local message matches. Drafts belong to a conversation, independent of its recycled visual row. Only selected service conversations need a full transcript.

The history list uses [WPF container recycling](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/advanced/optimizing-performance-controls). The fixture exercises a 2,500-item collection at small window sizes. Conversation rendering is paged separately. A project grid adapts to its measured width and keeps its own filter.

## Motion and control

The welcome O uses WPF transforms and gradient rotation on retained drawings. The mark expands and settles over 7.2 seconds, with a 2.2% change either side of its original size. A frozen radial gradient brightens behind the mark as its two glints trace the woven edge. The clocks target 30 frames per second and change drawing properties without resizing the layout. The smaller navigation mark stays still. We release [animation clocks](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/graphics-multimedia/animation-and-timing-system-overview) on a hidden or minimized surface and respect disabled Windows animation and high contrast.

Delphi telemetry refreshes only while the panel is visible. Startup management is separate from telemetry. The one-shot helper checks machine identity and local Oracle access. The Windows command fixes its executable, host syntax, helper path and operation, using [OpenSSH strict host verification and noninteractive options](https://man.openbsd.org/ssh_config). Neither the helper nor its connection details are required for the read-only dashboard.

## Concurrency limits

The service manages projects, models and chat tool permissions. The client confirms the selected model, rejects a pending or queued chat, validates permission changes before submission and follows the acknowledged reply. It does not silently retry a failed send. The separate public search window does not place results into the active screen-control conversation.

The service API cannot atomically compare chat state and submit a reply in one call. Changes by a second client in that interval can still race with a send. The UI explains the scope of tool access and offers permission reset. A future service protocol should bind permissions and cancellation to an individual request on the server.

## Confirming the destination

Service chats reuse the same restricted loopback client. Model settings, permission changes and tests check Oracle's version and local access before submitting a change. Emergency Stop stays direct. These checks help avoid contacting an unintended local service. They cannot establish cryptographic identity. A fresh comparison of the current model, machine, helper plan and linked status reduces accidental resends to a changed destination. The remaining race between service calls needs a server-side contract. The service defines an explicit null location as local inference when linked, so the interface identifies the shared conversation separately.

The implementation follows Microsoft's [HTTP client lifetime guidance](https://learn.microsoft.com/en-us/dotnet/fundamentals/networking/http/httpclient-guidelines) and [guidance on avoiding automatic retries for writes](https://learn.microsoft.com/en-us/dotnet/core/resilience/http-resilience). Oracle rejects [duplicate JSON fields](https://learn.microsoft.com/en-us/dotnet/api/system.text.json.jsondocumentoptions.allowduplicateproperties?view=net-10.0) when deciding whether to trust an answer. The service's gateway/linked.py, gateway/server.py and app.py define location, chat and pointing test behavior.

## Desktop checks that leave the keyboard alone

A hidden launch flag from a caller does not prevent an application from activating its own window. The Windows installation check exits before the profile mutex and activation paths. It creates an empty temporary profile, loads the actual view and renders it in memory. The check fails if a native window handle is created. Optional library checks are read-only. The regular desktop application still opens visibly. See Microsoft's [window activation behavior](https://learn.microsoft.com/en-us/dotnet/api/system.windows.window.showactivated?view=windowsdesktop-10.0) and [rendering a WPF visual](https://learn.microsoft.com/en-us/dotnet/desktop/wpf/graphics-multimedia/how-to-encode-a-visual-to-an-image-file).

## Speed profiles and scope

The installed Windows b13560 CUDA engine supports --spec-type ngram-simple, draft bounds, thread budgets and prompt caching. The [llama.cpp speculative decoding guide](https://github.com/ggml-org/llama.cpp/blob/master/docs/speculative.md) describes using token history without a second model. The [server reference](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) defines streaming and engine controls. Only fixed options go to the application-owned offline child. No model identifiers, arguments, credentials or paths come from benchmark files. No remote work is enabled by picking a preset.

The Windows test uses a [Qwen 2.5 1.5B Instruct Q4_K_M GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/main/qwen2.5-1.5b-instruct-q4_k_m.gguf) fixture. It is separate from the optional Gemma vision test. Put that exact file under windows/.build/speed-fixture to run the --live-speed-qwen opt-in layout test. Both the engine and test file are checked against known SHA-256 values. Neither is distributed with the desktop client.

## Tool requests and connection loss

The service defines each question in oracle/schema.py and checks its identity in oracle/gateway/server.py, oracle/app.py and oracle/workfolders.py. Programs always ask once. The Windows client retrieves the pending step again immediately before giving an answer, submits only the requested decision and question ID, and disables repeats after an uncertain delivery. It refreshes reads after a brief outage using a bounded delay. Stop still works at chat level in the service, so an update between the final check and a stop cannot be ruled out.

## Opening the intended version

A single [named mutex](https://learn.microsoft.com/en-us/dotnet/api/system.threading.mutex.-ctor?view=net-10.0) still guards each shared profile across releases. A second launch uses [EventWaitHandle.TryOpenExisting](https://learn.microsoft.com/en-us/dotnet/api/system.threading.eventwaithandle.tryopenexisting?view=net-10.0) to signal only an existing window of the requested version. The compatibility listeners accept older launchers without requiring process enumeration, looking at window titles or closing other windows.

## Shared reply delivery

The Windows client reads the structured event stream defined in oracle/schema.py, oracle/gateway/server.py and oracle/chats.py. It uses the [.NET server-sent event parser](https://learn.microsoft.com/en-us/dotnet/api/system.net.serversentevents.sseparser?view=net-10.0) and a size-limited stream. The [HTTP completion guidance](https://learn.microsoft.com/en-us/dotnet/api/system.net.http.httpcompletionoption?view=net-10.0) explains why the reply body needs a separate cancellation deadline after the headers arrive. Incoming text is provisional. A missing stream, mismatched message, tool step or completed event returns to a checked chat read. An event cannot submit a decision. The parser and its size limit are shared with the local speed test. No library was added.
