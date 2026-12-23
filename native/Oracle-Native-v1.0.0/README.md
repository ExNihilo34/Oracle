# Oracle Native v1.0.0

This is the primary desktop development line for Windows and Apple Silicon. Choose the workspace to keep using the familiar Oracle interface, shared projects and locally configured tools. Choose the separate native chat view for a direct conversation with a model. This release keeps the existing service for advanced functionality.

| Computer | Package | Runtime and instructions |
| --- | --- | --- |
| Windows x64 | [Download Windows](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-native-v1.0.0/native/packages/Oracle-Windows-v1.0.0-x64.zip) | [.NET 10 Desktop and WebView2](windows/README.md) |
| Apple Silicon | [Download Mac](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-native-v1.0.0/native/packages/Oracle-Mac-v1.0.0-arm64.zip) | [macOS 14 or newer](macos/README.md) |

Download the [matching checksums](https://github.com/ExNihilo34/Oracle/tree/oracle-native-v1.0.0/native/packages) and compare locally. The Windows application is unsigned. The Mac app carries an ad hoc signature and is not notarized. Use a source build if local policies require it.

## Workspace

![Oracle workspace using synthetic sample information](examples/workspace.png)

Windows hosts the local workspace with WPF and WebView2. macOS uses SwiftUI and WKWebView. Start the existing Oracle 3.5+ service on this computer. The service still handles projects, models, tools, machine pairing, Council, microphone and screen features. Local permissions and backend availability determine which controls work. The package contains no user data or model files.

## Direct chat

![Windows native vision layout using test data](examples/windows.png)

Switch with Ctrl+Shift+D on Windows or ⌘2 on Mac. Chat history for this view stays separate on each computer. Choose a working local endpoint and a model with the right capabilities. Review search terms and machine sharing before using sensitive material.

## Verification and maintenance

Windows checks cover the native client, layout at multiple widths and an isolated WebView2 workspace. Mac checks cover Swift behavior, signature verification, connection to the live local service and desktop integration. The validation run did not perform a new pairing, live screen control, microphone recording or a multi-model Council run. See [Java reference](JAVA-REFERENCE.md) for behavior to preserve in later builds.
