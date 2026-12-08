import SwiftUI

/// The council of a reply (Oracle 2.3): a row above the reply's work row that says what the council
/// did ("Council of 3", "Magi: approved, 2 of 3"; while the seats work, the turn being written,
/// shimmering). Opened, it shows the Magi's votes or the Triumvirate's outcome, then every turn
/// (who did what, with which model), each of which opens to what that seat wrote. A turn being
/// written is open by itself while the row is open, unless it was closed by hand. All of it is
/// the PC's and the models' text, drawn as plain text or through MarkdownView.
@MainActor
struct CouncilCardView: View {
    let message: ChatMessage
    let controller: ChatController
    @State private var open = false
    /// Turns opened (true) or closed (false) by hand, by turn id.
    @State private var turnChoice: [String: Bool] = [:]

    var body: some View {
        if let record = message.council {
            let label = Council.label(message)
            let badge = Council.badge(record, label: label)
            VStack(alignment: .leading, spacing: Theme.Space.xs) {
                Button {
                    withAnimation(Theme.Motion.menu) {
                        open.toggle()
                    }
                } label: {
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        Image(systemName: "person.3")
                            .font(.footnote.weight(Theme.iconWeight))
                            .foregroundStyle(Theme.textTertiary)
                        labelView(label)
                            .font(.subheadline)
                            .multilineTextAlignment(.leading)
                            .lineLimit(3)
                        if !badge.isEmpty {
                            Text(verbatim: badge)
                                .font(.caption.weight(.medium))
                                .foregroundStyle(Theme.textTertiary)
                                .padding(.horizontal, 6)
                                .padding(.vertical, 1)
                                .overlay(Capsule().strokeBorder(Theme.border, lineWidth: 1))
                        }
                        Image(systemName: "chevron.right")
                            .font(.caption.weight(Theme.iconWeight))
                            .foregroundStyle(Theme.textTertiary)
                            .rotationEffect(.degrees(open ? 90 : 0))
                    }
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(verbatim: badge.isEmpty ? label.text : "\(label.text), \(badge)"))
                .accessibilityHint(Text(verbatim: open ? "Hides the council’s work" : "Shows the council’s work"))

                if open {
                    CouncilWork(message: message, record: record, rowLabel: label.text, controller: controller, turnChoice: $turnChoice)
                        .transition(.opacity)
                }
            }
        }
    }

    @ViewBuilder
    private func labelView(_ label: Council.RowLabel) -> some View {
        if label.live {
            ShimmerText(text: label.text, active: true)
                .foregroundStyle(Theme.textSecondary)
        } else {
            Text(verbatim: label.text)
                .foregroundStyle(Theme.textSecondary)
        }
    }
}

/// The opened council: the Magi's votes or the Triumvirate's outcome, every turn, and a line about
/// the final answer.
private struct CouncilWork: View {
    let message: ChatMessage
    let record: CouncilRecord
    let rowLabel: String
    let controller: ChatController
    @Binding var turnChoice: [String: Bool]

    var body: some View {
        let live = Council.isLive(message)
        let foot = Council.footLine(record)
        let links = controller.councilLinks()
        VStack(alignment: .leading, spacing: Theme.Space.sm) {
            if record.style == "magi" {
                MagiBlock(record: record)
            } else if let tri = Council.triView(record, steps: message.steps) {
                TriBlock(view: tri, record: record, rowLabel: rowLabel)
            }
            VStack(alignment: .leading, spacing: 0) {
                ForEach(record.turns) { turn in
                    TurnRow(
                        turn: turn,
                        record: record,
                        title: Council.turnTitle(turn, record: record, steps: message.steps),
                        live: live,
                        links: links,
                        controller: controller,
                        open: binding(for: turn, live: live)
                    )
                }
            }
            if !foot.isEmpty {
                Text(verbatim: foot)
                    .font(.footnote)
                    .foregroundStyle(Theme.textTertiary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.leading, Theme.Space.sm)
        .overlay(alignment: .leading) {
            Rectangle()
                .fill(Theme.borderStrong)
                .frame(width: 2)
        }
    }

    /// A turn is open when it was opened by hand, or (until it is closed by hand) while it is
    /// being written.
    private func binding(for turn: CouncilTurn, live: Bool) -> Binding<Bool> {
        Binding(
            get: { turnChoice[turn.id] ?? (live && turn.status == "running") },
            set: { turnChoice[turn.id] = $0 }
        )
    }
}

/// One turn: a status dot, who did what, the model, tokens and time (or why it didn't work). It
/// opens to what the seat wrote, with Copy. The PC never checks a seat's links, so they follow
/// the live link rule (`links`, nil when it doesn't apply to the chat).
private struct TurnRow: View {
    let turn: CouncilTurn
    let record: CouncilRecord
    let title: String
    let live: Bool
    let links: Set<String>?
    let controller: ChatController
    @Binding var open: Bool

    private var meta: String {
        var bits = [Council.turnMeta(turn, record: record)]
        if ["error", "skipped", "stopped"].contains(turn.status) && !turn.error.isEmpty {
            bits.append(turn.error)
        }
        if turn.cut {
            bits.append("ran out of room")
        }
        return bits.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    var body: some View {
        let writing = turn.isActive && live
        let canOpen = !turn.text.isEmpty || turn.isActive
        let shownTitle = writing && !title.hasSuffix("…") ? title + "…" : title
        let meta = self.meta
        VStack(alignment: .leading, spacing: Theme.Space.xxs) {
            Button {
                withAnimation(Theme.Motion.menu) {
                    open.toggle()
                }
            } label: {
                HStack(alignment: .firstTextBaseline, spacing: Theme.Space.xs) {
                    // (The dot's middle sits a little above the title's baseline, as a letter's.)
                    StatusDot(status: turn.shownStatus, denied: turn.vote == "deny", live: writing)
                        .alignmentGuide(.firstTextBaseline) { d in d[VerticalAlignment.center] + 4.5 }
                    VStack(alignment: .leading, spacing: 1) {
                        if writing {
                            ShimmerText(text: shownTitle, active: true)
                                .font(.subheadline)
                                .foregroundStyle(Theme.text)
                        } else {
                            Text(verbatim: shownTitle)
                                .font(.subheadline)
                                .foregroundStyle(Theme.text)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if !meta.isEmpty {
                            Text(verbatim: meta)
                                .font(.footnote)
                                .foregroundStyle(turn.status == "error" ? Theme.warning : Theme.textTertiary)
                                .lineLimit(3)
                        }
                    }
                    Spacer(minLength: Theme.Space.xs)
                    if canOpen {
                        Image(systemName: "chevron.right")
                            .font(.caption.weight(Theme.iconWeight))
                            .foregroundStyle(Theme.textTertiary)
                            .rotationEffect(.degrees(open ? 90 : 0))
                    }
                }
                .padding(.vertical, 6)
                .frame(minHeight: 44, alignment: .topLeading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(!canOpen)
            .accessibilityLabel(Text(verbatim: [shownTitle, Council.statusWord(turn.shownStatus), meta].filter { !$0.isEmpty }.joined(separator: ". ")))
            .accessibilityHint(Text(verbatim: canOpen ? (open ? "Hides what this seat wrote" : "Shows what this seat wrote") : ""))

            if open && canOpen {
                Group {
                    if turn.text.isEmpty {
                        Text(verbatim: turn.thinking ? "Thinking…" : (turn.status == "waiting" ? "Waiting for its turn…" : "Writing…"))
                            .font(.footnote)
                            .foregroundStyle(Theme.textTertiary)
                    } else {
                        VStack(alignment: .leading, spacing: Theme.Space.xs) {
                            MarkdownView(text: Council.turnMarkdown(turn.text, kind: turn.kind), allowed: links)
                            if !turn.isActive {
                                Button {
                                    controller.copyText(turn.text)
                                } label: {
                                    Label("Copy", systemImage: "doc.on.doc")
                                        .font(.footnote.weight(.medium))
                                        .foregroundStyle(Theme.textSecondary)
                                        .frame(minHeight: 44)
                                        .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel(Text(verbatim: "Copy what \(title) wrote"))
                            }
                        }
                    }
                }
                .padding(.leading, 16)
                .padding(.bottom, Theme.Space.xs)
                .transition(.opacity)
            }
        }
    }
}

/// The dot of a turn: accent when done (danger for a judge that denied), pulsing while it is
/// written, an outline while it waits or when the seat sat out, the warning colour when it
/// didn't work or was stopped.
private struct StatusDot: View {
    let status: String
    let denied: Bool
    let live: Bool

    var body: some View {
        Group {
            switch status {
            case "running":
                if live {
                    PulsingDot(color: Theme.accent, size: 8)
                } else {
                    Circle().fill(Theme.accent)
                }
            case "waiting":
                Circle().strokeBorder(Theme.borderStrong, lineWidth: 1.5)
            case "skipped":
                Circle().strokeBorder(Theme.textTertiary, lineWidth: 1.5)
            case "error", "stopped":
                Circle().fill(Theme.warning)
            default:
                Circle().fill(denied ? Theme.danger : Theme.accent)
            }
        }
        .frame(width: 8, height: 8)
        .accessibilityHidden(true)
    }
}

/// The Magi's votes: a tile per judge (name, role and model, the vote, the stakes it named), then
/// the result and what it needed.
private struct MagiBlock: View {
    let record: CouncilRecord

    var body: some View {
        let tiles = Council.magiTiles(record)
        let result = Council.magiResult(record)
        VStack(alignment: .leading, spacing: Theme.Space.xs) {
            if !tiles.isEmpty {
                HStack(alignment: .top, spacing: Theme.Space.xs) {
                    ForEach(tiles) { tile in
                        MagiTileView(tile: tile)
                    }
                }
            }
            if !result.title.isEmpty {
                let title = Text(verbatim: result.title).fontWeight(.semibold).foregroundColor(color(result.result))
                let detail = Text(verbatim: result.detail.isEmpty ? "" : " · \(result.detail)").foregroundColor(Theme.textSecondary)
                // Interpolation instead of `Text + Text` (deprecated in the iOS 26 SDK).
                Text("\(title)\(detail)")
                    .font(.footnote)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func color(_ result: String) -> Color {
        switch result {
        case "approved": return Theme.accent
        case "denied": return Theme.danger
        default: return Theme.warning
        }
    }
}

private struct MagiTileView: View {
    let tile: Council.MagiTile

    private var roleLine: String {
        [tile.seat.roleLabel, tile.seat.modelText].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private var voteColor: Color {
        switch tile.vote {
        case "approve": return Theme.accent
        case "deny": return Theme.danger
        default: return Theme.textSecondary
        }
    }

    private var edge: Color {
        switch tile.vote {
        case "approve": return Theme.accent.opacity(0.4)
        case "deny": return Theme.danger.opacity(0.45)
        default: return Theme.border
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(verbatim: tile.seat.name)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(Theme.text)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
            if !roleLine.isEmpty {
                Text(verbatim: roleLine)
                    .font(.caption2)
                    .foregroundStyle(Theme.textTertiary)
                    .lineLimit(2)
            }
            HStack(spacing: 3) {
                if tile.vote == "approve" {
                    Image(systemName: "checkmark")
                } else if tile.vote == "deny" {
                    Image(systemName: "xmark")
                }
                if tile.status == "running" && tile.vote.isEmpty {
                    ShimmerText(text: tile.voteText, active: true)
                } else {
                    Text(verbatim: tile.voteText)
                }
            }
            .font(.footnote.weight(.semibold))
            .foregroundStyle(voteColor)
            if !tile.stakes.isEmpty {
                Text(verbatim: "Stakes: \(Council.stakesWord(tile.stakes).lowercased())")
                    .font(.caption2)
                    .foregroundStyle(tile.stakes == "critical" ? Theme.warning : Theme.textTertiary)
            }
        }
        .padding(Theme.Space.xs)
        .frame(maxWidth: .infinity, alignment: .topLeading)
        .background(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .fill(Theme.surface)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.card, style: .continuous)
                .strokeBorder(edge, lineWidth: 1)
        )
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: [
            tile.seat.name, roleLine, tile.voteText,
            tile.stakes.isEmpty ? "" : "Stakes: \(Council.stakesWord(tile.stakes).lowercased())",
        ].filter { !$0.isEmpty }.joined(separator: ". ")))
    }
}

/// The Triumvirate's outcome: what came of it (when the row doesn't say it already), how hard
/// acting on it is to undo, the issues still open and the questions for the person.
private struct TriBlock: View {
    let view: Council.TriView
    let record: CouncilRecord
    let rowLabel: String

    private var tierColor: Color {
        switch view.tier {
        case 1: return Theme.warning
        case 2: return Theme.danger
        default: return Theme.textSecondary
        }
    }

    var body: some View {
        let same = Council.sameModelLine(record)
        VStack(alignment: .leading, spacing: Theme.Space.xs) {
            if !view.title.isEmpty && view.title != rowLabel {
                Text(verbatim: view.title)
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(view.open.isEmpty ? Theme.text : Theme.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if view.showsTier {
                let tier = Council.tierWords(view.tier)
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(verbatim: tier.label)
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(tierColor)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .overlay(Capsule().strokeBorder(tierColor.opacity(0.4), lineWidth: 1))
                    Text(verbatim: tier.help)
                        .font(.footnote)
                        .foregroundStyle(Theme.textSecondary)
                }
                .accessibilityElement(children: .combine)
            }
            if !view.open.isEmpty {
                TriList(heading: "Open issues", items: view.open)
            }
            if !view.questions.isEmpty {
                TriList(heading: "Questions for you", items: view.questions)
            }
            if !same.isEmpty {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: "info.circle")
                    Text(verbatim: same)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .font(.caption)
                .foregroundStyle(Theme.textTertiary)
                .accessibilityElement(children: .combine)
            }
        }
    }
}

private struct TriList: View {
    let heading: String
    let items: [String]

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(heading)
                .font(.caption.weight(.semibold))
                .foregroundStyle(Theme.textSecondary)
                .accessibilityAddTraits(.isHeader)
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Text(verbatim: "•")
                        .foregroundStyle(Theme.textTertiary)
                        .accessibilityHidden(true)
                    Text(verbatim: item)
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .font(.footnote)
            }
        }
    }
}
