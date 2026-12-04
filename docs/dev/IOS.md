# Oracle for iPhone (ios/)

A native SwiftUI app that talks to the Oracle server on the PC over the same HTTP API as the web
app (docs/API.md). Same understated Matrix-inspired look (design tokens in WEB_UI.md), same
Claude-app-style flow.

## Project

```
ios/Oracle.xcodeproj/project.pbxproj    hand-written, Xcode 16+ format (objectVersion 77) using
                                        PBXFileSystemSynchronizedRootGroup for the Oracle/ folder,
                                        one iOS app target "Oracle", bundle id com.exnihilo34.oracle,
                                        iOS 17.0+, iPhone + iPad, Swift 5 language mode (Swift 6 OK),
                                        automatic signing, DEVELOPMENT_TEAM empty (user picks it).
ios/Oracle/OracleApp.swift              @main App
ios/Oracle/Info.plist (or generated keys in build settings: INFOPLIST_KEY_*)
ios/Oracle/Assets.xcassets              AppIcon (1024 single-size), AccentColor (#3DD68C)
ios/Oracle/...                          sources (see below)
ios/project.yml                         optional XcodeGen spec mirroring the project (fallback)
ios/README.md                           plain-English install steps (see "Getting it onto the iPhone")
```

No third-party packages. Must build with
`xcodebuild -project ios/Oracle.xcodeproj -scheme Oracle -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO build`
(CI runs this on a `macos-26` GitHub runner, manually or on version tags only, because macOS
minutes are expensive). A shared scheme lives at
`ios/Oracle.xcodeproj/xcshareddata/xcschemes/Oracle.xcscheme`.

## Features (v1.0.0)

* **Connect screen** (first launch or after sign-out): faint falling-glyph background, logo, fields for
  *Server address* (e.g. `https://kathr-ftis.tail1234.ts.net`) and *Pairing code*, plus **Scan
  QR code** (VisionKit `DataScannerViewController` when supported; parses the pairing URL
  `<server>/#pair=ABCD-EFGH` into both fields). Calls `POST /api/pair` with `kind: "app"` and the
  device name (`UIDevice.current.name`). Stores server URL in UserDefaults and the token in the
  Keychain (`kSecClassGenericPassword`, accessible after first unlock). Friendly errors: "Can't reach
  your PC. Is Oracle running and Tailscale on?", "That code didn't work or expired. Make a new one
  in Oracle → Settings → Connect iPhone."
* **Chats list** (sidebar/drawer like the Claude app: `NavigationSplitView` on iPad, a slide-in
  drawer or list on iPhone): New chat button, search, Starred + Recents grouped by date,
  swipe actions (Star, Rename, Delete), pull to refresh, a pulsing dot on chats being generated.
* **Chat screen**: messages as in the web app (user bubbles right, assistant full-width
  markdown via `AttributedString(markdown:options:)` with `.inlineOnlyPreservingWhitespace`
  fallback plus a small custom block parser for headings, lists, code blocks (monospace, copy
  button, horizontal scroll) and tables (simple grid)); collapsible "Thinking" section;
  context menu Copy / Retry; stats line. Streaming via `GET /api/chats/{id}/stream` using
  `URLSession.bytes(for:)` + `lines`, parsing `data:` lines into `StreamEvent`; resumes on
  `scenePhase == .active` and after errors with backoff. Empty-state greeting + suggestion chips.
* **Composer**: multi-line `TextField(axis: .vertical)`, `+` button with `PhotosPicker` for
  images when the model supports vision (downscale to ≤ 1600 px JPEG 0.8, send as data URLs),
  model picker menu (current model, list from `/api/models`, progress while loading; select →
  `POST /api/models/select`), Send/Stop button, haptics on send.
* **Status**: a status pill in the toolbar from `GET /api/events` (model name, loading %, server
  state); reconnecting banner.
* **Settings sheet**: server address, signed-in device name, Sign out (calls `/api/logout`,
  clears Keychain), model list with Unload, About (version).
* **Look** (top priority: it must feel like a polished, professional App Store app, as calm and
  precise as the Claude app): use the exact design tokens and brand rules from
  docs/dev/WEB_UI.md ("Design tokens", "Brand") via a `Theme` enum of `Color(hex:)` constants;
  dark appearance forced (`.preferredColorScheme(.dark)`); SF Pro (system font) everywhere with
  Dynamic Type; `.monospaced()` only for the wordmark, stats line, quant/size labels and code;
  SF Symbols for all icons (one weight, `.medium`); native components (List, Menu, sheets with
  detents, `.searchable`, swipe actions, `ContentUnavailableView` for empty states) styled with
  the tokens so it feels native, not like a web page; bars use `.toolbarBackground(.visible)` with
  the background token; accent only on primary actions, the send button, toggles, links and the
  current-model check. No glows, neon text or scanlines. The quiet falling-glyph background
  (`TimelineView(.animation(minimumInterval: 1/24))` + `Canvas`, ≈ 6–8% visibility, faded behind
  the centre) appears only on the Connect screen, paused under Reduce Motion. The new-chat greeting
  uses the same brief "decode" reveal as the web app (instant under Reduce Motion). Haptics: light
  impact on send, success notification on pairing.
* Networking: one `APIClient` actor; base URL normalisation (adds https:// if missing, strips
  trailing slash and `#pair=` fragments); JSON with camelCase keys; ISO 8601 dates with fractional
  seconds tolerant decoding; 401 → back to the Connect screen.
* ATS: HTTPS `*.ts.net` works without exceptions. For plain-HTTP fallback addresses
  (`http://100.x.y.z:8484`, LAN IPs) use an `Info.plist` kept OUTSIDE the synchronized `Oracle/`
  folder (e.g. `ios/Oracle-Info.plist`, referenced by `INFOPLIST_FILE`, merged with the generated
  keys) containing `NSAppTransportSecurity` → `NSAllowsLocalNetworking` = YES and
  `NSExceptionDomains` for the CIDR ranges `100.64.0.0/10`, `192.168.0.0/16`, `10.0.0.0/8`,
  `172.16.0.0/12`, each with `NSExceptionAllowsInsecureHTTPLoads` = YES (iOS 17+ needs explicit
  IP/CIDR exceptions; do NOT add `NSAllowsArbitraryLoads`: it is ignored when other ATS keys are
  present). Plus `NSLocalNetworkUsageDescription` ("Oracle connects to your PC on your home
  network.") and `NSCameraUsageDescription` ("Scan the pairing QR code shown by Oracle on your
  PC."). The system may deny the first local-network request while it asks permission: retry.
* SSE parsing: `AsyncLineSequence` drops empty lines, so treat every `data:` line as one complete
  event (the server sends single-line JSON events).

## Getting it onto the iPhone (README content)

* Needs a Mac with Xcode 26 or 27 (Jake's Mac mini arrives Dec 8-15). Xcode 27.2 can also pair
  the iPhone over Wi-Fi from its Device Hub.
* Free: open `ios/Oracle.xcodeproj`, Xcode → Settings → Accounts → add Apple ID, select the
  "Personal Team" under Signing & Capabilities, plug in the iPhone, enable Developer Mode on the
  iPhone (Settings → Privacy & Security → Developer Mode), press Run. Apps signed this way stop
  opening after 7 days; reconnect and press Run again to refresh.
* Paid ($99/year Apple Developer Program): install via TestFlight or keep builds for a year; ask
  before paying.
* Until then (and always as a backup): the Home Screen web app.
