import Foundation

/// The Council (Oracle 2.3, docs/API.md "The council"): several local models work on a reply
/// together. The words and the rules, as pure functions (no UI, so OracleTests can check them).
/// The web app has the same in `oracle/web/assets/ui/council.js`: keep the two in step.
///
/// The style belongs to a chat (`Chat.council`, absent = Off). It is sent with send, regenerate and
/// a queued message, and changed with PATCH; a chat not made yet starts with the setting
/// `councilDefault`. Shown only when the PC lists "council" in Status.features and its setting
/// `council` (the Council button) isn't off. Who sits in each style's seats is set on the PC
/// (Settings → Council); the phone changes no settings.
enum Council {
    static let styles = ["off", "merge", "review", "debate", "route", "triumvirate", "magi"]
    /// The styles with seats of their own (all but Off).
    static let storedStyles = Array(styles.dropFirst())

    static let title = "Council"
    static let footnote = "For this chat. A council takes longer than one model: each seat writes first."
    static let seatsOnPC = "Choose who sits in each style’s seats, and their models, on your PC in Settings → Council."

    static func isStyle(_ value: String) -> Bool {
        styles.contains(value)
    }

    /// A chat's stored style as the picker understands it ("" and unknown values are Off).
    static func style(_ stored: String) -> String {
        isStyle(stored) ? stored : "off"
    }

    /// The style's name and its line of help in the sheet.
    struct Words: Equatable {
        let label: String
        let help: String
    }

    static func words(_ style: String) -> Words {
        switch style {
        case "merge":
            return Words(label: "Merge", help: "Every seat answers; the chair combines")
        case "review":
            return Words(label: "Review", help: "Seat 1 drafts; the others critique it")
        case "debate":
            return Words(label: "Debate", help: "Seats improve after reading each other")
        case "route":
            return Words(label: "Route", help: "The chair picks the best seat each time")
        case "triumvirate":
            return Words(label: "Triumvirate", help: "Contract, build, review, fix, optimize")
        case "magi":
            return Words(label: "Magi", help: "Three judges vote on the reply")
        default:
            return Words(label: "Off", help: "One model answers")
        }
    }

    /// The label of a seat's role (any style).
    static func roleLabel(_ role: String) -> String {
        switch role {
        case "creative": return "Creative"
        case "skeptic": return "Skeptic"
        case "expert": return "Expert"
        case "teacher": return "Teacher"
        case "custom": return "Custom"
        case "builder": return "Builder"
        case "reviewer": return "Reviewer"
        case "optimizer": return "Optimizer"
        case "scientist": return "Scientist"
        case "protector": return "Protector"
        case "intuitive": return "Intuitive"
        case "chair": return "Chair"
        default: return "Analyst"
        }
    }

    /// "A", "A and B", "A, B and C".
    static func joinNames(_ names: [String]) -> String {
        guard names.count > 1, let last = names.last else { return names.joined() }
        return names.dropLast().joined(separator: ", ") + " and " + last
    }

    /// "3 seats: Analyst, Creative and Skeptic." for the sheet ("" when the lineup isn't known).
    static func lineupLine(_ lineups: CouncilLineups?, style: String) -> String {
        guard storedStyles.contains(style), let seats = lineups?.byStyle[style]?.seats, !seats.isEmpty else { return "" }
        let names = seats.map { seat -> String in
            let name = seat.name.trimmingCharacters(in: .whitespacesAndNewlines)
            return name.isEmpty ? roleLabel(seat.role) : name
        }
        return "\(seats.count == 1 ? "1 seat" : "\(seats.count) seats"): \(joinNames(names))."
    }

    // MARK: A reply's council (Message.council)

    /// The council is still at work on this reply (its seats, before the final answer).
    static func isLive(_ message: ChatMessage) -> Bool {
        guard let record = message.council else { return false }
        return message.pending && record.phase == "seats"
    }

    /// The turn being written now (the first running one, else the first waiting one).
    static func activeTurn(_ record: CouncilRecord) -> CouncilTurn? {
        record.turns.first(where: { $0.status == "running" }) ?? record.turns.first(where: { $0.status == "waiting" })
    }

    /// The seat of a turn (n 0 is the chair) as the record has it.
    static func seat(_ record: CouncilRecord, _ n: Int?) -> CouncilSeat? {
        guard let n else { return nil }
        if n == 0 {
            return CouncilSeat(n: 0, name: "The chair", role: "chair", roleLabel: "Chair",
                               modelId: record.chair.modelId, modelName: record.chair.modelName)
        }
        return record.seats.first(where: { $0.n == n })
    }

    /// What each kind of turn is called on its own.
    static func kindWord(_ kind: String) -> String {
        switch kind {
        case "draft": return "Answer"
        case "critique": return "Critique"
        case "revision": return "Improved answer"
        case "route": return "Choice of seat"
        case "contract": return "Contract"
        case "build": return "Build"
        case "review": return "Review"
        case "fix": return "Fixes"
        case "spot-check": return "Spot check"
        case "optimize": return "Debug and optimize"
        case "delta-review": return "Review of the changes"
        case "proposal": return "Proposed reply"
        case "vote": return "Vote"
        case "amend": return "Amended reply"
        default: return "Work"
        }
    }

    /// The title of a turn: its step's title (the PC's words), else the seat's name and the work.
    static func turnTitle(_ turn: CouncilTurn, record: CouncilRecord, steps: [ToolStep]) -> String {
        if let step = steps.first(where: { $0.id == turn.id }) {
            let title = step.title.trimmingCharacters(in: .whitespacesAndNewlines)
            if !title.isEmpty { return title }
        }
        let name = seat(record, turn.seat)?.name ?? ""
        return "\(name.isEmpty ? "The council" : name): \(kindWord(turn.kind))"
    }

    /// The line under a turn: its model, how much it wrote and how long it took.
    static func turnMeta(_ turn: CouncilTurn, record: CouncilRecord) -> String {
        var bits: [String] = []
        if let model = seat(record, turn.seat)?.modelText, !model.isEmpty {
            bits.append(model)
        }
        if let tokens = turn.tokens, tokens > 0 {
            bits.append(tokens == 1 ? "1 token" : "\(tokens.formatted()) tokens")
        }
        if let ms = turn.ms, ms > 0 {
            bits.append(ms < 1000 ? "under 1 s" : "\(Int((Double(ms) / 1000).rounded())) s")
        }
        return bits.joined(separator: " · ")
    }

    /// A turn's status in words.
    static func statusWord(_ status: String) -> String {
        switch status {
        case "waiting": return "Waiting"
        case "running": return "Writing"
        case "error": return "Didn’t work"
        case "stopped": return "Stopped"
        case "skipped": return "Sat out"
        default: return "Done"
        }
    }

    /// The council's part of a finished reply's summary, as the PC writes it
    /// (oracle/tools/prompt.py council_phrase): the Magi's count, the Triumvirate's outcome,
    /// "Chose Analyst" or "Council of 3".
    static func phrase(_ steps: [ToolStep]) -> String {
        let council = steps.filter { $0.kind == "council" }
        if council.isEmpty { return "" }
        for stage in ["tally", "summary", "route"] {
            if let found = council.last(where: { $0.stage == stage && $0.status == "done" }) {
                let title = found.title
                return stage == "tally" ? "Magi: " + title.prefix(1).lowercased() + title.dropFirst() : title
            }
        }
        let seats = Set(council.compactMap { $0.status == "done" ? $0.seat : nil }.filter { $0 > 0 })
        if seats.isEmpty { return "" }
        return seats.count == 1 ? "Council of 1" : "Council of \(seats.count)"
    }

    /// A finished reply's summary without the council's part (the council has a row of its own).
    static func withoutCouncil(_ summary: String, steps: [ToolStep]) -> String {
        let council = phrase(steps)
        if council.isEmpty { return summary }
        if summary == council { return "" }
        let lead = council + " · "
        return summary.hasPrefix(lead) ? String(summary.dropFirst(lead.count)) : summary
    }

    /// The steps of the work row: everything but the council's (its own row shows those).
    static func nonCouncilSteps(_ steps: [ToolStep]) -> [ToolStep] {
        steps.filter { $0.kind != "council" }
    }

    /// The reply as its work row sees it: without the council's steps and the council's part of
    /// the summary. A reply without a council is returned as it is.
    static func workMessage(_ message: ChatMessage) -> ChatMessage {
        guard message.council != nil, message.steps.contains(where: { $0.kind == "council" }) else { return message }
        var work = message
        work.stepsSummary = withoutCouncil(message.stepsSummary, steps: message.steps)
        work.steps = nonCouncilSteps(message.steps)
        return work
    }

    /// What the council's row says: while the seats work, the turn being written ("Analyst is
    /// answering…"); afterwards the PC's phrase ("Council of 3", "Magi: approved, 2 of 3").
    struct RowLabel: Equatable {
        let text: String
        let live: Bool
    }

    static func label(_ message: ChatMessage) -> RowLabel {
        guard let record = message.council else { return RowLabel(text: "", live: false) }
        if isLive(message) {
            if let turn = activeTurn(record) {
                let title = turnTitle(turn, record: record, steps: message.steps)
                return RowLabel(text: title.hasSuffix("…") || title.hasSuffix(".") ? title : title + "…", live: true)
            }
            return RowLabel(text: "\(words(record.style).label) council at work…", live: true)
        }
        let said = phrase(message.steps)
        if !said.isEmpty { return RowLabel(text: said, live: false) }
        let done = Set(record.turns.compactMap { $0.status == "done" ? $0.seat : nil }.filter { $0 > 0 })
        if !done.isEmpty { return RowLabel(text: done.count == 1 ? "Council of 1" : "Council of \(done.count)", live: false) }
        return RowLabel(text: "\(words(record.style).label) council", live: false)
    }

    /// The style's name next to the label, unless the label says it already (or is live).
    static func badge(_ record: CouncilRecord, label: RowLabel) -> String {
        let name = words(record.style).label
        if label.live || label.text.hasPrefix("Magi") || label.text.hasPrefix("Triumvirate") { return "" }
        return name
    }

    /// The line at the end of the opened row: the final answer's model, how long the seats took.
    static func footLine(_ record: CouncilRecord) -> String {
        var bits: [String] = []
        if record.phase != "seats", let final = record.final?.displayName, !final.isEmpty {
            bits.append("Final answer by \(final)")
        }
        if let ms = record.ms, ms >= 1000 {
            bits.append("the council took \(Int((Double(ms) / 1000).rounded())) s")
        }
        if record.sideBySide {
            bits.append("seats ran side by side")
        }
        let line = bits.joined(separator: ", ")
        guard let first = line.first else { return "" }
        return String(first).uppercased() + line.dropFirst() + "."
    }

    /// Adds a "councilText" event's text to its turn. `at` is where in the turn's text it starts,
    /// counted in Unicode scalars (as Python counts): text the app has already (a whole record
    /// sent meanwhile) is not added twice; a gap (an event missed) waits for the next record.
    /// Returns true when the text changed.
    @discardableResult
    static func applyText(_ record: inout CouncilRecord, turnId: String, at: Int, add: String) -> Bool {
        guard at >= 0, let index = record.turns.firstIndex(where: { $0.id == turnId }) else { return false }
        let have = Array(record.turns[index].text.unicodeScalars)
        if at > have.count { return false }
        var view = String.UnicodeScalarView()
        view.append(contentsOf: have[0..<at])
        view.append(contentsOf: add.unicodeScalars)
        let next = Array(view)
        if next.count <= have.count && have.starts(with: next) { return false }
        record.turns[index].text = String(view)
        if !add.isEmpty {
            record.turns[index].thinking = false
        }
        return true
    }

    // MARK: The Magi

    static func stakesWord(_ stakes: String) -> String {
        switch stakes {
        case "consequential": return "Consequential"
        case "critical": return "Critical"
        default: return "Routine"
        }
    }

    /// One judge's tile: the latest round's vote of that judge.
    struct MagiTile: Equatable, Identifiable {
        let seat: CouncilSeat
        let turn: CouncilTurn?
        /// "approve", "deny" or "" (no vote yet, or none could be read).
        let vote: String
        let stakes: String
        let status: String

        var id: Int { seat.n }

        /// What the tile says about the vote.
        var voteText: String {
            if vote == "approve" { return "Approve" }
            if vote == "deny" { return "Deny" }
            switch status {
            case "running": return "Voting…"
            case "skipped": return "Sat out"
            case "done": return "No clear vote"
            case "error", "stopped": return "No vote"
            default: return "Waiting"
            }
        }
    }

    static func magiTiles(_ record: CouncilRecord) -> [MagiTile] {
        guard record.style == "magi" else { return [] }
        let votes = record.turns.filter { $0.kind == "vote" }
        let round = votes.map(\.round).max() ?? 0
        return record.seats.map { seat in
            let turn = votes.last(where: { $0.seat == seat.n && $0.round == round }) ?? votes.last(where: { $0.seat == seat.n })
            var vote = ""
            var stakes = ""
            var status = seat.problem.isEmpty ? "waiting" : "skipped"
            if let turn {
                if turn.status == "done" && (turn.vote == "approve" || turn.vote == "deny") {
                    vote = turn.vote
                }
                if ["routine", "consequential", "critical"].contains(turn.stakes) {
                    stakes = turn.stakes
                }
                status = turn.status
            }
            return MagiTile(seat: seat, turn: turn, vote: vote, stakes: stakes, status: status)
        }
    }

    /// The Magi's result in words ("" title while nothing was counted).
    struct MagiOutcome: Equatable {
        let title: String
        let detail: String
        /// approved, denied, none, or pending.
        let result: String
    }

    static func magiResult(_ record: CouncilRecord) -> MagiOutcome {
        guard let magi = record.magi, ["approved", "denied", "none"].contains(magi.result) else {
            return MagiOutcome(title: "", detail: "", result: record.magi?.result ?? "")
        }
        if magi.result == "none" {
            return MagiOutcome(title: "No clear vote", detail: "The judges’ votes couldn’t be read, so the reply was written without them.", result: "none")
        }
        let of = magi.of ?? 3
        let approvals = magi.approvals ?? 0
        let required = magi.required ?? (magi.stakes == "critical" ? of : of / 2 + 1)
        let amended = (magi.round ?? 1) > 1
        let title = magi.result == "approved"
            ? "Approved\(amended ? " on the amended reply" : ""), \(approvals) of \(of)"
            : "Denied, \(approvals) of \(of) approved"
        let need = required >= of ? "all \(of) must approve" : "\(required) of \(of) must approve"
        return MagiOutcome(title: title, detail: "\(stakesWord(magi.stakes)) stakes: \(need).", result: magi.result)
    }

    // MARK: The Triumvirate

    /// How hard acting on the answer is to undo.
    static func tierWords(_ tier: Int) -> Words {
        switch tier {
        case 1: return Words(label: "Tier 1", help: "Changes you can undo")
        case 2: return Words(label: "Tier 2", help: "Hard to undo")
        default: return Words(label: "Tier 0", help: "Only informs")
        }
    }

    /// The Triumvirate's outcome in words.
    struct TriView: Equatable {
        /// The outcome ("" while it works).
        let title: String
        let tier: Int
        let open: [String]
        let questions: [String]
        let optimized: Bool
        let setAside: Bool
        let state: String

        /// The tier means something only when an answer was built.
        var showsTier: Bool { state != "unseated" && state != "no-answer" }
    }

    static func triView(_ record: CouncilRecord, steps: [ToolStep]) -> TriView? {
        guard record.style == "triumvirate", let tri = record.tri else { return nil }
        var title = steps.last(where: { $0.kind == "council" && $0.stage == "summary" && !$0.title.isEmpty })?.title ?? ""
        if title.isEmpty {
            switch tri.state {
            case "working": title = ""
            case "unseated": title = "The Triumvirate couldn’t sit"
            case "no-answer": title = "The Builder couldn’t build an answer"
            case "stopped": title = "Stopped"
            default: title = "Triumvirate"
            }
        }
        func list(_ items: [String]) -> [String] {
            Array(items.filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }.prefix(8))
        }
        let tier = (0...2).contains(tri.tier) ? tri.tier : 0
        return TriView(title: title, tier: tier, open: list(tri.open), questions: list(tri.questions),
                       optimized: tri.optimized, setAside: tri.setAside, state: tri.state)
    }

    /// "Builder and Optimizer used the same model." ("" when no two roles shared one).
    static func sameModelLine(_ record: CouncilRecord) -> String {
        let names = record.sameModel.filter { !$0.isEmpty }
        return names.count > 1 ? "\(joinNames(names)) used the same model." : ""
    }

    // MARK: What a seat wrote, for reading

    /// The headings seats write in the turns that have a form (oracle/council.py CONTRACT_HEADS
    /// and the others), by kind of turn.
    private static let reviewHeads = ["FINDINGS", "COVERAGE", "VERDICT"]

    static func formHeads(_ kind: String) -> [String]? {
        switch kind {
        case "contract": return ["GOAL", "CHECKS", "OUT OF SCOPE", "QUESTIONS", "SIDE-EFFECT TIER"]
        case "build": return ["ANSWER", "ASSUMPTIONS", "CONTRACT CONCERNS"]
        case "review", "spot-check", "delta-review": return reviewHeads
        case "fix": return ["RESOLUTIONS", "REVISED ANSWER"]
        case "optimize": return ["DEBUG LOG", "IMPROVEMENTS", "REVISED ANSWER"]
        case "vote": return ["REASONS", "CONDITIONS", "STAKES", "VOTE"]
        default: return nil
        }
    }

    private static func sentence(_ word: String) -> String {
        word.prefix(1).uppercased() + word.dropFirst().lowercased()
    }

    /// A turn's text for reading: the headings of a form in bold and in sentence case ("Out of
    /// scope"), each one a paragraph of its own, a review's [MAJOR] tags as words, and a one-word
    /// answer such as "STAKES: CRITICAL" in sentence case. What the seat wrote is otherwise left as
    /// it is (Copy gives it as written).
    static func turnMarkdown(_ text: String, kind: String) -> String {
        guard let heads = formHeads(kind) else { return text }
        let names = heads.map { NSRegularExpression.escapedPattern(for: $0) }.joined(separator: "|")
        let headPattern = "^[ \\t]*(?:#{1,6}[ \\t]+)?[*_]{0,2}(\(names))[*_]{0,2}[ \\t]*:[*_]{0,2}[ \\t]*(.*)$"
        var out = replacing(headPattern, in: text, options: [.caseInsensitive, .anchorsMatchLines]) { groups in
            let word = sentence(groups[1])
            let value = groups[2].trimmingCharacters(in: .whitespaces)
            if value.isEmpty { return "\n**\(word)**\n" }
            let shouted = value.range(of: "^[A-Z]{2,}$", options: .regularExpression) != nil
            return "\n**\(word):** \(shouted ? sentence(value) : value)\n"
        }
        if heads == reviewHeads {
            let severity = "^([ \\t]*(?:[-*+][ \\t]+|\\d+[.)][ \\t]+)?)\\[(BLOCKER|MAJOR|MINOR)\\][ \\t]*"
            out = replacing(severity, in: out, options: [.caseInsensitive, .anchorsMatchLines]) { groups in
                "\(groups[1])**\(sentence(groups[2])):** "
            }
        }
        while out.hasPrefix("\n") {
            out.removeFirst()
        }
        return replacing("\\n{3,}", in: out, options: []) { _ in "\n\n" }
    }

    /// Every match of `pattern` replaced with what `make` returns for its groups (group 0 is the
    /// whole match; a group that didn't take part is "").
    private static func replacing(_ pattern: String, in text: String, options: NSRegularExpression.Options,
                                  with make: ([String]) -> String) -> String {
        guard let regex = try? NSRegularExpression(pattern: pattern, options: options) else { return text }
        let source = text as NSString
        let matches = regex.matches(in: text, range: NSRange(location: 0, length: source.length))
        if matches.isEmpty { return text }
        var out = ""
        var from = 0
        for match in matches {
            out += source.substring(with: NSRange(location: from, length: match.range.location - from))
            var groups: [String] = []
            for index in 0..<match.numberOfRanges {
                let range = match.range(at: index)
                groups.append(range.location == NSNotFound ? "" : source.substring(with: range))
            }
            out += make(groups)
            from = match.range.location + match.range.length
        }
        out += source.substring(from: from)
        return out
    }
}
