# Oracle Native v1.0.0-preview.1

Two native desktop clients for reviewing Oracle on Windows and Apple Silicon. They keep their conversations separate from each other and from older Oracle profiles. The existing local inference services handle model generation.

| Platform | Download | Runtime | Guide |
| --- | --- | --- | --- |
| Windows x64 | [ZIP](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-native-v1.0.0-preview.1/native/packages/Oracle-Windows-v1.0.0-preview.1-x64.zip) · [SHA-256](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-native-v1.0.0-preview.1/native/packages/Oracle-Windows-v1.0.0-preview.1-x64.zip.sha256) | C# and WPF, .NET 10 Desktop Runtime | [Windows](windows/README.md) |
| macOS 14+ on Apple Silicon | [ZIP](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-native-v1.0.0-preview.1/native/packages/Oracle-Mac-v1.0.0-preview.1-arm64.zip) · [SHA-256](https://github.com/ExNihilo34/Oracle/raw/refs/tags/oracle-native-v1.0.0-preview.1/native/packages/Oracle-Mac-v1.0.0-preview.1-arm64.zip.sha256) | Swift and SwiftUI | [Mac](macos/README.md) |

## Try the preview

1. Start your local model service. The Windows client can detect [Oracle Java v2.157.0](../../java/Oracle-Java-v2.157.0/README.md) on port 18484 or start an installed llama.cpp executable and a GGUF model you select. The Mac client connects to the existing local Oracle server on port 8484 by default. Neither package contains model weights or server credentials.
2. Extract the archive. Keep all the Windows files in one folder or move the Mac app to Applications. The Windows build is unsigned. The Mac build is ad-hoc signed for local review and has no Apple notarization. The source guides include local build instructions.
3. Choose a model. Ask a question and try stopping a reply. Web search starts enabled. You can review the public terms first or skip the search. Only approved public terms go to Bing. Search results are provided to the selected model.
4. Reopen a saved conversation and check its history. The preview stores its own history locally in plaintext. Use the existing app for older chats and advanced features.

## Windows

![Windows preview with a synthetic model](examples/windows.png)

## Mac

![Mac preview with a synthetic model](examples/mac.png)

## Coverage and limits

Both builds support streaming text, model selection, chat history, search, code display and cancellation. Windows can manage borrowing through the Java Machines service. Mac shows a summary and opens the server for advanced controls. These are native client previews. Projects, file attachments, vision, voice, device pairing, Council and screen control still require the existing Oracle applications. The local servers and distributed compute engine remain separate components.

Offline checks covered network requests, streamed replies, interrupted responses, storage and synthetic layouts. Live tests used short synthetic greetings and a public search query on Windows x64 and a Mac mini with Apple Silicon. There was no long-running benchmark or deployment test on another Mac. An available helper does not guarantee faster replies.

The program directories, shortcuts and saved conversations of existing editions can coexist with these versioned builds. To remove a preview, quit it and remove only its versioned program folder or Mac app. Its profile stays on disk. See each platform guide for the profile location.
