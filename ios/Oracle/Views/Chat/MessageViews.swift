import SwiftUI

/// Your message: a right-aligned surface bubble, with photos above the text.
/// What Oracle sent itself in a project chat or a thread (the task, "go on", a thread's
/// report): a quiet note across the conversation, not a bubble of the person.
struct OracleNote: View {
    let message: ChatMessage

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(message.oracleLabel)
                .font(.footnote.weight(.semibold))
                .foregroundStyle(Theme.textSecondary)
            if message.via != "oracle:go-on" && !message.content.isEmpty {
                Text(verbatim: message.content)
                    .font(.subheadline)
                    .foregroundStyle(Theme.textSecondary)
                    .lineSpacing(2)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, Theme.Space.md)
        .padding(.vertical, 10)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous)
                .strokeBorder(Theme.textTertiary.opacity(0.35), lineWidth: 1)
        )
        .accessibilityElement(children: .combine)
    }
}

struct UserBubble: View {
    let message: ChatMessage
    let controller: ChatController

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            Spacer(minLength: 56)
            VStack(alignment: .trailing, spacing: Theme.Space.xs) {
                if !message.images.isEmpty {
                    MessageImages(message: message)
                }
                if !message.content.isEmpty {
                    Text(message.content)
                        .font(.body)
                        .foregroundStyle(Theme.text)
                        .lineSpacing(3)
                        .padding(.horizontal, Theme.Space.md)
                        .padding(.vertical, 10)
                        .background(
                            RoundedRectangle(cornerRadius: Theme.Radius.bubble, style: .continuous)
                                .fill(Theme.surface)
                        )
                        .contextMenu {
                            Button {
                                controller.copy(message)
                            } label: {
                                Label("Copy", systemImage: "doc.on.doc")
                            }
                        }
                }
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel("You: \(message.content)")
    }
}

/// Thumbnails of the photos attached to a message.
private struct MessageImages: View {
    let message: ChatMessage

    var body: some View {
        HStack(spacing: Theme.Space.xs) {
            ForEach(message.images.indices, id: \.self) { index in
                thumbnail(at: index)
            }
        }
    }

    @ViewBuilder
    private func thumbnail(at index: Int) -> some View {
        if let image = ImageCache.shared.image(for: message.images[index], key: "\(message.id)-\(index)") {
            Image(uiImage: image)
                .resizable()
                .scaledToFill()
                .frame(width: message.images.count == 1 ? 180 : 96, height: message.images.count == 1 ? 180 : 96)
                .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                        .strokeBorder(Theme.border, lineWidth: 1)
                )
                .accessibilityLabel("Photo")
        }
    }
}

/// Oracle's reply: model label, the work row (a reply that used tools) or the thinking, markdown,
/// streaming dot, then (once it is on screen in full) sources, notices (error, stopped, cut off),
/// actions and stats.
struct AssistantMessage: View {
    @Environment(AppModel.self) private var app
    let row: MessageRowModel
    let controller: ChatController
    /// The work row is open (also opened by "+n results" in the Sources row).
    @State private var workOpen = false

    private var message: ChatMessage { row.message }

    var body: some View {
        // (A reply written by a council: the council has a row of its own, above the work row,
        // which then shows only the final answer's own steps.)
        let work = Council.workMessage(message)
        VStack(alignment: .leading, spacing: Theme.Space.sm) {
            if row.showModelLabel {
                Text(message.modelName)
                    .font(.caption)
                    .foregroundStyle(Theme.textTertiary)
            }
            if message.council != nil {
                CouncilCardView(message: message, controller: controller)
            }
            if !work.steps.isEmpty {
                WorkRowView(message: work, writing: row.writing, expanded: $workOpen)
            } else if !message.reasoning.isEmpty {
                ThinkingView(message: message)
            }
            if !message.content.isEmpty {
                MarkdownView(text: message.content, allowed: row.allowedLinks)
            }
            if message.pending {
                WaitingIndicator(showLoading: message.content.isEmpty && message.reasoning.isEmpty && message.steps.isEmpty)
            } else {
                footer
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .contextMenu {
            if !message.content.isEmpty {
                Button {
                    controller.copy(message)
                } label: {
                    Label("Copy", systemImage: "doc.on.doc")
                }
            }
            if row.isLast && !message.pending {
                Button {
                    Task { @MainActor in await controller.retry() }
                } label: {
                    Label("Retry", systemImage: "arrow.clockwise")
                }
            }
        }
    }

    /// A stopped screen run says why in its notice ("Screen control stopped: ..."): that line only.
    private var screenStopped: Bool {
        message.wasStopped && message.notices.contains { $0.hasPrefix("Screen control stopped:") }
    }

    /// The level the PC suggests for a reply that thought until it ran out of room ("" = none).
    private var retryLevel: String {
        guard app.hasEffort, !message.error.isEmpty, !message.wasStopped, Effort.isLevel(message.retryEffort) else { return "" }
        return message.retryEffort
    }

    @ViewBuilder
    private var footer: some View {
        if !message.sources.isEmpty {
            SourcesRow(sources: message.sources, projectId: controller.projectId) {
                withAnimation(Theme.Motion.menu) {
                    workOpen = true
                }
            }
        }
        if !message.notices.isEmpty {
            NoticeLines(notices: message.notices)
        }
        if message.wasStopped {
            if !screenStopped {
                Text("Stopped")
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
            }
        } else if !message.error.isEmpty {
            ReplyErrorNotice(
                text: message.error,
                canRetry: row.isLast && !controller.isGenerating,
                retryLevel: retryLevel
            ) { level in
                Task { @MainActor in await controller.retry(effort: level) }
            }
        } else if message.truncated {
            // The model ran out of room in the middle of the answer. The text is a normal reply.
            Text("This reply was cut off because the chat reached the model's context size. Start a new chat, or raise the context size in the model's settings on your PC.")
                .font(.footnote)
                .foregroundStyle(Theme.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        // The error notice has its own Retry, so the icon row only offers it otherwise.
        MessageActions(
            message: message,
            isLast: row.isLast && (message.error.isEmpty || message.wasStopped),
            offersSearch: row.isLast && message.error.isEmpty && !message.content.isEmpty && Council.nonCouncilSteps(message.steps).isEmpty,
            controller: controller
        )
    }
}

/// While a reply is coming: a gently pulsing dot (and model loading progress, if any).
private struct WaitingIndicator: View {
    @Environment(AppModel.self) private var app
    let showLoading: Bool

    var body: some View {
        HStack(spacing: Theme.Space.xs) {
            PulsingDot(color: Theme.accent, size: 8)
            if showLoading && app.isModelLoading {
                Text(app.statusSummary.text)
                    .font(.footnote)
                    .monospacedDigit()
                    .foregroundStyle(Theme.textTertiary)
            }
        }
        .frame(minHeight: 20)
        .accessibilityElement(children: .combine)
        .accessibilityLabel("Oracle is writing")
    }
}

/// Copy, Retry, "Search the web for this" and the stats line under a finished reply.
private struct MessageActions: View {
    let message: ChatMessage
    let isLast: Bool
    /// The newest reply, finished well without a tool: it may be written again with a search.
    let offersSearch: Bool
    let controller: ChatController

    var body: some View {
        // Small models often answer "I can't browse" with the tool in front of them: one tap
        // writes the reply again with a web search as its first step.
        let showsSearch = offersSearch && controller.webOn && !controller.isGenerating
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 0) {
                if !message.content.isEmpty {
                    Button {
                        controller.copy(message)
                    } label: {
                        Image(systemName: "doc.on.doc")
                    }
                    .buttonStyle(IconButtonStyle())
                    .accessibilityLabel("Copy")
                }
                if isLast {
                    Button {
                        Task { @MainActor in await controller.retry() }
                    } label: {
                        Image(systemName: "arrow.clockwise")
                    }
                    .buttonStyle(IconButtonStyle())
                    .disabled(controller.isGenerating || controller.isSending)
                    .accessibilityLabel("Retry")
                }
                if showsSearch {
                    SearchWebButton(controller: controller)
                }
                let stats = Format.stats(for: message)
                if !stats.isEmpty && !showsSearch {
                    statsText(stats)
                }
                Spacer(minLength: 0)
            }
            // With the search button the row is full on a phone: the stats go on their own line.
            let stats = Format.stats(for: message)
            if showsSearch && !stats.isEmpty {
                statsText(stats)
                    .padding(.leading, 12)
            }
        }
        // Lines the first icon up with the text above (its 44 pt touch area is wider).
        .padding(.leading, -12)
    }

    private func statsText(_ stats: String) -> some View {
        Text(stats)
            .font(Theme.Typeface.meta)
            .monospacedDigit()
            .foregroundStyle(Theme.textTertiary)
            .lineLimit(1)
            .truncationMode(.tail)
            .padding(.leading, Theme.Space.xs)
    }
}

/// "Search the web for this": a quiet button in the actions row.
private struct SearchWebButton: View {
    let controller: ChatController

    var body: some View {
        Button {
            Task { @MainActor in await controller.searchWeb() }
        } label: {
            HStack(spacing: 6) {
                Image(systemName: "globe")
                    .font(.footnote.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.textTertiary)
                Text("Search the web for this")
                    .font(.footnote)
                    .foregroundStyle(Theme.textSecondary)
                    .lineLimit(1)
            }
            .padding(.horizontal, Theme.Space.xs)
            .frame(minHeight: 28)
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(controller.isSending)
        .accessibilityHint("Writes the reply again, starting with a web search")
    }
}

/// An inline error under a reply, with Retry. A reply that thought until it ran out of room also
/// offers "Retry with Low thinking" (the level the PC suggests).
private struct ReplyErrorNotice: View {
    let text: String
    let canRetry: Bool
    /// The suggested thinking level ("" = none).
    var retryLevel: String = ""
    /// Retry; with a level, at that thinking level.
    var retry: (String?) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Space.xs) {
            HStack(alignment: .center, spacing: Theme.Space.sm) {
                Image(systemName: "exclamationmark.circle.fill")
                    .font(.subheadline.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.danger)
                Text(text)
                    .font(.subheadline)
                    .foregroundStyle(Theme.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: Theme.Space.xs)
                if canRetry && retryLevel.isEmpty {
                    chip("Retry", prominent: true) { retry(nil) }
                }
            }
            if canRetry && !retryLevel.isEmpty {
                // Two buttons don't fit beside the text on a phone: they get their own row.
                HStack(spacing: Theme.Space.xs) {
                    chip(Effort.retryLabel(retryLevel), prominent: true) { retry(retryLevel) }
                    chip("Retry", prominent: false) { retry(nil) }
                    Spacer(minLength: 0)
                }
                .padding(.leading, 28)
            }
        }
        .padding(.horizontal, Theme.Space.sm)
        .padding(.vertical, Theme.Space.xs)
        .frame(minHeight: 60)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.surface)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .strokeBorder(Theme.border, lineWidth: 1)
        )
    }

    private func chip(_ title: String, prominent: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(title)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(prominent ? Theme.text : Theme.textSecondary)
                .lineLimit(1)
                .padding(.horizontal, Theme.Space.sm)
                .frame(minHeight: 32)
                .background(
                    RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous)
                        .fill(prominent ? Theme.surfaceRaised : Color.clear)
                )
                // 32 pt chip, 44 pt touch area.
                .frame(minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// The collapsible "Thinking" section above an answer.
struct ThinkingView: View {
    let message: ChatMessage
    @State private var expanded = false

    private var isThinking: Bool { message.pending && message.content.isEmpty }

    private var title: String {
        isThinking ? "Thinking…" : Format.thinkingTitle(for: message)
    }

    private var hint: String {
        expanded ? "Hides the thinking" : "Shows the thinking"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Space.xs) {
            Button {
                withAnimation(Theme.Motion.menu) {
                    expanded.toggle()
                }
            } label: {
                HStack(spacing: 6) {
                    ShimmerText(text: title, active: isThinking)
                        .font(.subheadline)
                        .foregroundStyle(Theme.textSecondary)
                    Image(systemName: "chevron.right")
                        .font(.caption.weight(Theme.iconWeight))
                        .foregroundStyle(Theme.textTertiary)
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                }
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(title)
            .accessibilityHint(hint)

            if expanded {
                Text(message.reasoning)
                    .font(.subheadline)
                    .foregroundStyle(Theme.textSecondary)
                    .lineSpacing(3)
                    .padding(.leading, Theme.Space.sm)
                    .overlay(alignment: .leading) {
                        Rectangle()
                            .fill(Theme.borderStrong)
                            .frame(width: 2)
                    }
                    .transition(.opacity)
            }
        }
    }
}
