import Foundation

/// What a reply did with its tools, as pure functions (no UI, so OracleTests can check them).
/// The web app has the same in `oracle/web/assets/ui/steps.js` (mergeStep, mergeSources, timeline,
/// chipPlan, summaryText, workLabel): keep the two in step.
enum StepMerge {
    /// The summary phrase that says every web search of a reply failed (drawn in the warning colour).
    static let failedPhrase = "Web search didn't work"
    /// The summary phrases that say a live lookup (Oracle 3.4) was tried and never worked, as the
    /// PC writes them (oracle/tools/prompt.py, _LIVE_FAILED). Drawn in the warning colour too.
    static let liveFailedPhrases = [
        "Couldn't check the weather", "Couldn't look for places", "Couldn't read the news",
        "Couldn't check the time", "Couldn't get directions", "Couldn't convert currency",
        "Couldn't look up a price", "Couldn't check the scores",
    ]
    /// A screen step waiting for the person at the PC.
    static let screenWaiting = "Waiting for your answer on the bar at the bottom of the screen."
    /// The same when it can also be answered here (Oracle 3.12), under the question.
    static let screenWaitingHere = "Answer here, or on the bar at the bottom of that computer’s screen."
    static let screenAnswers: [(answer: String, label: String)] = [("allow", "Allow"), ("deny", "Skip")]
    static let screenPauseAnswers: [(answer: String, label: String)] = [("allow", "Continue"), ("deny", "Stop")]
    /// A folder step waiting for the person (Oracle 2.4): the buttons are on the step.
    static let folderWaiting = "Waiting for your OK…"
    /// The answers to a folder step that asks, as the PC takes them, with their buttons' words.
    static let folderAnswers: [(answer: String, label: String)] = [
        ("allow", "Allow"), ("allow-all", "Allow all in this reply"), ("deny", "Don’t allow"),
    ]
    /// The answers to a code step (Oracle 2.6): asked before every run, so there is no "all".
    static let codeAnswers: [(answer: String, label: String)] = [
        ("allow", "Run it"), ("deny", "Don’t run"),
    ]
    /// The answers to a step that asks every time and is no program (Oracle 3.6: an email, an
    /// event, a file for Google Drive).
    static let onceAnswers: [(answer: String, label: String)] = [
        ("allow", "Allow"), ("deny", "Don’t allow"),
    ]
    /// What the person reads above those two buttons (the web app's words).
    static let codeCaution = "A program or a command can read, change and delete files on the computer it runs on and use the internet. "
        + "Run it only if you trust what this reply is doing."

    /// What an email, an event or a file is about, without the space the PC puts before each line.
    static func askText(_ diff: String) -> String {
        diff.split(separator: "\n", omittingEmptySubsequences: false)
            .map { $0.hasPrefix(" ") ? String($0.dropFirst()) : String($0) }
            .joined(separator: "\n")
    }

    /// The buttons of a step that asks on the step itself.
    static func answers(for step: ToolStep) -> [(answer: String, label: String)] {
        if step.kind == "screen" { return step.askKind == "pause" ? screenPauseAnswers : screenAnswers }
        return step.kind == "code" ? codeAnswers : step.askOnce ? onceAnswers : folderAnswers
    }

    // MARK: Merging stream events

    /// A `step` event's step put into a list: it replaces the step with the same id (keeping the
    /// old place in the thinking when the new one has none), or is added at the end.
    static func merge(_ step: ToolStep, into steps: [ToolStep]) -> [ToolStep] {
        guard !step.id.isEmpty else { return steps }
        var list = steps
        if let index = list.firstIndex(where: { $0.id == step.id }) {
            var updated = step
            if updated.at == nil {
                updated.at = list[index].at
            }
            list[index] = updated
        } else {
            list.append(step)
        }
        return list
    }

    /// The PC keeps this many steps of a reply (oracle/schema.py, MAX_STEPS).
    static let keptOnPC = 300

    /// The PC's copy of a reply's steps, with the earlier ones this screen still has. The PC keeps only
    /// the newest of a very long reply; what is being read must not go when that copy arrives.
    static func keepingEarlier(_ have: [ToolStep], with fresh: [ToolStep]) -> [ToolStep] {
        guard fresh.count >= keptOnPC else { return fresh }
        let news = Dictionary(fresh.map { ($0.id, $0) }, uniquingKeysWith: { _, last in last })
        let known = Set(have.map(\.id))
        guard have.contains(where: { news[$0.id] == nil }) else { return fresh }
        return have.map { news[$0.id] ?? $0 } + fresh.filter { !known.contains($0.id) }
    }

    /// The same for a whole message (nil: this screen doesn't have it).
    static func keepingEarlier(_ have: ChatMessage?, with fresh: ChatMessage) -> ChatMessage {
        guard let have, have.id == fresh.id else { return fresh }
        var message = fresh
        message.steps = keepingEarlier(have.steps, with: fresh.steps)
        return message
    }

    /// A `step` event's sources put into a reply's: one whose number is there already replaces it,
    /// any other is added.
    static func merge(sources incoming: [Source], into have: [Source]) -> [Source] {
        var list = have
        for source in incoming where source.n >= 1 {
            if let index = list.firstIndex(where: { $0.n == source.n }) {
                list[index] = source
            } else {
                list.append(source)
            }
        }
        return list
    }

    /// The sources as they are shown: one per number (the last wins), by number.
    static func ordered(_ sources: [Source]) -> [Source] {
        var byNumber: [Int: Source] = [:]
        for source in sources where source.n >= 1 {
            byNumber[source.n] = source
        }
        return byNumber.keys.sorted().compactMap { byNumber[$0] }
    }

    // MARK: The typewriter

    /// The steps that are on screen while a reply is written out letter by letter: a step waits
    /// until the text and thinking that arrived before it are shown (its gate). A step without a
    /// gate (it was there when the reply was first seen) is shown at once.
    static func visibleSteps(_ steps: [ToolStep], gates: [String: StepGate], contentShown: Int, reasoningShown: Int) -> [ToolStep] {
        steps.filter { step in
            guard let gate = gates[step.id] else { return true }
            return gate.isOpen(content: contentShown, reasoning: reasoningShown)
        }
    }

    // MARK: The opened work row

    /// One entry of the opened work row: a passage of thinking, or a step.
    struct TimelineItem: Equatable, Identifiable {
        enum Kind: Equatable {
            case thinking(String)
            case step(ToolStep)
        }

        let id: String
        let kind: Kind
    }

    /// The thinking cut where each step began (`Step.at`, a count of Unicode scalars, as Python
    /// counts), with the steps in between: one timeline in the order things happened. Passages
    /// that are only white space are left out.
    static func timeline(reasoning: String, steps: [ToolStep]) -> [TimelineItem] {
        let scalars = reasoning.unicodeScalars
        var items: [TimelineItem] = []
        var used: Set<String> = []
        var from = scalars.startIndex
        var passed = 0  // (the scalars before `from`)

        /// The thinking up to `end` (nil: all that is left). It walks on from where it stood, so a
        /// long reply's thinking is gone through once, not copied, at every letter that arrives.
        func think(upTo end: Int?) {
            var stop = scalars.endIndex
            if let end {
                guard end > passed else { return }
                stop = scalars.index(from, offsetBy: end - passed, limitedBy: scalars.endIndex) ?? scalars.endIndex
            }
            if stop > from {
                let text = String(scalars[from..<stop])
                if text.contains(where: { !$0.isWhitespace }) {
                    items.append(TimelineItem(id: "t\(passed)", kind: .thinking(text)))
                }
            }
            from = stop
            passed = max(passed, end ?? passed)
        }

        for (index, step) in steps.enumerated() {
            if let at = step.at { think(upTo: at) }
            // (the step's own id, not its place: what is open under it stays open when the list changes)
            let id = used.insert(step.id).inserted ? "s-\(step.id)" : "s\(index)-\(step.id)"
            items.append(TimelineItem(id: id, kind: .step(step)))
        }
        think(upTo: nil)
        return items
    }

    /// Some entries of the opened work row that follow each other, drawn together.
    struct TimelineGroup: Identifiable {
        let id: Int
        let items: ArraySlice<TimelineItem>
    }

    static let groupSize = 20

    /// The opened work row in groups of 20, each drawn when it comes into view. An entry never changes
    /// its group while a reply grows, so the text being read stays where it is.
    static func groups(_ items: [TimelineItem]) -> [TimelineGroup] {
        stride(from: 0, to: items.count, by: groupSize).map { start in
            TimelineGroup(id: start, items: items[start..<min(start + groupSize, items.count)])
        }
    }

    // MARK: Labels

    /// The line of a step while it runs: "Searching the web…", "Reading example.org…".
    static func activeLabel(_ step: ToolStep) -> String {
        if step.status == "waiting" {
            if step.asksOnStep { return folderWaiting }
            return step.kind == "screen" ? screenWaiting : "Waiting for your answer on the bar…"
        }
        let title = step.title.trimmingCharacters(in: .whitespacesAndNewlines)
        let text = title.isEmpty ? "Using a tool" : title
        return text.hasSuffix("…") || text.hasSuffix(".") ? text : text + "…"
    }

    /// The collapsed summary of a reply that has no `stepsSummary` from the PC (yet), worded as
    /// the PC words it: "Thought for 12 s · Searched the web · Read 2 pages".
    static func summaryText(steps: [ToolStep], thinkingMs: Int) -> String {
        var parts: [String] = []
        if thinkingMs > 0 {
            parts.append("Thought for \(max(1, Int((Double(thinkingMs) / 1000).rounded()))) s")
        }
        func finished(_ kind: String) -> Int {
            steps.filter { $0.kind == kind && $0.shownStatus == "done" }.count
        }
        let found = finished("search")
        if found > 0 {
            parts.append(found == 1 ? "Searched the web" : "Searched the web \(found) times")
        } else if steps.contains(where: { $0.kind == "search" && $0.shownStatus == "error" }) {
            parts.append(failedPhrase)
        }
        let pages = finished("page")
        if pages > 0 {
            parts.append(pages == 1 ? "Read a page" : "Read \(pages) pages")
        }
        if finished("files") > 0 {
            parts.append("Looked in the project files")
        }
        parts += folderPhrases(steps)
        let actions = steps.filter { $0.kind == "screen" && $0.acted }.count
        if actions > 0 {
            parts.append(actions == 1 ? "1 screen action" : "\(actions) screen actions")
        }
        let allowed = steps.filter(\.auto).count
        if allowed > 0 {
            parts.append(allowed == 1 ? "1 action without asking" : "\(allowed) actions without asking")
        }
        return parts.joined(separator: " · ")
    }

    /// What a reply did in the person's folders, worded as the PC words it (tools/prompt.py,
    /// folder_phrases): "Looked in your folders", "Changed 2 files", "Moved a file", "Deleted a file".
    static func folderPhrases(_ steps: [ToolStep]) -> [String] {
        let done = steps.filter { $0.kind == "folder" && $0.shownStatus == "done" }
        var out: [String] = []
        if done.contains(where: { ["list_folder", "find_in_folder", "open_file"].contains($0.tool) }) {
            out.append("Looked in your folders")
        }
        let counts: [([String], String, String)] = [
            (["write_file", "edit_file"], "Changed a file", "Changed %d files"),
            (["move_file"], "Moved a file", "Moved %d files"),
            (["delete_file"], "Deleted a file", "Deleted %d files"),
        ]
        for (tools, one, many) in counts {
            let n = done.filter { tools.contains($0.tool) && !$0.change.isEmpty }.count
            if n > 0 { out.append(n == 1 ? one : String(format: many, n)) }
        }
        return out
    }

    /// A change (a unified diff from the PC) as lines that know what they are: "add", "del",
    /// "hunk" (an "@@" line), "file" (the "---"/"+++" heads) or "" (unchanged).
    static func diffLines(_ diff: String) -> [(text: String, kind: String)] {
        var lines = diff.components(separatedBy: "\n")
        if lines.last == "" { lines.removeLast() }
        return lines.map { text in
            if text.hasPrefix("+++") || text.hasPrefix("---") { return (text, "file") }
            if text.hasPrefix("@@") { return (text, "hunk") }
            if text.hasPrefix("+") { return (text, "add") }
            if text.hasPrefix("-") { return (text, "del") }
            return (text, "")
        }
    }

    /// A summary cut into its phrases; one that says something did not work (the web search, a
    /// live lookup) is marked.
    static func summaryParts(_ summary: String) -> [(text: String, failed: Bool)] {
        summary.components(separatedBy: " · ")
            .filter { !$0.isEmpty }
            .map { (text: $0, failed: $0 == failedPhrase || liveFailedPhrases.contains($0)) }
    }

    /// What the work row says. A live label shimmers; a finished reply shows the PC's summary.
    struct WorkLabel: Equatable {
        let text: String
        let live: Bool
        /// The model thinks: the changing words of `ThinkingLine` take the place of `text`.
        var thinking = false
        /// Oracle waits for the person: no time is shown.
        var waiting = false
    }

    /// `live`: the reply is still being written (or written out). `steps`: the steps on screen.
    /// `writing`: answer text has come after the last of them.
    static func workLabel(stepsSummary: String, live: Bool, steps: [ToolStep], writing: Bool, thinkingMs: Int) -> WorkLabel {
        let last = steps.last
        if live, let last, last.isActive {
            return WorkLabel(text: activeLabel(last), live: true, waiting: last.status == "waiting")
        }
        if live && !writing {
            return WorkLabel(text: "Thinking…", live: true, thinking: true)
        }
        let own = live ? "" : stepsSummary.trimmingCharacters(in: .whitespacesAndNewlines)
        let summary = own.isEmpty ? summaryText(steps: steps, thinkingMs: thinkingMs) : own
        if !summary.isEmpty {
            return WorkLabel(text: summary, live: false)
        }
        let title = last?.title.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return WorkLabel(text: title.isEmpty ? "Used a tool" : title, live: false)
    }

    /// The SF Symbol of the work row: the step happening now, else the first one.
    static func rowSymbol(_ steps: [ToolStep]) -> String {
        (steps.first(where: { $0.isActive }) ?? steps.first)?.symbol ?? "wrench.and.screwdriver"
    }

    /// What VoiceOver says when a step starts or changes ("" for nothing).
    static func announcement(_ step: ToolStep) -> String {
        if step.status == "stopped" { return "" }
        let title = step.title.trimmingCharacters(in: .whitespacesAndNewlines)
        if step.failed {
            return [title, step.error.trimmingCharacters(in: .whitespacesAndNewlines)].filter { !$0.isEmpty }.joined(separator: ". ")
        }
        return title
    }

    // MARK: Sources

    /// Which chips the Sources row shows: the sources the model read or the answer cites, else
    /// the first three. The rest are behind "+n results".
    static func chipPlan(_ sources: [Source]) -> (chips: [Source], more: Int) {
        let all = ordered(sources)
        var chips = all.filter { $0.read || $0.cited }
        if chips.isEmpty {
            chips = Array(all.prefix(3))
        }
        return (chips, all.count - chips.count)
    }

    static func moreLabel(_ count: Int) -> String {
        count == 1 ? "+1 result" : "+\(count) results"
    }

    /// What a chip says after its number: the site, or the file name and the place in it.
    static func sourceName(_ source: Source) -> String {
        if source.kind == "file" {
            let title = source.title.trimmingCharacters(in: .whitespacesAndNewlines)
            let name = title.isEmpty ? "File" : title
            let place = source.place.trimmingCharacters(in: .whitespacesAndNewlines)
            return place.isEmpty ? name : "\(name), \(place)"
        }
        let site = source.site.trimmingCharacters(in: .whitespacesAndNewlines)
        if !site.isEmpty { return site }
        let host = hostOf(source.url)
        if !host.isEmpty { return host }
        let title = source.title.trimmingCharacters(in: .whitespacesAndNewlines)
        return title.isEmpty ? "Web page" : title
    }

    /// The address a web source opens, or nil: only http and https are ever opened.
    static func webURL(_ source: Source) -> URL? {
        guard source.kind == "web" else { return nil }
        return SafeLink.web(source.url)
    }

    /// The host of an address without "www.", or "".
    static func hostOf(_ raw: String) -> String {
        guard let host = URL(string: raw.trimmingCharacters(in: .whitespacesAndNewlines))?.host, !host.isEmpty else { return "" }
        let lower = host.lowercased()
        return lower.hasPrefix("www.") ? String(lower.dropFirst(4)) : lower
    }
}

/// The only addresses the app ever opens from text it was sent.
enum SafeLink {
    /// An http or https address with a host, or nil.
    static func web(_ raw: String) -> URL? {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: text), let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https", let host = url.host, !host.isEmpty else { return nil }
        return url
    }

    /// May this address be opened from a reply? http and https; mailto opens the Mail app.
    static func mayOpen(_ url: URL) -> Bool {
        let scheme = url.scheme?.lowercased() ?? ""
        if scheme == "mailto" { return true }
        return web(url.absoluteString) != nil
    }
}

/// A program cut into pieces of a few screens each, to be drawn one under the other (Oracle 3.11.1).
/// Nothing is left out: only the line break between two pieces goes, because each starts a new line.
enum CodePieces {
    static let maxLines = 80
    static let maxCharacters = 4_000
    /// Up to here every piece is laid out at once. A lazy stack guesses its height, and a jump to the end
    /// then shows an empty box; so of an enormous text the last pieces are always laid out.
    static let maxAtOnce = 100
    static let lastAtOnce = 10

    static func of(_ text: String) -> [String] {
        var pieces: [String] = []
        var lines: [Substring] = []
        var size = 0
        func close() {
            // (an empty text has no height: a blank line on its own keeps its place as a space)
            if !lines.isEmpty { pieces.append(lines.count == 1 && lines[0].isEmpty ? " " : lines.joined(separator: "\n")) }
            lines = []
            size = 0
        }
        for line in text.split(omittingEmptySubsequences: false, whereSeparator: { $0 == "\n" || $0 == "\r\n" }) {
            var rest = line
            while let end = rest.index(rest.startIndex, offsetBy: maxCharacters, limitedBy: rest.endIndex), end < rest.endIndex {
                close()  // (one endless line)
                pieces.append(String(rest[..<end]))
                rest = rest[end...]
            }
            if lines.count >= maxLines || size + rest.count > maxCharacters { close() }
            lines.append(rest)
            size += rest.count + 1
        }
        close()
        return pieces
    }
}
