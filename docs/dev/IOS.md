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
ios/Oracle/App/OracleApp.swift          @main App (with AppModel and ChatController)
ios/Oracle-Info.plist                   next to the project, outside the synchronized folder: only
                                        the App Transport Security exceptions (see "ATS" below);
                                        every other key comes from INFOPLIST_KEY_* build settings
ios/Oracle/Assets.xcassets              AppIcon (1024 single-size), AccentColor (#3DD68C)
ios/Oracle/...                          sources: Networking/, Design/, Views/, Support/
ios/project.yml                         XcodeGen spec mirroring the project (to regenerate it)
ios/README.md                           plain-English install steps (see "Getting it onto the iPhone")
```

No third-party packages. Must build with
`xcodebuild -project ios/Oracle.xcodeproj -scheme Oracle -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO build`
(CI runs this on a `macos-26` GitHub runner: for pushes and pull requests that change `ios/`,
for every version tag, where the release waits for it, and by hand. The job fails unless this
committed project builds). The app has no automated tests yet: there is no XCTest target. A
shared scheme lives at
`ios/Oracle.xcodeproj/xcshareddata/xcschemes/Oracle.xcscheme`.

## Features

* **Connect screen** (first launch or after sign-out): faint falling-glyph background, logo, fields for
  *Server address* (e.g. `https://my-pc.tail1234.ts.net`) and *Pairing code*, plus **Scan
  QR code** (VisionKit `DataScannerViewController` when supported; parses the pairing URL
  `<server>/#pair=ABCD-EFGH` into both fields). Calls `POST /api/pair` with `kind: "app"` and the
  device name (`UIDevice.current.name`). Stores server URL in UserDefaults and the token in the
  Keychain (`kSecClassGenericPassword`, accessible after first unlock). Friendly errors: "Can't reach
  your PC. Is it on and awake, Oracle running and Tailscale on?", "That code didn't work or expired.
  Make a new one in Oracle → Settings → Connect iPhone."
* **Chats list** (sidebar/drawer like the Claude app: `NavigationSplitView` on iPad, a slide-in
  drawer or list on iPhone): New chat button, search, Starred + Recents grouped by date,
  swipe actions (Star, Rename, Delete), pull to refresh, a pulsing dot on chats being generated.
* **Chat screen**: messages as in the web app (user bubbles right, assistant full-width
  markdown via `AttributedString(markdown:options:)` with `.inlineOnlyPreservingWhitespace`
  fallback plus a small custom block parser for headings, lists, code blocks (monospace, copy
  button, horizontal scroll) and tables (simple grid)); collapsible "Thinking" section;
  context menu Copy / Retry; stats line; a quiet note under a reply the PC marks `truncated`
  (cut off because the model's context filled up). Streaming via `GET /api/chats/{id}/stream` using
  `URLSession.bytes(for:)`, split into lines at LF by `SSELineParser` (never `bytes.lines`), parsing
  `data:` lines into `StreamEvent`; resumes on `scenePhase == .active` and after errors with backoff.
  A reply being written flows in letter by letter (`Support/Typewriter.swift`: the web app's
  pacing with the same constants, see WEB_UI.md; `ChatController.visibleMessages` is what the
  list shows). Shown at once instead: what a snapshot holds, everything after Stop, with Reduce
  Motion, and when the app was not in front.
  Empty-state greeting + suggestion chips.
* **Composer**: multi-line `TextField(axis: .vertical)`, `+` button with `PhotosPicker` for
  images when the model supports vision (downscale to ≤ 1600 px JPEG 0.8, send as data URLs),
  model picker menu (current model, list from `/api/models`, progress while loading; select →
  `POST /api/models/select`), Send/Stop button, haptics on send.
* **Status**: a status pill in the toolbar from `GET /api/events` (model name, loading %, server
  state); reconnecting banner.
* **Settings sheet**: server address, signed-in device name, Sign out (calls `/api/logout`,
  clears Keychain; if the PC can't be reached, the Connect screen says to remove the iPhone on
  the PC), model list with Unload, About (version).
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
  seconds tolerant decoding; 401 → back to the Connect screen. Both URLSessions refuse cookies;
  the token lives in the Keychain only and is sent as `Authorization: Bearer` (the gateway hands
  the `oracle_token` cookie to browsers only).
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
* SSE parsing: split the byte stream at LF only (`SSELineParser`). `AsyncLineSequence` also splits
  at U+0085/U+2028/U+2029, which JSON may carry unescaped (the gateway escapes them since 1.0.1,
  for apps built from 1.0.0). Every `data:` line is one complete event.

## Getting it onto the iPhone (README content)

* Needs a Mac with Xcode 26 or 27. Xcode 27.2 can also pair
  the iPhone over Wi-Fi from its Device Hub.
* Free: open `ios/Oracle.xcodeproj`, Xcode → Settings → Accounts → add Apple ID, select the
  "Personal Team" under Signing & Capabilities, plug in the iPhone, enable Developer Mode on the
  iPhone (Settings → Privacy & Security → Developer Mode), press Run. Apps signed this way stop
  opening after 7 days; reconnect and press Run again to refresh.
* Paid ($99/year Apple Developer Program): installed from Xcode the app keeps working for a
  year; installed through TestFlight each build lasts 90 days. Not needed for everyday use.
* Until then (and always as a backup): the Home Screen web app.
