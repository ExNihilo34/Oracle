import SwiftUI

/// A reminder that came due, over the chat until it is closed on one of the devices. One at a
/// time, the oldest first.
struct ReminderNotice: View {
    @Environment(AppModel.self) private var app
    let reminder: OracleReminder
    /// How many wait behind it.
    var more = 0

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Space.xxs) {
            HStack(alignment: .firstTextBaseline, spacing: Theme.Space.xs) {
                Image(systemName: "bell")
                    .font(.subheadline.weight(Theme.iconWeight))
                    .foregroundStyle(Theme.accent)
                    .accessibilityHidden(true)
                Text(reminder.message)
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
                if app.canOpenChat(of: reminder) {
                    button("Open chat", color: Theme.text) {
                        app.closeReminder(reminder)
                        app.openChat(reminder.chatId)
                    }
                }
                button("Got it", color: Theme.accent) {
                    app.closeReminder(reminder)
                }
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

    private func button(_ title: String, color: Color, action: @escaping () -> Void) -> some View {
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

/// Puts the notice over the main screen, just below its bar. (A sheet covers it until it is closed.)
struct ReminderHost: ViewModifier {
    @Environment(AppModel.self) private var app

    func body(content: Content) -> some View {
        content.overlay(alignment: .top) {
            ZStack {
                if let reminder = app.dueReminders.first {
                    ReminderNotice(reminder: reminder, more: app.dueReminders.count - 1)
                        .padding(.top, 52)
                        .transition(.move(edge: .top).combined(with: .opacity))
                        .id(reminder.id)
                }
            }
            .animation(Theme.Motion.drawer, value: app.dueReminders)
        }
    }
}
