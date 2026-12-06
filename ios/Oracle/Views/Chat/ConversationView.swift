import SwiftUI

/// A message plus the presentation facts that depend on its neighbours.
struct MessageRowModel: Identifiable, Equatable {
    let message: ChatMessage
    let showModelLabel: Bool
    let isLast: Bool
    /// A reply with steps that is being written: answer text has come after its last step.
    var writing = false
    /// The live link rule: the addresses this reply may link to while it is written (nil: all).
    var allowedLinks: Set<String>? = nil

    var id: String { message.id }
}

/// The scrolling list of messages. Follows the reply while you are at the bottom; otherwise a
/// round "jump to bottom" button appears.
struct ConversationView: View {
    let controller: ChatController
    @State private var isAtBottom = true

    private static let bottomID = "conversation-bottom"

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 28) {
                    ForEach(rows) { row in
                        // Equatable: while a reply streams, only the row that changed is redrawn
                        // (and only its markdown parsed again), not every visible message.
                        MessageRow(row: row, controller: controller)
                            .equatable()
                            .id(row.id)
                    }
                    Color.clear
                        .frame(height: 1)
                        .id(ConversationView.bottomID)
                        .onAppear { isAtBottom = true }
                        .onDisappear { isAtBottom = false }
                }
                .padding(.horizontal, Theme.Space.md)
                .padding(.top, Theme.Space.lg)
                .padding(.bottom, Theme.Space.xs)
                .frame(maxWidth: 768)
                .frame(maxWidth: .infinity)
            }
            .scrollDismissesKeyboard(.interactively)
            .defaultScrollAnchor(.bottom)
            .onChange(of: controller.tailLength) { _, _ in
                if isAtBottom {
                    proxy.scrollTo(ConversationView.bottomID, anchor: .bottom)
                }
            }
            .onChange(of: controller.messages.count) { _, _ in
                withAnimation(Theme.Motion.drawer) {
                    proxy.scrollTo(ConversationView.bottomID, anchor: .bottom)
                }
            }
            .overlay(alignment: .bottom) {
                if !isAtBottom {
                    JumpToBottomButton {
                        withAnimation(Theme.Motion.drawer) {
                            proxy.scrollTo(ConversationView.bottomID, anchor: .bottom)
                        }
                    }
                    .padding(.bottom, Theme.Space.sm)
                    .transition(.opacity.combined(with: .scale(scale: 0.9)))
                }
            }
            .animation(Theme.Motion.menu, value: isAtBottom)
        }
        // Only http, https and mailto addresses are ever opened from a reply.
        .environment(\.openURL, OpenURLAction { url in
            SafeLink.mayOpen(url) ? .systemAction : .discarded
        })
    }

    private var rows: [MessageRowModel] {
        let messages = controller.visibleMessages
        var result: [MessageRowModel] = []
        result.reserveCapacity(messages.count)
        var lastModel = ""
        for (index, message) in messages.enumerated() {
            var showLabel = false
            if !message.isUser {
                let name = message.modelName
                showLabel = !name.isEmpty && !lastModel.isEmpty && name != lastModel
                if !name.isEmpty {
                    lastModel = name
                }
            }
            var row = MessageRowModel(message: message, showModelLabel: showLabel, isLast: index == messages.count - 1)
            if message.pending && !message.isUser {
                if !message.steps.isEmpty {
                    row.writing = controller.answerFollowsSteps(message)
                }
                row.allowedLinks = controller.allowedLinks(for: message)
            }
            result.append(row)
        }
        return result
    }
}

private struct JumpToBottomButton: View {
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: "arrow.down")
                .font(.subheadline.weight(Theme.iconWeight))
                .imageScale(.medium)
                .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
                .foregroundStyle(Theme.textSecondary)
                .frame(width: 32, height: 32)
                .background(Circle().fill(Theme.surfaceRaised))
                .overlay(Circle().strokeBorder(Theme.border, lineWidth: 1))
                .shadow(color: Color.black.opacity(0.35), radius: 10, x: 0, y: 6)
                .frame(width: 44, height: 44)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Jump to latest")
    }
}

/// One message: a bubble for you, full-width markdown for Oracle.
struct MessageRow: View, Equatable {
    let row: MessageRowModel
    let controller: ChatController

    /// Redraw only when this message (or its neighbour-derived facts) changed. Views inside
    /// that read live controller state (e.g. Retry's enabled state) observe it themselves.
    nonisolated static func == (lhs: MessageRow, rhs: MessageRow) -> Bool {
        lhs.row == rhs.row && lhs.controller === rhs.controller
    }

    var body: some View {
        if row.message.isFromOracle {
            OracleNote(message: row.message)
        } else if row.message.isUser {
            UserBubble(message: row.message, controller: controller)
        } else {
            AssistantMessage(row: row, controller: controller)
        }
    }
}
