import SwiftUI
import UIKit

/// A reminder that came due, over the chat until it is closed on one of the devices. One at a
/// time, the oldest first.
struct ReminderNotice: View {
    @Environment(AppModel.self) private var app
    let reminder: OracleReminder
    /// How many wait behind it.
    var more = 0

    var body: some View {
        NoticeCard(icon: "bell", color: Theme.accent, title: reminder.message, detail: detail) {
            if app.canOpenChat(of: reminder) {
                NoticeButton(title: "Open chat", color: Theme.text) {
                    app.closeReminder(reminder)
                    app.openChat(reminder.chatId)
                }
            }
            NoticeButton(title: "Got it", color: Theme.accent) {
                app.closeReminder(reminder)
            }
        }
    }

    private var detail: String {
        var words = ["Reminder"]
        if reminder.late, let at = reminder.at {
            let when = KnowledgeView.moment.string(from: at)
            // ("yesterday" in the middle of a sentence; a month's name keeps its capital)
            let near = Calendar.current.isDateInToday(at) || Calendar.current.isDateInYesterday(at)
            words.append("It was due \(near ? when.prefix(1).lowercased() + when.dropFirst() : when)")
        }
        if !reminder.chatTitle.isEmpty {
            words.append("From \u{201C}\(reminder.chatTitle)\u{201D}")
        }
        if more > 0 {
            words.append("\(more) more")
        }
        return words.joined(separator: " · ")
    }
}

/// A reply that waits for an answer in a chat that isn't open (Oracle 3.9). The question itself is
/// only in its chat, so nothing can be allowed here without having seen it.
struct AskingNotice: View {
    @Environment(AppModel.self) private var app
    /// The one that waits longest first.
    let chats: [ChatSummary]

    var body: some View {
        NoticeCard(
            icon: "hand.raised",
            color: Theme.warning,
            title: LiveNews.waitingText(chats),
            detail: chats.count == 1
                ? "It waits until you allow or refuse its next step."
                : "They wait until you allow or refuse their next step."
        ) {
            NoticeButton(title: "Later", color: Theme.text) {
                app.putOff(chats)
            }
            NoticeButton(title: "Open chat", color: Theme.accent) {
                if let first = chats.first {
                    app.openChat(first.id)
                }
            }
        }
    }
}

/// The card both notices are shown on.
private struct NoticeCard<Buttons: View>: View {
    let icon: String
    let color: Color
    let title: String
    let detail: String
    @ViewBuilder var buttons: Buttons

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Space.xxs) {
            HStack(alignment: .firstTextBaseline, spacing: Theme.Space.xs) {
                Image(systemName: icon)
                    .font(.subheadline.weight(Theme.iconWeight))
                    .foregroundStyle(color)
                    .accessibilityHidden(true)
                Text(title)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(Theme.text)
                    .lineLimit(6)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Text(detail)
                .font(.footnote)
                .foregroundStyle(Theme.textSecondary)
                .fixedSize(horizontal: false, vertical: true)
            HStack(spacing: Theme.Space.xs) {
                Spacer(minLength: 0)
                buttons
            }
        }
        .padding(.horizontal, 14)
        .padding(.top, 12)
        .padding(.bottom, 2)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.surfaceRaised)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .strokeBorder(Theme.borderStrong, lineWidth: 1)
        )
        .shadow(color: Color.black.opacity(0.45), radius: 16, x: 0, y: 12)
        .frame(maxWidth: 520)
        .padding(.horizontal, Theme.Space.md)
        .accessibilityElement(children: .contain)
    }
}

private struct NoticeButton: View {
    let title: String
    let color: Color
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(color)
                .padding(.horizontal, Theme.Space.xs)
                .frame(minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

/// Puts these notices over the main screen, just below its bar, one at a time: a reply that waits for
/// an answer can't go on without it, so it comes first. (A sheet covers them until it is closed.)
struct ReminderHost: ViewModifier {
    @Environment(AppModel.self) private var app

    func body(content: Content) -> some View {
        content.onChange(of: app.waitingChats.map(\.id)) { before, now in
            if now.contains(where: { !before.contains($0) }) {
                UIAccessibility.post(notification: .announcement, argument: LiveNews.waitingText(app.waitingChats))
            }
        }
        .overlay(alignment: .top) {
            ZStack {
                if !app.waitingChats.isEmpty {
                    AskingNotice(chats: app.waitingChats)
                        .padding(.top, 52)
                        .transition(.move(edge: .top).combined(with: .opacity))
                } else if let reminder = app.dueReminders.first {
                    ReminderNotice(reminder: reminder, more: app.dueReminders.count - 1)
                        .padding(.top, 52)
                        .transition(.move(edge: .top).combined(with: .opacity))
                        .id(reminder.id)
                }
            }
            .animation(Theme.Motion.drawer, value: app.dueReminders)
            .animation(Theme.Motion.drawer, value: app.waitingChats)
        }
    }
}
