# Oracle Native 4.0.3 · Windows

[Download for Windows x64](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-native-v4.0.3/native/packages/Oracle-Windows-v4.0.3-x64.zip) · [SHA-256](../packages/Oracle-Windows-v4.0.3-x64.zip.sha256) · [Getting started](windows/README.md) · [Review](REVIEW.md) · [Design and research](DESIGN-RESEARCH.md)

Oracle 4 is the primary Windows desktop client. It uses WPF for chat, model selection, history, images, settings and monitoring. The optional WebView2 window connects to the existing Oracle 3.x workspace for tools and shared projects. The service, Mac, phone and Java versions retain their own release numbers.

![Native chat with a local model selected](examples/home-1280.png)

## Windows 4.0.3

Open **Workspace → Parallel search** to review a public query and launch a single Bing lookup immediately or when the next screen task begins. The protected native panel keeps web text away from screen actions. A fresh chat with screen control enabled also offers this panel in the **+** menu. The service still requires physical approval for desktop actions.

This feature requires **Oracle workspace service 3.6.2** from this revision. The desktop ZIP is the Windows client. The service source lives in the repository root. Windows service builds use Python 3.12, the dependencies in requirements-dev.txt constrained by requirements-lock.txt, and PyInstaller with packaging/oracle.spec. Keep the service executable with its matching _internal directory.

The service tests Qwen with the same sampling settings used for real actions. It requires at least seven of nine valid clicks using one consistent coordinate system. It never clicks the desktop during the test.

[Parallel search preview](examples/parallel-search.png) · [How to use both tools](windows/README.md#search-while-oracle-controls-the-screen)

## More controls

- Press **Ctrl+Shift+P** to find an action by name or shortcut. Press **F11** to focus on the conversation. Use **Ctrl +**, **Ctrl −** and **Ctrl 0** to change or reset text size.
- Drop a local photo or text file onto the composer. Review the content before sending. Start writing the next draft while a reply streams. It stays unsent until you send it.
- Inspect CPU and memory trends in **Ctrl+J**. The **Ctrl+M** library recognizes the running model and its photo mode. When replacing a running model, Oracle checks the local files first.

[Quick actions](examples/palette-all-650.png) · [Focus mode](examples/focus-1280.png) · [Session monitor](examples/monitor-580.png) · [Photo drop](examples/drop-photo-478.png)

The new luminous ring, quiet background waves and brighter keyboard focus bring the Oracle theme into the native client. On tall displays the welcome panel and composer stay together. In short windows, four compact tools leave room for saved conversations. Opening a conversation restores the full reading area.

[Code example](examples/code-1280.png) · [Compact sidebar](examples/sidebar-478.png) · [Settings](examples/settings-530.png)

The Windows 4.0 releases share the v4 profile. Close the earlier 4.0 window before starting the patch. Your settings and saved chats stay where they are.

## What changed in 4.0

- See available models and whether they accept photos. Load a local GGUF with a compatible vision projector, check the memory estimate, monitor a session and unload it.
- Search across titles, messages and model names. Find a message inside a chat, branch from it, pin a conversation or archive it. Earlier Windows v1 chats open read-only.
- Preview text from a local file, insert an excerpt and review the draft. For a conversation that should stay out of native history, choose Temporary.
- Keep reading a long reply without being pulled to the bottom. Stop a response, keep partial text, retry without losing the draft, or export a plain text transcript.
- Open the full workspace when you need the service's other tools. Return to native chat even if the service goes offline.

[Model selection](examples/choose-1280.png) · [Narrow window](examples/compact-478.png). Screenshots use synthetic examples.

## Build and test

Use Windows x64, PowerShell 7.2 or newer, a .NET SDK with the .NET 10 Windows Desktop targeting and app host packs, and the .NET 10 Desktop Runtime. In a full checkout, run from this directory.

```powershell
Set-Location windows
./Build.ps1
./Package.ps1 -OutputRoot (Join-Path $env:TEMP "Oracle-output-v4.0.3")
```

The build pins the WebView2 SDK, checks its package digest, uses a local NuGet feed, runs the core and offscreen WPF tests and publishes to `windows/dist/Oracle-Windows-v4.0.3`. The first build fetches the SDK package. Use `-Offline` after caching it in `.build/feed`. The packaging script uses a new output location, validates the application inventory, writes versioned source and program ZIPs, verifies their contents and extracts the client. Existing final targets are protected.

Optional integration tests extend the normal build.

- `./Build.ps1 -Offline -TestHost` uses Node.js, the WebView2 Runtime, the repository's web assets and an isolated loopback fixture on port 19483.
- `./Build.ps1 -Offline -TestGemma` requires the specifically qualified b13560 CUDA engine and Gemma 4 E4B Q4_K_M with vision installed locally. The test uses a generated image and a temporary profile.
- To exercise both, combine the two flags. Neither the model files nor the engine ships in the ZIP.

### Rebuilding the artwork

The committed icon and PNG are part of the source. After changing the procedural geometry, run `dotnet run --project tests/Layout/Layout.csproj --configuration Release -- --render-brand` from the Windows source directory after the initial build. Run the regular build again to embed the refreshed assets.

## Source map

| Area | Starting point |
| --- | --- |
| Process, profile and workspace | App.xaml.cs, OracleService.cs, Workbench.cs |
| Protected public lookups | ParallelSearchWindow.cs, src/ParallelLookup.cs, tests/ParallelLookupChecks.cs |
| Window and theme | MainWindow.xaml, App.xaml, Orbit.cs, Rain.cs |
| Connections, attachments and requests | ChatConnection.cs, ChatMedia.cs, MessageExchange.cs |
| History and rendering | ChatHistory.cs, MessageDisplay.cs, MessageSearch.cs |
| Storage, model discovery and transport | src/Workspace.cs, src/ModelLibrary.cs, src/LocalServer.cs, src/Gateway.cs |
| Regression suites | tests, tests/Layout, tests/Host |

See [Java compatibility notes](JAVA-REFERENCE.md) for the legacy integration checklist. Keep credentials, profiles, work documents, model files and local caches outside release archives.
