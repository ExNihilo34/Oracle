import SwiftUI
import AppKit

struct Welcome: View {
    @ObservedObject var store: ChatStore
    let configure: () -> Void
    let compose: () -> Void

    var body: some View {
        ZStack {
            Rain()
            VStack(spacing: 13) {
                OracleMark(size: 74).shadow(color: Matrix.green.opacity(0.24), radius: 17)
                Text("What’s on your mind?")
                    .font(Matrix.ui(34, bold: true)).minimumScaleFactor(0.75).lineLimit(1)
                    .accessibilityAddTraits(.isHeader)
                if store.connectionError != nil {
                    Text("Connect to a server on this Mac to start a conversation.")
                        .font(Matrix.ui(16)).foregroundStyle(Matrix.quiet)
                    Button("Server settings", action: configure).buttonStyle(MatrixButton())
                } else {
                    Text("Try a starting point, then make it yours.")
                        .font(Matrix.ui(16)).foregroundStyle(Matrix.quiet)
                    HStack(spacing: 8) {
                        starter("lightbulb", "Explore", "Help me explore this idea from three different angles. ")
                        starter("text.alignleft", "Write", "Help me draft a clear, friendly message about ")
                        starter("list.bullet", "Plan", "Break this goal into a practical checklist. ")
                    }
                    .padding(.top, 8)
                    .disabled(!store.draft.isEmpty)
                }
            }
            .multilineTextAlignment(.center)
            .padding(24)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func starter(_ symbol: String, _ name: String, _ prompt: String) -> some View {
        Button {
            store.draft = prompt
            compose()
        } label: {
            Label(name, systemImage: symbol)
        }
        .buttonStyle(MatrixButton())
        .help(prompt)
    }
}

struct CopyReply: View {
    let text: String
    @ViewState private var copied = false
    var body: some View {
        IconAction(copied ? "checkmark" : "doc.on.doc", copied ? "Copied" : "Copy text") {
            let pasteboard = NSPasteboard.general
            pasteboard.clearContents()
            copied = pasteboard.setString(text, forType: .string)
        }
        .task(id: copied) {
            if copied {
                try? await Task.sleep(nanoseconds: 1_500_000_000)
                copied = false
            }
        }
    }
}

/// Render text literally. Fenced code gets a scrollable monospace panel.
/// No generated URLs or markup are opened, executed or downloaded.
struct ReplyBody: View {
    let text: String
    let live: Bool
    var body: some View {
        if live || !text.contains(String(repeating: "\u{60}", count: 3)) {
            prose(text)
        } else {
            let blocks = text.components(separatedBy: String(repeating: "\u{60}", count: 3))
            VStack(alignment: .leading, spacing: 12) {
                ForEach(blocks.indices, id: \.self) { i in
                    if i.isMultiple(of: 2) {
                        let paragraph = blocks[i].trimmingCharacters(in: .newlines)
                        if !paragraph.isEmpty { prose(paragraph) }
                    } else {
                        code(blocks[i])
                    }
                }
            }
        }
    }

    private func prose(_ body: String) -> some View {
        Text(verbatim: body)
            .font(Matrix.ui(17)).lineSpacing(5)
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
    }

    private func code(_ block: String) -> some View {
        let lines = block.split(separator: "\n", maxSplits: 1, omittingEmptySubsequences: false)
        let language = lines.count == 2 ? String(lines[0]) : ""
        let source = lines.count == 2 ? String(lines[1]) : block
        return VStack(alignment: .leading, spacing: 5) {
            HStack {
                Tagline(language.isEmpty ? "CODE" : String(language.prefix(48)).uppercased())
                Spacer()
                CopyReply(text: source)
            }
            ScrollView(.horizontal) {
                Text(verbatim: source).font(Matrix.mono(15)).lineSpacing(4)
                    .fixedSize().textSelection(.enabled).padding(.bottom, 8)
            }
        }
        .padding(12)
        .panel(Matrix.sidebar)
    }
}

struct ExchangeView: View {
    let turn: Exchange
    let answer: String
    let canReuse: Bool
    let reuse: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(alignment: .top) {
                Spacer(minLength: 30)
                Text(verbatim: (turn.usedImage == true ? "▧  Picture sent\n" : "") + turn.question)
                    .font(Matrix.ui(16)).lineSpacing(4)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                    .padding(.vertical, 11).padding(.horizontal, 16)
                    .panel(Matrix.selected, border: Matrix.edge, radius: 16)
                    .contextMenu {
                        Button("Copy question") {
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(turn.question, forType: .string)
                        }
                        Button("Edit in composer", action: reuse).disabled(!canReuse)
                    }
            }
            HStack(spacing: 8) {
                OracleMark(size: 24)
                Text("Oracle").font(Matrix.ui(15, bold: true)).foregroundStyle(Matrix.green)
                Text(verbatim: turn.model).font(Matrix.mono(13)).foregroundStyle(Matrix.quiet)
                    .lineLimit(1).truncationMode(.middle).help(turn.modelID)
                Spacer()
                if !answer.isEmpty && turn.state != .writing {
                    SpeakControl(turn: turn)
                    CopyReply(text: answer)
                }
                if turn.state != .writing {
                    IconAction("arrow.uturn.backward", "Edit question in an empty composer", action: reuse)
                        .disabled(!canReuse)
                }
            }
            if !answer.isEmpty { ReplyBody(text: answer, live: turn.state == .writing) }
            if let citations = turn.sources, !citations.isEmpty { SourceList(citations: citations) }
            state
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private var state: some View {
        switch turn.state {
        case .writing:
            HStack(spacing: 9) {
                ProgressView().controlSize(.small)
                Text(answer.isEmpty ? "Waiting for the model…" : "Writing…").font(Matrix.ui(14)).foregroundStyle(Matrix.quiet)
            }
            .accessibilityElement(children: .combine)
        case .stopped: Tagline("STOPPED")
        case .limited: Tagline("MODEL LENGTH LIMIT")
        case .failed: Tagline("REPLY INTERRUPTED")
        case .complete: EmptyView()
        }
    }
}

private struct EndPosition: PreferenceKey {
    static var defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) { value = nextValue() }
}

struct Transcript: View {
    @ObservedObject var store: ChatStore
    let chat: Conversation
    let focus: () -> Void
    @ViewState private var follow = true
    @ViewState private var nearEnd = true
    @ViewState private var lastPosition: CGFloat = 0
    @ViewState private var hasLaidOut = false

    var body: some View {
        GeometryReader { area in
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(spacing: 34) {
                        ForEach(chat.exchanges) { turn in
                            ExchangeView(turn: turn, answer: turn.id == store.liveID ? store.liveText : turn.answer,
                                         canReuse: store.draft.isEmpty && !store.generating && store.compatible) {
                                store.draft = turn.question
                                focus()
                            }
                        }
                        Color.clear.frame(height: 1).id("last")
                    }
                    .frame(maxWidth: 720).frame(maxWidth: .infinity)
                    .padding(.horizontal, 30).padding(.top, 24).padding(.bottom, 14)
                    .background(GeometryReader { content in
                        Color.clear.preference(key: EndPosition.self, value: content.frame(in: .named("conversation")).maxY)
                    })
                }
                .coordinateSpace(name: "conversation")
                .onPreferenceChange(EndPosition.self) { end in
                    let distance = end - area.size.height
                    nearEnd = distance < 80
                    if nearEnd { follow = true }
                    else if hasLaidOut && end - lastPosition > 65 { follow = false }
                    hasLaidOut = true
                    lastPosition = end
                }
                .onAppear { proxy.scrollTo("last", anchor: .bottom) }
                .onChange(of: store.liveID) { _, id in
                    if id != nil { follow = true }
                    if follow { proxy.scrollTo("last", anchor: .bottom) }
                }
                .onChange(of: store.liveText.utf8.count) { _, _ in
                    if follow { proxy.scrollTo("last", anchor: .bottom) }
                }
                .overlay(alignment: .bottomTrailing) {
                    if !nearEnd {
                        Button {
                            follow = true
                            proxy.scrollTo("last", anchor: .bottom)
                        } label: { Label("Latest", systemImage: "arrow.down") }
                        .buttonStyle(MatrixButton()).padding(14)
                    }
                }
            }
        }
    }
}

struct Composer: View {
    @ObservedObject var store: ChatStore
    @AppStorage("webReview") private var web = true
    @ViewState private var reviewing = false
    @FocusState.Binding var focus: Bool
    let configure: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            if !store.compatible, let chat = store.current {
                HStack(spacing: 12) {
                    Text("This chat belongs to \(chat.endpoint.label). Reconnect to continue.")
                        .font(Matrix.ui(15)).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("Reconnect", action: configure).buttonStyle(MatrixButton())
                }
                .padding(12).panel()
            } else {
                if let message = store.connectionError ?? store.problem {
                    HStack(spacing: 9) {
                        Image(systemName: "exclamationmark.circle")
                        Text(verbatim: message).font(Matrix.ui(14)).fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        IconAction("arrow.clockwise", "Refresh local models", action: store.refresh)
                            .disabled(store.generating || store.checking)
                    }
                    .foregroundStyle(Matrix.alert)
                }
                if let picture = store.picture {
                    HStack(spacing: 10) {
                        if let image = NSImage(data: picture.jpeg) {
                            Image(nsImage: image).resizable().scaledToFit().frame(width: 46, height: 46)
                                .clipShape(RoundedRectangle(cornerRadius: 7))
                        }
                        Text(store.model?.vision == false ? "Choose a model with vision to send this picture." : "Attached for this message only. The picture won’t be saved to history.")
                            .font(Matrix.ui(14))
                            .foregroundStyle(store.model?.vision == false ? Matrix.alert : Matrix.quiet)
                            .fixedSize(horizontal: false, vertical: true)
                        Spacer()
                        IconAction("xmark.circle", "Remove picture", action: store.removePicture)
                    }
                }
                editor
                HStack {
                    Toggle("Web", isOn: $web)
                        .toggleStyle(.switch).controlSize(.small)
                        .help("Review public search words before sending. Searching always requires a separate click.")
                        .disabled(store.generating)
                    if store.draft.utf8.count > 64000 {
                        Text("Shorten this draft to 64,000 UTF-8 bytes.").foregroundStyle(Matrix.alert)
                    } else if !store.models.isEmpty && store.model == nil {
                        Text("Choose an available model above.").foregroundStyle(Matrix.alert)
                    } else {
                        Text(store.generating ? "⌘ .    Stop response" : (web ? "⌘ ↩  Review   ·   Search is optional" : "⌘ ↩  Send   ·   Return for a new line"))
                    }
                    Spacer()
                    Text("History on this Mac")
                }
                .font(Matrix.mono(12)).foregroundStyle(Matrix.quiet)
                .lineLimit(1).minimumScaleFactor(0.85)
            }
        }
        .frame(maxWidth: 720)
        .padding(.horizontal, 28).padding(.top, 8).padding(.bottom, 16)
        .sheet(isPresented: $reviewing) {
            SearchReview { hits in
                if store.canSend { store.send(hits: hits) }
                focus = true
            }
        }
    }

    private var editor: some View {
        HStack(alignment: .bottom, spacing: 10) {
            if store.importing {
                ProgressView().controlSize(.small)
            } else {
                IconAction("plus.circle", "Attach a picture for a vision model") { NativeFiles.choose(for: store) }
                    .disabled(store.generating)
            }
            ZStack(alignment: .topLeading) {
                if store.draft.isEmpty {
                    Text(store.generating ? "Draft your next question…" : "Message Oracle…")
                        .foregroundStyle(Matrix.quiet).padding(.leading, 5).allowsHitTesting(false)
                }
                TextEditor(text: $store.draft)
                    .scrollContentBackground(.hidden)
                    .focused($focus)
                    .accessibilityLabel("Message Oracle")
                    .frame(height: 66)
            }
            .font(Matrix.ui(17))
            if store.generating {
                Button(action: store.stop) { Label("Stop", systemImage: "stop.fill") }
                    .buttonStyle(MatrixButton(.stop))
                    .keyboardShortcut(".", modifiers: .command)
            } else {
                Button {
                    if web { reviewing = true } else { store.send() }
                } label: {
                    Label(web ? "Review" : "Send", systemImage: web ? "globe" : "arrow.up")
                }
                    .buttonStyle(MatrixButton(.accent))
                    .disabled(!store.canSend)
                    .keyboardShortcut(.return, modifiers: .command)
            }
        }
        .padding(13)
        .panel(Matrix.panel, border: focus ? Matrix.green.opacity(0.75) : Matrix.edge, radius: 22)
    }
}

