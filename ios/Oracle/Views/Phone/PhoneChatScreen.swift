import SwiftUI
import UIKit

/// A chat that runs on this iPhone (offline mode). It looks like a PC chat, and says plainly
/// that this iPhone is answering: the title, every reply's label and the message box.
struct PhoneChatScreen: View {
    @Environment(AppModel.self) private var app
    var onOpenSidebar: (() -> Void)?
    @FocusState private var composerFocused: Bool

    var body: some View {
        let phone = app.phone
        content(phone)
            .id(phone.viewID)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Theme.bg)
            .safeAreaInset(edge: .bottom, spacing: 0) {
                if phone.hasModel {
                    PhoneComposer(focus: $composerFocused)
                }
            }
            .safeAreaInset(edge: .top, spacing: 0) {
                PCBackBanner()
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { toolbarContent(phone) }
            .toolbarBackground(Theme.bg, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
    }

    @ViewBuilder
    private func content(_ phone: PhoneBrain) -> some View {
        if !phone.hasModel {
            PhoneSetupView()
        } else if phone.isEmpty {
            PhoneEmptyView(focus: $composerFocused)
        } else {
            PhoneConversationView()
        }
    }

    @ToolbarContentBuilder
    private func toolbarContent(_ phone: PhoneBrain) -> some ToolbarContent {
        if let onOpenSidebar {
            ToolbarItem(placement: .topBarLeading) {
                Button(action: onOpenSidebar) {
                    Image(systemName: "line.3.horizontal")
                        .fontWeight(Theme.iconWeight)
                }
                .accessibilityLabel("Chats")
            }
        }
        ToolbarItem(placement: .principal) {
            PhoneTitleView()
        }
        ToolbarItem(placement: .topBarTrailing) {
            Button {
                app.startNewChat()
                composerFocused = false
            } label: {
                Image(systemName: "square.and.pencil")
                    .fontWeight(Theme.iconWeight)
            }
            .disabled(phone.isEmpty)
            .accessibilityLabel("New chat")
        }
    }
}

/// The centre of the navigation bar: which brain answers ("On this iPhone · Qwen 3.5 4B"), and
/// in a conversation its title with the chat's menu.
private struct PhoneTitleView: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        let phone = app.phone
        Group {
            if phone.isEmpty {
                Button {
                    app.showPhoneModels = true
                } label: {
                    BrainPill()
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityHint("Offline mode settings")
            } else {
                Menu {
                    let ref = ChatRef(id: phone.chat.id, title: phone.chat.title, onPhone: true)
                    Button {
                        app.beginRename(ref)
                    } label: {
                        Label("Rename", systemImage: "pencil")
                    }
                    Button {
                        app.showPhoneModels = true
                    } label: {
                        Label("Offline mode settings", systemImage: "iphone")
                    }
                    if app.pcOnline {
                        Button {
                            app.usePC()
                        } label: {
                            Label("New chat on your PC", systemImage: "desktopcomputer")
                        }
                    }
                    Divider()
                    Button(role: .destructive) {
                        app.deleting = ref
                    } label: {
                        Label("Delete", systemImage: "trash")
                    }
                } label: {
                    VStack(spacing: 1) {
                        HStack(spacing: 4) {
                            Text(verbatim: phone.chat.title)
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(Theme.text)
                                .lineLimit(1)
                            Image(systemName: "chevron.down")
                                .font(.caption2.weight(Theme.iconWeight))
                                .foregroundStyle(Theme.textTertiary)
                        }
                        BrainPill(compact: true)
                    }
                    .frame(maxWidth: 240)
                }
                .accessibilityLabel(Text(verbatim: "\(phone.chat.title), on this iPhone"))
                .accessibilityHint("Chat options")
            }
        }
        .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
    }
}

/// "On this iPhone · Qwen 3.5 4B": says which brain is answering.
struct BrainPill: View {
    @Environment(AppModel.self) private var app
    var compact = false

    var body: some View {
        let name = app.phone.activeModel?.name ?? "No model yet"
        HStack(spacing: 5) {
            Image(systemName: "iphone")
                .font((compact ? Font.caption2 : Font.caption).weight(Theme.iconWeight))
                .foregroundStyle(Theme.accent)
            Text(verbatim: compact ? "\(PhoneRules.Words.place) · \(name)" : PhoneRules.Words.place)
                .font(compact ? Font.caption2 : Font.subheadline.weight(.medium))
                .foregroundStyle(compact ? Theme.textTertiary : Theme.textSecondary)
                .lineLimit(1)
            if !compact {
                Text(verbatim: "· \(name)")
                    .font(.subheadline)
                    .foregroundStyle(Theme.textTertiary)
                    .lineLimit(1)
                Image(systemName: "chevron.down")
                    .font(.caption2.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.textTertiary)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(Text(verbatim: "Answering on this iPhone with \(name)"))
    }
}

/// Under the navigation bar when the PC can be reached again: new chats can go back to it.
private struct PCBackBanner: View {
    @Environment(AppModel.self) private var app

    private var shown: Bool {
        app.pcOnline && app.phone.mode != .phone && app.phone.hasModel
    }

    var body: some View {
        VStack(spacing: 0) {
            if shown {
                HStack(spacing: Theme.Space.xs) {
                    StatusDot(color: Theme.accent, size: 6)
                    Text(PhoneRules.Words.pcBack)
                        .font(.footnote)
                        .foregroundStyle(Theme.textSecondary)
                    Button {
                        app.usePC()
                    } label: {
                        Text("New chat on your PC")
                            .font(.footnote.weight(.semibold))
                            .foregroundStyle(Theme.accent)
                            .frame(minHeight: 32)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
                .frame(maxWidth: .infinity)
                .padding(.vertical, 6)
                .background(Theme.surface)
                .overlay(alignment: .bottom) { Hairline() }
                .transition(.move(edge: .top).combined(with: .opacity))
                .accessibilityElement(children: .contain)
            }
        }
        .animation(Theme.Motion.menu, value: shown)
    }
}

// MARK: - New chat

private struct PhoneEmptyView: View {
    @Environment(AppModel.self) private var app
    var focus: FocusState<Bool>.Binding

    private struct Suggestion: Identifiable {
        let id: String
        let icon: String
        let prompt: String
    }

    private static let suggestions: [Suggestion] = [
        Suggestion(id: "Explain a concept", icon: "graduationcap", prompt: "Explain this in simple terms: "),
        Suggestion(id: "Draft a message", icon: "envelope", prompt: "Draft a short message that "),
        Suggestion(id: "Summarize text", icon: "text.alignleft", prompt: "Summarize this text:\n\n"),
        Suggestion(id: "Brainstorm ideas", icon: "lightbulb", prompt: "Brainstorm ideas for "),
    ]

    var body: some View {
        GeometryReader { proxy in
            ScrollView {
                VStack(spacing: 0) {
                    LogoMark(size: 28)
                        .padding(.bottom, Theme.Space.lg)
                    DecodeText(text: app.greeting)
                        .padding(.bottom, Theme.Space.sm)
                    HStack(spacing: 6) {
                        Image(systemName: "iphone")
                            .font(.footnote.weight(Theme.iconWeight))
                            .foregroundStyle(Theme.accent)
                        Text(verbatim: "Answering on this iPhone, no connection needed")
                            .font(.footnote)
                            .foregroundStyle(Theme.textSecondary)
                    }
                    .multilineTextAlignment(.center)
                    .padding(.bottom, Theme.Space.xxl)
                    .accessibilityElement(children: .combine)
                    chips
                }
                .frame(maxWidth: 560)
                .padding(.horizontal, Theme.Space.xl)
                .padding(.bottom, Theme.Space.xxxl)
                .frame(maxWidth: .infinity, minHeight: proxy.size.height)
            }
            .scrollBounceBehavior(.basedOnSize)
            .scrollDismissesKeyboard(.interactively)
        }
    }

    private var chips: some View {
        LazyVGrid(
            columns: [
                GridItem(.flexible(), spacing: Theme.Space.xs),
                GridItem(.flexible(), spacing: Theme.Space.xs),
            ],
            spacing: Theme.Space.xs
        ) {
            ForEach(PhoneEmptyView.suggestions) { suggestion in
                Button {
                    app.phone.draft = suggestion.prompt
                    focus.wrappedValue = true
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: suggestion.icon)
                            .font(.footnote.weight(Theme.iconWeight))
                            .foregroundStyle(Theme.textTertiary)
                        Text(suggestion.id)
                            .font(.footnote)
                            .foregroundStyle(Theme.textSecondary)
                            .lineLimit(1)
                            .minimumScaleFactor(0.85)
                    }
                    .padding(.horizontal, Theme.Space.sm)
                    .frame(maxWidth: .infinity, minHeight: 40)
                    .contentShape(Capsule())
                    .overlay(Capsule().strokeBorder(Theme.border, lineWidth: 1))
                }
                .buttonStyle(.plain)
            }
        }
    }
}

/// No model on this iPhone yet: what offline mode is, and every model with the one that suits
/// this iPhone best marked.
private struct PhoneSetupView: View {
    @Environment(AppModel.self) private var app
    @State private var deleting: PhoneRules.CatalogModel? = nil

    var body: some View {
        let phone = app.phone
        ScrollView {
            VStack(spacing: Theme.Space.lg) {
                LogoMark(size: 28)
                Text("Offline mode")
                    .font(Theme.Typeface.greeting)
                    .foregroundStyle(Theme.text)
                    .accessibilityAddTraits(.isHeader)
                Text(PhoneRules.Words.noModel)
                    .font(.body)
                    .foregroundStyle(Theme.textSecondary)
                    .multilineTextAlignment(.center)
                Text(verbatim: "This iPhone has \(PhoneRules.memoryText(phone.physicalMemory)) of memory. Recommended: \(phone.recommendedModel.name).")
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
                    .multilineTextAlignment(.center)
                VStack(spacing: Theme.Space.sm) {
                    ForEach(PhoneRules.catalog) { model in
                        PhoneModelRow(model: model, deleting: $deleting)
                            .padding(Theme.Space.md)
                            .background(
                                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                                    .fill(Theme.surface)
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                                    .strokeBorder(phone.recommendedModel.id == model.id ? Theme.accent.opacity(0.5) : Theme.border, lineWidth: 1)
                            )
                    }
                }
                Text("Downloads use Wi-Fi only and keep going if you leave Oracle.")
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
                Button("Offline mode settings") {
                    app.showPhoneModels = true
                }
                .font(.subheadline.weight(.medium))
                if app.pcOnline {
                    Button("Back to your PC") {
                        app.usePC()
                    }
                    .font(.subheadline)
                    .foregroundStyle(Theme.textSecondary)
                }
            }
            .padding(.horizontal, Theme.Space.xl)
            .padding(.vertical, Theme.Space.xxxl)
            .frame(maxWidth: 560)
            .frame(maxWidth: .infinity)
        }
    }
}

// MARK: - Conversation

private struct PhoneConversationView: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        let phone = app.phone
        let messages = phone.chat.messages
        ScrollViewReader { reader in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: Theme.Space.xl) {
                    ForEach(messages) { message in
                        if message.role == .user {
                            PhoneUserBubble(message: message)
                                .id(message.id)
                        } else {
                            PhoneReply(message: message, isLast: message.id == messages.last?.id)
                                .id(message.id)
                        }
                    }
                    // Room below the newest reply, so a new message can move up to the top and
                    // its reply be read as it is written (the page doesn't follow its end).
                    Color.clear.frame(height: 240)
                }
                .padding(.horizontal, Theme.Space.md)
                .padding(.top, Theme.Space.lg)
                .frame(maxWidth: 768)
                .frame(maxWidth: .infinity)
            }
            .scrollDismissesKeyboard(.interactively)
            .defaultScrollAnchor(.bottom)
            .onChange(of: messages.count) { _, _ in
                guard let last = messages.last(where: { $0.role == .user }) else { return }
                withAnimation(Theme.Motion.drawer) {
                    reader.scrollTo(last.id, anchor: .top)
                }
            }
        }
    }
}

private struct PhoneUserBubble: View {
    let message: PhoneMessage

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            Spacer(minLength: 56)
            Text(message.content)
                .font(.body)
                .foregroundStyle(Theme.text)
                .lineSpacing(3)
                .textSelection(.enabled)
                .padding(.horizontal, Theme.Space.md)
                .padding(.vertical, 10)
                .background(
                    RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous)
                        .fill(Theme.surface)
                )
                .contextMenu {
                    Button {
                        UIPasteboard.general.string = message.content
                    } label: {
                        Label("Copy", systemImage: "doc.on.doc")
                    }
                }
                .accessibilityLabel(Text(verbatim: "You: \(message.content)"))
        }
    }
}

/// A reply written on this iPhone. Its label names the model and the iPhone.
private struct PhoneReply: View {
    @Environment(AppModel.self) private var app
    let message: PhoneMessage
    let isLast: Bool
    @State private var showThinking = false
    @State private var copied = false

    var body: some View {
        let phone = app.phone
        VStack(alignment: .leading, spacing: Theme.Space.sm) {
            HStack(spacing: 5) {
                Image(systemName: "iphone")
                    .font(.caption2.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.accent)
                Text(verbatim: "\(message.modelName) · on this iPhone")
                    .font(.caption)
                    .foregroundStyle(Theme.textTertiary)
            }
            .accessibilityElement(children: .combine)
            if !message.reasoning.isEmpty {
                thinking
            }
            if !message.content.isEmpty {
                MarkdownView(text: message.content)
            }
            if message.pending {
                HStack(spacing: Theme.Space.xs) {
                    if phone.isLoadingModel || !message.content.isEmpty {
                        PulsingDot(color: Theme.accent, size: 8)
                    }
                    if phone.isLoadingModel && message.content.isEmpty {
                        Text(PhoneRules.Words.loading(message.modelName))
                            .font(.footnote)
                            .foregroundStyle(Theme.textTertiary)
                    } else if message.content.isEmpty {
                        ThinkingReadout(id: String(describing: message.id), created: message.createdAt)
                            .font(.footnote)
                            .foregroundStyle(Theme.textTertiary)
                    }
                }
                .frame(minHeight: 20)
                .accessibilityElement(children: .combine)
                .accessibilityLabel("Oracle is writing on this iPhone")
            } else {
                if !message.note.isEmpty {
                    Text(message.note)
                        .font(.footnote)
                        .foregroundStyle(message.failed ? Theme.danger : Theme.textTertiary)
                }
                footer(phone)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var thinking: some View {
        VStack(alignment: .leading, spacing: Theme.Space.xs) {
            Button {
                withAnimation(Theme.Motion.menu) { showThinking.toggle() }
            } label: {
                HStack(spacing: 4) {
                    Text(message.pending && message.content.isEmpty ? "Thinking" : "Thought it through")
                        .font(.footnote.weight(.medium))
                    Image(systemName: showThinking ? "chevron.up" : "chevron.down")
                        .font(.caption2.weight(Theme.iconWeight))
                }
                .foregroundStyle(Theme.textTertiary)
                .frame(minHeight: 32)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint(showThinking ? "Hides the thinking" : "Shows the thinking")
            if showThinking {
                Text(message.reasoning)
                    .font(.footnote)
                    .foregroundStyle(Theme.textSecondary)
                    .padding(.leading, Theme.Space.sm)
                    .overlay(alignment: .leading) {
                        Rectangle().fill(Theme.border).frame(width: 2)
                    }
                    .textSelection(.enabled)
            }
        }
    }

    private func footer(_ phone: PhoneBrain) -> some View {
        HStack(spacing: Theme.Space.xxs) {
            if !message.content.isEmpty {
                Button {
                    UIPasteboard.general.string = message.content
                    Haptics.selection()
                    copied = true
                    Task { @MainActor in
                        try? await Task.sleep(nanoseconds: 1_500_000_000)
                        copied = false
                    }
                } label: {
                    Image(systemName: copied ? "checkmark" : "doc.on.doc")
                }
                .buttonStyle(IconButtonStyle())
                .accessibilityLabel(copied ? "Copied" : "Copy")
            }
            if isLast && !phone.isGenerating {
                Button {
                    phone.retry()
                } label: {
                    Image(systemName: "arrow.clockwise")
                }
                .buttonStyle(IconButtonStyle())
                .accessibilityLabel("Retry")
            }
            if !message.stats.isEmpty {
                Text(message.stats)
                    .font(Theme.Typeface.meta)
                    .foregroundStyle(Theme.textTertiary)
                    .padding(.leading, Theme.Space.xxs)
            }
        }
        .padding(.leading, -8)
    }
}

// MARK: - Message box

private struct PhoneComposer: View {
    @Environment(AppModel.self) private var app
    var focus: FocusState<Bool>.Binding

    var body: some View {
        @Bindable var phone = app.phone
        let canSend = !phone.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && !phone.isGenerating
        VStack(spacing: 0) {
            HStack(alignment: .bottom, spacing: Theme.Space.xs) {
                TextField("Message Oracle on this iPhone", text: $phone.draft, axis: .vertical)
                    .lineLimit(1...8)
                    .font(.body)
                    .foregroundStyle(Theme.text)
                    .focused(focus)
                    .padding(.vertical, 10)
                    .padding(.leading, Theme.Space.md)
                    .submitLabel(.return)
                if phone.isGenerating {
                    Button {
                        phone.stop()
                        Haptics.selection()
                    } label: {
                        Image(systemName: "stop.fill")
                            .font(.footnote.weight(.semibold))
                            .foregroundStyle(Theme.onAccent)
                            .frame(width: 32, height: 32)
                            .background(Circle().fill(Theme.text))
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Stop")
                } else {
                    Button {
                        phone.send()
                        Haptics.send()
                    } label: {
                        Image(systemName: "arrow.up")
                            .font(.body.weight(.semibold))
                            .foregroundStyle(canSend ? Theme.onAccent : Theme.textTertiary)
                            .frame(width: 32, height: 32)
                            .background(Circle().fill(canSend ? Theme.accent : Theme.active))
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .disabled(!canSend)
                    .accessibilityLabel("Send")
                }
            }
            .padding(.trailing, Theme.Space.xxs)
            .background(
                RoundedRectangle(cornerRadius: Theme.Radius.composer, style: .continuous)
                    .fill(Theme.surface)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.composer, style: .continuous)
                    .strokeBorder(Theme.border, lineWidth: 1)
            )
            .frame(maxWidth: 768)
            .padding(.horizontal, Theme.Space.md)
            .padding(.top, Theme.Space.xs)
            .padding(.bottom, Theme.Space.xs)
            PhoneModelMenu()
                .padding(.bottom, Theme.Space.xxs)
        }
        .frame(maxWidth: .infinity)
        .background(Theme.bg)
    }
}

/// Under the message box: the model answering on this iPhone. Tap to switch to another
/// downloaded model, start a download, or manage models.
private struct PhoneModelMenu: View {
    @Environment(AppModel.self) private var app

    var body: some View {
        let phone = app.phone
        Menu {
            Section("Models on this iPhone") {
                ForEach(PhoneRules.catalog) { model in
                    if phone.installed.contains(model.id) {
                        Button {
                            phone.choose(model.id)
                            app.showToast("Now answering with \(model.name)", icon: "iphone")
                        } label: {
                            if phone.activeModel?.id == model.id {
                                Label(model.name, systemImage: "checkmark")
                            } else {
                                Text(verbatim: model.name)
                            }
                        }
                    } else if let progress = phone.downloads[model.id] {
                        Button {
                            app.showPhoneModels = true
                        } label: {
                            Label("\(model.name) · downloading \(Format.percent(progress.fraction))", systemImage: "arrow.down.circle")
                        }
                    } else {
                        Button {
                            phone.download(model)
                            app.showToast("Downloading \(model.name) (Wi-Fi only)", icon: "arrow.down.circle")
                        } label: {
                            Label("Download \(model.name) · \(Format.bytes(model.bytes))", systemImage: "arrow.down.circle")
                        }
                    }
                }
            }
            Button {
                app.showPhoneModels = true
            } label: {
                Label("Manage models…", systemImage: "slider.horizontal.3")
            }
        } label: {
            HStack(spacing: 4) {
                Image(systemName: "iphone")
                    .font(.caption2.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.accent)
                Text(verbatim: "\(phone.activeModel?.name ?? "") on this iPhone")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(Theme.textSecondary)
                Image(systemName: "chevron.up.chevron.down")
                    .font(.caption2.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.textTertiary)
                Text("· small models can make mistakes")
                    .font(.caption2)
                    .foregroundStyle(Theme.textTertiary)
            }
            .lineLimit(1)
            .minimumScaleFactor(0.8)
            .frame(minHeight: 32)
            .contentShape(Rectangle())
        }
        .disabled(phone.isGenerating)
        .accessibilityLabel(Text(verbatim: "Model: \(phone.activeModel?.name ?? "none"), on this iPhone"))
        .accessibilityHint("Switch or download models")
    }
}
