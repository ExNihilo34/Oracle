import SwiftUI

/// The one work row of a reply that used tools (design 1.1, "The work row"). It takes the place of
/// the Thinking row for that reply; a reply without steps keeps `ThinkingView`.
///
/// While the reply is written it shows one live label (the thing happening now); when it is
/// finished, the PC's summary (`stepsSummary`) with a chevron. Opened, it is one timeline in the
/// order things happened: thinking passages and step lines, then every source with its number.
/// A step change is said once by `ChatController` (never letter by letter).
@MainActor
struct WorkRowView: View {
    let message: ChatMessage
    /// Answer text has come after the last step on screen (the label stops saying "Thinking…").
    let writing: Bool
    @Binding var expanded: Bool
    /// Answers a folder step's question and undoes its change (nil: no buttons).
    var controller: ChatController? = nil

    private var label: StepMerge.WorkLabel {
        StepMerge.workLabel(
            stepsSummary: message.stepsSummary,
            live: message.pending,
            steps: message.steps,
            writing: writing,
            thinkingMs: message.stats?.thinkingMs ?? 0
        )
    }

    var body: some View {
        let label = self.label
        VStack(alignment: .leading, spacing: Theme.Space.xs) {
            Button {
                withAnimation(Theme.Motion.menu) {
                    expanded.toggle()
                }
            } label: {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    if !label.live {
                        Image(systemName: StepMerge.rowSymbol(message.steps))
                            .font(.footnote.weight(Theme.iconWeight))
                            .foregroundStyle(Theme.textTertiary)
                    }
                    labelView(label)
                        .font(.subheadline)
                        .multilineTextAlignment(.leading)
                        .lineLimit(3)
                    Image(systemName: "chevron.right")
                        .font(.caption.weight(Theme.iconWeight))
                        .foregroundStyle(Theme.textTertiary)
                        .rotationEffect(.degrees(expanded ? 90 : 0))
                }
                .frame(minHeight: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(label.text)
            .accessibilityHint(expanded ? "Hides the steps" : "Shows the steps")

            if expanded {
                WorkTimeline(message: message, controller: controller)
                    .transition(.opacity)
            }
        }
    }

    @ViewBuilder
    private func labelView(_ label: StepMerge.WorkLabel) -> some View {
        if label.live {
            ThinkingReadout(id: message.id, created: message.createdAt, label: label.thinking ? "" : label.text,
                            waiting: label.waiting)
                .foregroundStyle(label.waiting ? Theme.warning : Theme.textSecondary)
        } else {
            WorkRowView.summary(label.text)
        }
    }

    /// The summary with the phrase that says web search failed in the warning colour. (It also
    /// says so in words, so nothing depends on the colour alone.)
    static func summary(_ text: String) -> Text {
        let parts = StepMerge.summaryParts(text)
        guard let first = parts.first else {
            return Text(verbatim: text).foregroundColor(Theme.textSecondary)
        }
        let separator = Text(verbatim: " · ").foregroundColor(Theme.textTertiary)
        var line = Text(verbatim: first.text).foregroundColor(first.failed ? Theme.warning : Theme.textSecondary)
        for part in parts.dropFirst() {
            let piece = Text(verbatim: part.text).foregroundColor(part.failed ? Theme.warning : Theme.textSecondary)
            // Interpolation instead of `Text + Text` (deprecated in the iOS 26 SDK).
            line = Text("\(line)\(separator)\(piece)")
        }
        return line
    }
}

/// The opened work row: thinking passages and step lines in the order they happened, then the
/// numbered list of every source of the reply.
private struct WorkTimeline: View {
    let message: ChatMessage
    let controller: ChatController?
    /// The folds that are open. Kept here, because a step out of view may be drawn anew.
    @State private var openFolds: Set<String> = []

    var body: some View {
        let items = StepMerge.timeline(reasoning: message.reasoning, steps: message.steps)
        let sources = StepMerge.ordered(message.sources)
        VStack(alignment: .leading, spacing: Theme.Space.xs) {
            // Of a long reply only the groups on screen are drawn.
            LazyVStack(alignment: .leading, spacing: Theme.Space.xs) {
                ForEach(StepMerge.groups(items)) { group in
                    VStack(alignment: .leading, spacing: Theme.Space.xs) { drawn(group.items) }
                }
            }
            if !sources.isEmpty {
                SourceList(sources: sources)
                    .padding(.top, Theme.Space.xxs)
            }
        }
        .padding(.leading, Theme.Space.sm)
        .overlay(alignment: .leading) {
            Rectangle()
                .fill(Theme.borderStrong)
                .frame(width: 2)
        }
    }

    private func drawn(_ items: ArraySlice<StepMerge.TimelineItem>) -> some View {
        ForEach(items) { item in
            switch item.kind {
            case .thinking(let text):
                Text(verbatim: text)
                    .font(.subheadline)
                    .foregroundStyle(Theme.textSecondary)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.vertical, 2)
            case .step(let step):
                StepLine(step: step, live: message.pending, controller: controller, openFolds: $openFolds)
            }
        }
    }
}

/// One step: icon, title, detail (the query, the site, the file name, the screen action), then the
/// result on the right, or the error under it in the warning colour. All of it is the PC's text
/// and drawn as plain text.
private struct StepLine: View {
    let step: ToolStep
    /// The reply is still being written (a waiting step can be answered).
    var live = false
    var controller: ChatController? = nil
    /// The open folds of the whole work row, each as "step id/title".
    @Binding var openFolds: Set<String>
    /// The question whose answer is on its way or sent. A step may ask again, with another id.
    @State private var answered: String?
    @State private var confirmingUndo = false

    private var status: String { step.shownStatus }

    private var title: String {
        let text = step.title.trimmingCharacters(in: .whitespacesAndNewlines)
        return text.isEmpty ? "Used a tool" : text
    }

    private var detail: String { step.detail.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var result: String {
        if status == "stopped" { return "Stopped" }
        if step.failed { return "" }
        return step.result.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var errorText: String {
        step.failed ? step.error.trimmingCharacters(in: .whitespacesAndNewlines) : ""
    }

    /// A long reply wrote down how far it was (Oracle 3.12).
    private var hasNote: Bool {
        status == "done" && !step.note.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }

    /// The question on the PC's bar, when it says more than the detail does.
    private var ask: String {
        guard status == "waiting" else { return "" }
        let text = step.ask.trimmingCharacters(in: .whitespacesAndNewlines)
        return text == detail ? "" : text
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack(alignment: .firstTextBaseline, spacing: Theme.Space.xs) {
                Image(systemName: step.symbol)
                    .font(.footnote.weight(Theme.iconWeight))
                    .foregroundStyle(step.failed ? Theme.warning : Theme.textTertiary)
                    .frame(width: 18)
                VStack(alignment: .leading, spacing: 1) {
                    Text(verbatim: title)
                        .font(.subheadline)
                        .foregroundStyle(Theme.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !detail.isEmpty {
                        Text(verbatim: detail)
                            .font(.footnote)
                            .foregroundStyle(Theme.textSecondary)
                            .lineLimit(2)
                            .truncationMode(.tail)
                    }
                }
                Spacer(minLength: Theme.Space.xs)
                if step.isActive {
                    PulsingDot(color: Theme.accent, size: 6)
                } else if !result.isEmpty {
                    Text(verbatim: result)
                        .font(Theme.Typeface.meta)
                        .foregroundStyle(Theme.textTertiary)
                        .lineLimit(1)
                }
            }
            if !errorText.isEmpty {
                Text(verbatim: errorText)
                    .font(.footnote)
                    .foregroundStyle(Theme.warning)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 26)
            }
            if !ask.isEmpty {
                Text(verbatim: ask)
                    .font(.footnote)
                    .foregroundStyle(Theme.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 26)
            }
            let why = Permissions.asking(step)
            if !why.isEmpty {
                Text(verbatim: why)
                    .font(.footnote)
                    .foregroundStyle(Theme.accent)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 26)
            }
            if step.auto {
                Label(Permissions.allowed, systemImage: "checkmark.shield")
                    .font(.footnote)
                    .foregroundStyle(Theme.accent)
                    .padding(.leading, 26)
            }
            if status == "waiting" && step.kind == "screen" {
                Text(verbatim: step.asksAboutScreen ? StepMerge.screenWaitingHere : StepMerge.screenWaiting)
                    .font(.footnote)
                    .foregroundStyle(Theme.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 26)
            }
            if step.asksOnStep {
                folderParts
            }
            if hasNote {
                codeFold("The notes", step.note, height: 44)
            }
        }
        .padding(.vertical, 4)
        .frame(minHeight: 32, alignment: .leading)
        .accessibilityElement(children: step.asksOnStep || hasNote ? .contain : .combine)
        .confirmationDialog("Undo this change?", isPresented: $confirmingUndo, titleVisibility: .visible) {
            Button("Undo") {
                guard let controller else { return }
                Task { await controller.undoChange(step) }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(undoMessage)
        }
    }

    /// The program of a code step: open while it waits for the OK, folded away afterwards
    /// together with what it printed and the error it ended with.
    @ViewBuilder
    private var codeParts: some View {
        let code = step.code.trimmingCharacters(in: .whitespacesAndNewlines)
        let output = step.output.trimmingCharacters(in: .whitespacesAndNewlines)
        let problem = step.problem.trimmingCharacters(in: .whitespacesAndNewlines)
        if status == "waiting" {
            if !code.isEmpty {
                CodeTextView(text: step.code, label: step.codeName)
                    .padding(.leading, 26)
            }
            if step.tool != "running_programs" {
                Text(verbatim: StepMerge.codeCaution)
                    .font(.footnote)
                    .foregroundStyle(Theme.textSecondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.leading, 26)
            }
        } else {
            if !code.isEmpty {
                codeFold(step.codeName, step.code)
            }
            if !output.isEmpty {
                codeFold("What it printed", step.output)
            }
            if !problem.isEmpty {
                codeFold("The error", step.problem)
            }
        }
    }

    private func isOpen(_ title: String) -> Binding<Bool> {
        let key = "\(step.id)/\(title)"
        return Binding {
            openFolds.contains(key)
        } set: { open in
            openFolds.remove(key)
            if open { openFolds.insert(key) }
        }
    }

    private func codeFold(_ title: String, _ text: String, height: CGFloat? = nil) -> some View {
        DisclosureGroup(isExpanded: isOpen(title)) {
            CodeTextView(text: text, label: title)
        } label: {
            Text(verbatim: title)
                .font(.footnote)
                .foregroundStyle(Theme.textSecondary)
                .frame(minHeight: height)
                .contentShape(Rectangle())
        }
        .tint(Theme.textTertiary)
        .padding(.leading, 26)
    }

    private var undoMessage: String {
        switch step.tool {
        case "delete_file": return "The file comes back where it was."
        case "move_file": return "The file goes back where it was."
        default: return "The file goes back to how it was before this change."
        }
    }

    /// A folder step: the change (before the OK, and under "What changed" after it), the three
    /// answers while it waits, and Undo once it is done.
    /// A code step (Oracle 2.6) shows the program instead of a diff, a caution above its two
    /// answers, and what the program printed once it has run.
    @ViewBuilder
    private var folderParts: some View {
        let diff = step.diff.trimmingCharacters(in: .whitespacesAndNewlines)
        if step.kind == "code" {
            codeParts
        } else if !diff.isEmpty && status == "waiting" {
            if step.askOnce {
                AskTextView(diff: step.diff)
                    .padding(.leading, 26)
            } else {
                DiffView(diff: step.diff)
                    .padding(.leading, 26)
            }
        } else if !diff.isEmpty && status == "done" {
            DisclosureGroup(isExpanded: isOpen("What changed")) {
                DiffView(diff: step.diff)
            } label: {
                Text("What changed")
                    .font(.footnote)
                    .foregroundStyle(Theme.textSecondary)
            }
            .tint(Theme.textTertiary)
            .padding(.leading, 26)
        }
        if status == "waiting" && live, let controller {
            VStack(alignment: .leading, spacing: Theme.Space.xs) {
                ForEach(StepMerge.answers(for: step), id: \.answer) { item in
                    Button {
                        let question = step.askId
                        guard answered != question else { return }
                        answered = question
                        Task {
                            if !(await controller.answerStep(step, item.answer)), answered == question { answered = nil }
                        }
                    } label: {
                        Text(item.label)
                            .font(.subheadline.weight(item.answer == "allow" ? .semibold : .regular))
                            .frame(maxWidth: .infinity, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(item.answer == "allow" ? Theme.onAccent : Theme.text)
                    .background(item.answer == "allow" ? Theme.accent : Theme.surfaceRaised,
                                in: RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous)
                        .strokeBorder(item.answer == "allow" ? Color.clear : Theme.border))
                    .disabled(answered == step.askId)
                }
            }
            .padding(.leading, 26)
            .padding(.top, Theme.Space.xxs)
        }
        if status == "done" && !step.change.isEmpty && controller != nil {
            if step.undone {
                Text("Undone")
                    .font(.caption)
                    .foregroundStyle(Theme.textTertiary)
                    .padding(.leading, 26)
            } else {
                Button("Undo") { confirmingUndo = true }
                    .font(.footnote)
                    .buttonStyle(.bordered)
                    .tint(Theme.textSecondary)
                    .frame(minHeight: 44)
                    .padding(.leading, 26)
            }
        }
    }
}

/// A program, or what one printed: plain monospaced text. Long lines wrap and the box scrolls
/// down only: the person is asked to allow exactly what they see, so nothing may sit off to the
/// side of the screen.
private struct CodeTextView: View {
    let text: String
    let label: String
    @State private var copied = false

    var body: some View {
        VStack(alignment: .trailing, spacing: Theme.Space.xxs) {
            box
            // (below the box, so that it never covers a line; a selection ends at each piece)
            Button {
                UIPasteboard.general.string = text
                copied = true
            } label: {
                Label(copied ? "Copied" : "Copy all", systemImage: copied ? "checkmark" : "doc.on.doc")
                    .font(.caption)
                    .foregroundStyle(Theme.textSecondary)
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
        }
        .onChange(of: text) { copied = false }
    }

    private var box: some View {
        ScrollView(.vertical, showsIndicators: true) {
            // (in pieces: iOS leaves a single very tall text blank, and a program may be of any length)
            let pieces = CodePieces.of(text)
            let lazy = pieces.count <= CodePieces.maxAtOnce ? 0 : pieces.count - CodePieces.lastAtOnce
            VStack(alignment: .leading, spacing: 0) {
                if lazy > 0 {
                    LazyVStack(alignment: .leading, spacing: 0) { drawn(pieces, 0..<lazy) }
                }
                drawn(pieces, lazy..<pieces.count)
            }
            .padding(Theme.Space.xs)
        }
        .frame(maxHeight: 280)
        .background(Theme.codeBg, in: RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous).strokeBorder(Theme.border))
        .accessibilityLabel(label)
        .accessibilityValue(text)
    }

    private func drawn(_ pieces: [String], _ range: Range<Int>) -> some View {
        ForEach(range, id: \.self) { index in
            Text(verbatim: pieces[index])
                .font(.system(.caption, design: .monospaced))
                .foregroundStyle(Theme.textSecondary)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// A change in a file as the PC shows it (a unified diff): added lines in the accent colour,
/// removed ones in the danger colour. Plain text only; it scrolls sideways for long lines.
/// All of an email, an event or a file the person is asked about (Oracle 3.6): words to read, so the
/// lines wrap and the whole text can be scrolled to its end.
private struct AskTextView: View {
    let diff: String

    var body: some View {
        ScrollView(.vertical) {
            Text(verbatim: StepMerge.askText(diff))
                .font(.footnote)
                .foregroundStyle(Theme.text)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(Theme.Space.sm)
        }
        .frame(maxHeight: 320)
        .fixedSize(horizontal: false, vertical: true)
        .background(Theme.codeBg, in: RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous).strokeBorder(Theme.border))
    }
}

private struct DiffView: View {
    let diff: String

    var body: some View {
        let lines = StepMerge.diffLines(diff)
        ScrollView(.horizontal, showsIndicators: false) {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(Array(lines.enumerated()), id: \.offset) { _, line in
                    Text(verbatim: line.text.isEmpty ? " " : line.text)
                        .font(.system(.caption, design: .monospaced))
                        .foregroundStyle(color(line.kind))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(background(line.kind))
                }
            }
            .padding(Theme.Space.xs)
        }
        .frame(maxHeight: 280)
        .background(Theme.codeBg, in: RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: Theme.Radius.row, style: .continuous).strokeBorder(Theme.border))
        .accessibilityLabel("What changes in the file")
    }

    private func color(_ kind: String) -> Color {
        switch kind {
        case "add": return Theme.accent
        case "del": return Theme.danger
        case "hunk", "file": return Theme.textTertiary
        default: return Theme.textSecondary
        }
    }

    private func background(_ kind: String) -> Color {
        switch kind {
        case "add": return Theme.accent.opacity(0.12)
        case "del": return Theme.danger.opacity(0.10)
        default: return .clear
        }
    }
}

/// Every source of a reply with its number, at the end of the opened work row.
private struct SourceList: View {
    let sources: [Source]
    @Environment(\.openURL) private var openURL

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Sources")
                .font(.caption.weight(.medium))
                .foregroundStyle(Theme.textTertiary)
                .accessibilityAddTraits(.isHeader)
            ForEach(sources) { source in
                row(source)
            }
        }
    }

    @ViewBuilder
    private func row(_ source: Source) -> some View {
        let name = StepMerge.sourceName(source)
        let title = source.title.trimmingCharacters(in: .whitespacesAndNewlines)
        let content = HStack(alignment: .firstTextBaseline, spacing: Theme.Space.xs) {
            Text(verbatim: "\(source.n)")
                .font(Theme.Typeface.meta)
                .foregroundStyle(Theme.textTertiary)
                .frame(minWidth: 18, alignment: .trailing)
            VStack(alignment: .leading, spacing: 1) {
                Text(verbatim: name)
                    .font(.footnote)
                    .foregroundStyle(Theme.textSecondary)
                    .lineLimit(1)
                if source.kind == "web" && !title.isEmpty {
                    Text(verbatim: title)
                        .font(.footnote)
                        .foregroundStyle(Theme.textTertiary)
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 0)
        }
        .frame(minHeight: 32)
        if let url = StepMerge.webURL(source) {
            Button {
                openURL(url)
            } label: {
                content
                    .frame(minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel(Text(verbatim: "Source \(source.n): \(name)"))
            .accessibilityHint("Opens the page in your browser")
        } else {
            content
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(Text(verbatim: "Source \(source.n): \(name)"))
        }
    }
}
