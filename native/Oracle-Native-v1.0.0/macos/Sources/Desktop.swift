import SwiftUI
import AppKit
import WebKit
import AVFoundation
import UniformTypeIdentifiers

@MainActor final class VoiceReader: NSObject, ObservableObject, AVSpeechSynthesizerDelegate {
    static let shared = VoiceReader()
    @Published private(set) var active: UUID?
    private let speech = AVSpeechSynthesizer()
    private var utterance: AVSpeechUtterance?

    override init() {
        super.init()
        speech.delegate = self
    }

    func read(_ id: UUID, _ text: String) {
        let same = active == id
        stop()
        guard !same && !text.isEmpty else { return }
        let item = AVSpeechUtterance(string: text)
        active = id
        utterance = item
        speech.speak(item)
    }

    func stop() {
        active = nil
        utterance = nil
        speech.stopSpeaking(at: .immediate)
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        let id = ObjectIdentifier(utterance)
        Task { @MainActor [weak self] in
            guard let self, let current = self.utterance, ObjectIdentifier(current) == id else { return }
            self.active = nil
            self.utterance = nil
        }
    }
}

struct SpeakControl: View {
    let turn: Exchange
    @ObservedObject private var reader = VoiceReader.shared
    var body: some View {
        let reading = reader.active == turn.id
        IconAction(reading ? "stop.circle.fill" : "speaker.wave.2", reading ? "Stop reading" : "Read aloud") {
            reader.read(turn.id, turn.answer)
        }
    }
}

@MainActor enum NativeFiles {
    static func choose(for store: ChatStore) {
        guard !store.importing && !store.generating && store.compatible else { return }
        let chat = store.archive.selected
        let panel = NSOpenPanel()
        panel.title = "Attach a picture – Oracle"
        panel.allowedContentTypes = [.png, .jpeg, .heic, .webP]
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.resolvesAliases = false
        if panel.runModal() == .OK, let url = panel.url, chat == store.archive.selected { store.attach(url) }
    }

    static func export(_ store: ChatStore) {
        guard let chat = store.current, !chat.exchanges.isEmpty, !store.generating else { return }
        let panel = NSSavePanel()
        panel.title = "Export Native Chat as Markdown – Oracle"
        panel.nameFieldStringValue = WorkspacePolicy.fileName(String(chat.title.prefix(35))) + ".md"
        panel.isExtensionHidden = false
        guard panel.runModal() == .OK, let url = panel.url, url.isFileURL else { return }
        do { try chat.markdown().write(to: url, atomically: true, encoding: .utf8) }
        catch {
            let errorPanel = NSAlert()
            errorPanel.window.title = "Export – Oracle"
            errorPanel.messageText = "Couldn’t export this chat."
            errorPanel.informativeText = "Choose a writable folder and try again."
            errorPanel.runModal()
        }
    }
}

private struct OraclePage: NSViewRepresentable {
    let view: WKWebView
    func makeNSView(context: Context) -> WKWebView { view }
    func updateNSView(_ nsView: WKWebView, context: Context) {}
}

struct Desktop: View {
    @ObservedObject var portal: Portal
    @ObservedObject var store: ChatStore
    @ViewState private var serverSettings = false
    @ViewState private var confirmReload = false

    var body: some View {
        Group {
            if portal.native {
                Workspace(store: store).environmentObject(portal)
            } else {
                VStack(spacing: 0) {
                    workspaceBar
                    Matrix.edge.frame(height: 1)
                    ZStack {
                        if let web = portal.web, portal.issue == nil {
                            OraclePage(view: web).id(ObjectIdentifier(web))
                        }
                        if !portal.ready { connection }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
        }
        .background(Matrix.black.ignoresSafeArea())
        .foregroundStyle(Matrix.ink).tint(Matrix.green)
        .preferredColorScheme(.dark)
        .frame(minWidth: 880, minHeight: 650)
        .onAppear { portal.start(store.endpoint) }
        .onReceive(NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification)) { event in
            guard let window = event.object as? NSWindow, window.level == .normal else { return }
            let safeTitle = WorkspacePolicy.windowTitle(window.title)
            if window.title != safeTitle { window.title = safeTitle }
        }
        .onChange(of: store.endpoint) { _, endpoint in portal.changed(endpoint) }
        .onChange(of: portal.native) { _, _ in VoiceReader.shared.stop() }
        .onChange(of: store.archive.selected) { _, _ in VoiceReader.shared.stop() }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            portal.reconnectIfNeeded()
        }
        .onReceive(NotificationCenter.default.publisher(for: .oracleConnection)) { _ in
            if !store.generating { serverSettings = true }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in
            store.shuttingDown()
            portal.discard()
            VoiceReader.shared.stop()
        }
        .sheet(isPresented: $serverSettings) {
            ServerSetup(initial: store.endpoint) { endpoint in
                let changed = endpoint != store.endpoint
                store.configure(endpoint)
                if changed { portal.changed(endpoint) }
                if endpoint.service == .oracle { portal.show(endpoint) }
                else { portal.useNative() }
            }
        }
        .alert("Reconnect to Oracle?", isPresented: $confirmReload) {
            Button("Cancel", role: .cancel) {}
            Button("Reconnect") { portal.connect() }
        } message: {
            Text("The workspace will reload. Finish voice input and save any drafts first.")
        }
    }

    private var workspaceBar: some View {
        HStack(spacing: 9) {
            Circle().fill(portal.ready ? Matrix.green : Matrix.quiet).frame(width: 7, height: 7)
            Text(portal.ready ? portal.identity : "Oracle").font(Matrix.mono(14))
            Text("·  127.0.0.1:\(store.endpoint.port.description)").font(Matrix.mono(13)).foregroundStyle(Matrix.quiet)
            if let notice = portal.notice {
                Text(verbatim: notice).lineLimit(1).font(Matrix.ui(13)).help(notice)
                IconAction("xmark", "Dismiss notice") { portal.notice = nil }
            }
            Spacer(minLength: 5)
            IconAction("arrow.clockwise", "Reconnect to this workspace") {
                if portal.ready { confirmReload = true } else { portal.connect() }
            }.disabled(portal.busy)
            IconAction("slider.horizontal.3", "Server settings") { serverSettings = true }
            Button { portal.useNative() } label: {
                Label("Native Chat", systemImage: "bubble.left")
            }
            .buttonStyle(MatrixButton(.quiet)).help("Open independent Native Chat  ·  ⌘2")
        }
        .padding(.horizontal, 16).frame(height: 39)
        .background(Matrix.sidebar)
    }

    private var connection: some View {
        ZStack {
            Matrix.black
            Rain()
            VStack(spacing: 16) {
                OracleMark(size: 68)
                Text(portal.issue == nil ? "Opening Oracle…" : "Connect to Oracle")
                    .font(Matrix.ui(28, bold: true))
                if let issue = portal.issue {
                    Text(verbatim: issue).font(Matrix.ui(16)).foregroundStyle(Matrix.quiet)
                        .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
                    Text(verbatim: store.endpoint.origin).font(Matrix.mono(15))
                    HStack {
                        Button("Server settings") { serverSettings = true }.buttonStyle(MatrixButton())
                        Button("Retry now") { portal.connect() }.buttonStyle(MatrixButton(.accent))
                    }
                    Button("Use Native Chat instead") { portal.useNative() }.buttonStyle(MatrixButton(.quiet))
                } else {
                    ProgressView().controlSize(.small)
                    Text("Checking the local workspace on this Mac").font(Matrix.ui(15)).foregroundStyle(Matrix.quiet)
                }
            }
            .frame(maxWidth: 435).padding(28)
        }
    }
}

