import SwiftUI

/// Your message: a right-aligned surface bubble, with photos above the text.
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

/// Oracle's reply: model label, thinking, markdown, streaming dot, notices (error, stopped, cut off),
/// actions and stats.
struct AssistantMessage: View {
    let row: MessageRowModel
    let controller: ChatController

    private var message: ChatMessage { row.message }

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Space.sm) {
            if row.showModelLabel {
                Text(message.modelName)
                    .font(.caption)
                    .foregroundStyle(Theme.textTertiary)
            }
            if !message.reasoning.isEmpty {
                ThinkingView(message: message)
            }
            if !message.content.isEmpty {
                MarkdownView(text: message.content)
            }
            if message.pending {
                WaitingIndicator(showLoading: message.content.isEmpty && message.reasoning.isEmpty)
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

    @ViewBuilder
    private var footer: some View {
        if message.wasStopped {
            Text("Stopped")
                .font(.footnote)
                .foregroundStyle(Theme.textTertiary)
        } else if !message.error.isEmpty {
            ReplyErrorNotice(text: message.error, canRetry: row.isLast) {
                Task { @MainActor in await controller.retry() }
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

/// Copy, Retry and the stats line under a finished reply.
private struct MessageActions: View {
    let message: ChatMessage
    let isLast: Bool
    let controller: ChatController

    var body: some View {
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
            let stats = Format.stats(for: message)
            if !stats.isEmpty {
                Text(stats)
                    .font(Theme.Typeface.meta)
                    .monospacedDigit()
                    .foregroundStyle(Theme.textTertiary)
                    .lineLimit(1)
                    .truncationMode(.tail)
                    .padding(.leading, Theme.Space.xs)
            }
            Spacer(minLength: 0)
        }
        // Lines the first icon up with the text above (its 44 pt touch area is wider).
        .padding(.leading, -12)
    }
}

/// An inline error under a reply, with Retry.
private struct ReplyErrorNotice: View {
    let text: String
    let canRetry: Bool
    var retry: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: Theme.Space.sm) {
            Image(systemName: "exclamationmark.circle.fill")
                .font(.subheadline.weight(Theme.iconWeight))
                .foregroundStyle(Theme.danger)
            Text(text)
                .font(.subheadline)
                .foregroundStyle(Theme.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: Theme.Space.xs)
            if canRetry {
                Button(action: retry) {
                    Text("Retry")
                        .font(.subheadline.weight(.medium))
                        .foregroundStyle(Theme.text)
                        .padding(.horizontal, Theme.Space.sm)
                        .frame(minHeight: 32)
                        .background(
                            RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous)
                                .fill(Theme.surfaceRaised)
                        )
                        // 32 pt chip, 44 pt touch area.
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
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
