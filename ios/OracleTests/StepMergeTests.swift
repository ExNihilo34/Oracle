import XCTest
@testable import Oracle

/// The pure functions behind the work row and the Sources row (App/StepMerge.swift). The web app
/// has the same rules in oracle/web/assets/ui/steps.js (tests/web/steps.test.mjs).
final class StepMergeTests: XCTestCase {
    private func step(_ id: String, kind: String = "search", status: String = "done", title: String = "",
                      at: Int? = nil) -> ToolStep {
        ToolStep(id: id, kind: kind, status: status, title: title, at: at)
    }

    private func source(_ n: Int, kind: String = "web", site: String = "", url: String = "", title: String = "",
                        read: Bool = false, cited: Bool = false) -> Source {
        Source(n: n, kind: kind, title: title, url: url, site: site, read: read, cited: cited)
    }

    // MARK: Merging stream events

    func testMergeAddsANewStepAtTheEnd() {
        let merged = StepMerge.merge(step("b"), into: [step("a")])
        XCTAssertEqual(merged.map(\.id), ["a", "b"])
    }

    func testMergeReplacesAStepInPlaceAndKeepsItsPlaceInTheThinking() {
        let running = step("a", status: "running", title: "Searching the web", at: 12)
        let done = step("a", status: "done", title: "Searched the web")
        let merged = StepMerge.merge(done, into: [running, step("b")])
        XCTAssertEqual(merged.map(\.id), ["a", "b"])
        XCTAssertEqual(merged[0].status, "done")
        XCTAssertEqual(merged[0].title, "Searched the web")
        XCTAssertEqual(merged[0].at, 12)

        let moved = StepMerge.merge(step("a", at: 20), into: [running])
        XCTAssertEqual(moved[0].at, 20)
    }

    func testMergeIgnoresAStepWithoutId() {
        XCTAssertEqual(StepMerge.merge(step(""), into: [step("a")]).map(\.id), ["a"])
    }

    func testMergeSourcesReplacesByNumberAndAddsTheRest() {
        let have = [source(1, site: "one.example"), source(2, site: "two.example")]
        let incoming = [source(2, site: "two-again.example", read: true), source(3, site: "three.example"), source(0, site: "zero")]
        let merged = StepMerge.merge(sources: incoming, into: have)
        XCTAssertEqual(merged.map(\.n), [1, 2, 3])
        XCTAssertEqual(merged[1].site, "two-again.example")
        XCTAssertTrue(merged[1].read)
    }

    func testOrderedKeepsOnePerNumber() {
        let list = [source(3), source(1, site: "first"), source(2), source(1, site: "last")]
        let ordered = StepMerge.ordered(list)
        XCTAssertEqual(ordered.map(\.n), [1, 2, 3])
        XCTAssertEqual(ordered[0].site, "last")
    }

    // MARK: The typewriter

    func testAStepWaitsForTheTextBeforeIt() {
        let steps = [step("a"), step("b")]
        let gates = ["b": StepGate(content: 10, reasoning: 4)]
        XCTAssertEqual(StepMerge.visibleSteps(steps, gates: gates, contentShown: 9, reasoningShown: 4).map(\.id), ["a"])
        XCTAssertEqual(StepMerge.visibleSteps(steps, gates: gates, contentShown: 10, reasoningShown: 3).map(\.id), ["a"])
        XCTAssertEqual(StepMerge.visibleSteps(steps, gates: gates, contentShown: 10, reasoningShown: 4).map(\.id), ["a", "b"])
        XCTAssertEqual(StepMerge.visibleSteps(steps, gates: [:], contentShown: 0, reasoningShown: 0).map(\.id), ["a", "b"])
        XCTAssertTrue(StepGate(content: 0, reasoning: 0).isOpen(content: 0, reasoning: 0))
    }

    // MARK: The timeline

    private func describe(_ items: [StepMerge.TimelineItem]) -> [String] {
        items.map { item in
            switch item.kind {
            case .thinking(let text):
                return "t:" + text
            case .step(let step):
                return "s:" + step.id
            }
        }
    }

    func testTimelineCutsTheThinkingWhereEachStepBegan() {
        let items = StepMerge.timeline(reasoning: "abc def", steps: [step("s1", at: 3), step("s2", at: 3), step("s3")])
        XCTAssertEqual(describe(items), ["t:abc", "s:s1", "s:s2", "s:s3", "t: def"])
        XCTAssertEqual(items.map(\.id), ["t0", "s-s1", "s-s2", "s-s3", "t3"])
        // Two steps with one id (never from the PC) are still two rows.
        XCTAssertEqual(StepMerge.timeline(reasoning: "", steps: [step("a"), step("a")]).map(\.id), ["s-a", "s1-a"])
        // A step that says an earlier place than the one before it changes nothing.
        let back = StepMerge.timeline(reasoning: "abc def", steps: [step("s1", at: 5), step("s2", at: 2), step("s3", at: 6)])
        XCTAssertEqual(describe(back), ["t:abc d", "s:s1", "s:s2", "t:e", "s:s3", "t:f"])
        XCTAssertEqual(back.map(\.id), ["t0", "s-s1", "s-s2", "t5", "s-s3", "t6"])
    }

    /// The opened work row is drawn in groups; an entry stays in its group while the reply grows.
    func testTheWorkRowIsDrawnInGroupsThatDoNotShift() {
        func groups(_ count: Int) -> [[String]] {
            let steps = (0..<count).map { (n: Int) in step("s\(n)") }
            return StepMerge.groups(StepMerge.timeline(reasoning: "", steps: steps)).map { $0.items.map(\.id) }
        }
        XCTAssertEqual(groups(0), [])
        XCTAssertEqual(groups(1), [["s-s0"]])
        XCTAssertEqual(groups(20).map(\.count), [20])
        XCTAssertEqual(groups(45).map(\.count), [20, 20, 5])
        XCTAssertEqual(groups(45).flatMap { $0 }, (0..<45).map { "s-s\($0)" })
        XCTAssertEqual(Array(groups(300).prefix(2)), Array(groups(45).prefix(2)))
    }

    /// The PC keeps the newest 300 steps of a reply; the phone keeps those it has shown (Oracle 3.12).
    func testAFinishedLongReplyKeepsTheStepsOnScreen() {
        let have = (1...1_000).map { (n: Int) in step("s\(n)", status: n == 1_000 ? "running" : "done", at: n) }
        let fresh = (702...1_001).map { (n: Int) in step("s\(n)", at: n) }
        let kept = StepMerge.keepingEarlier(have, with: fresh)
        XCTAssertEqual(kept.map(\.id), (1...1_001).map { "s\($0)" })
        XCTAssertEqual(kept[999].status, "done")
        // A step the PC kept although it is old (the time asked for) stays in its place, once.
        let clock = [step("w0")] + (1...400).map { step("s\($0)") }
        let newest = [step("w0")] + (102...400).map { step("s\($0)") }
        XCTAssertEqual(StepMerge.keepingEarlier(clock, with: newest).map(\.id), clock.map(\.id))
        // A short list is all there is: the PC's copy counts.
        XCTAssertEqual(StepMerge.keepingEarlier([step("a"), step("b")], with: [step("b")]).map(\.id), ["b"])
        XCTAssertEqual(StepMerge.keepingEarlier([], with: fresh).count, 300)

        var shown = ChatMessage()
        shown.id = "m1"
        shown.steps = have
        var saved = ChatMessage()
        saved.id = "m1"
        saved.content = "Done."
        saved.steps = fresh
        XCTAssertEqual(StepMerge.keepingEarlier(shown, with: saved).steps.count, 1_001)
        XCTAssertEqual(StepMerge.keepingEarlier(shown, with: saved).content, "Done.")
        saved.id = "m2"
        XCTAssertEqual(StepMerge.keepingEarlier(shown, with: saved).steps.count, 300)
        XCTAssertEqual(StepMerge.keepingEarlier(nil, with: saved).steps.count, 300)
    }

    func testTimelineLeavesOutWhiteSpaceAndClampsPositions() {
        XCTAssertEqual(describe(StepMerge.timeline(reasoning: "abc   ", steps: [step("s1", at: 3)])), ["t:abc", "s:s1"])
        XCTAssertEqual(describe(StepMerge.timeline(reasoning: "ab", steps: [step("s1", at: 99)])), ["t:ab", "s:s1"])
        XCTAssertEqual(describe(StepMerge.timeline(reasoning: "ab", steps: [step("s1", at: -5)])), ["s:s1", "t:ab"])
        XCTAssertEqual(describe(StepMerge.timeline(reasoning: "", steps: [step("s1", at: 4)])), ["s:s1"])
        XCTAssertEqual(describe(StepMerge.timeline(reasoning: "only thinking", steps: [])), ["t:only thinking"])
    }

    func testTimelineCountsCharactersAsThePCDoes() {
        // Step.at counts Unicode scalars (Python's len): "café" is 4, a thumbs-up with a skin tone is 2.
        let accented = StepMerge.timeline(reasoning: "caf\u{00E9} ok", steps: [step("s1", at: 4)])
        XCTAssertEqual(describe(accented), ["t:caf\u{00E9}", "s:s1", "t: ok"])
        let emoji = StepMerge.timeline(reasoning: "a\u{1F44D}\u{1F3FD}b", steps: [step("s1", at: 3)])
        XCTAssertEqual(describe(emoji), ["t:a\u{1F44D}\u{1F3FD}", "s:s1", "t:b"])
    }

    func testTimelineOfTheSearchReply() throws {
        let chat = try Fixture.decode(Chat.self, "search_chat")
        let reply = chat.messages[1]
        let items = StepMerge.timeline(reasoning: reply.reasoning, steps: reply.steps)
        let kinds = describe(items).map { $0.hasPrefix("t:") ? "t" : String($0.dropFirst(2)) }
        XCTAssertEqual(kinds, ["t", "s1", "t", "s2", "t"])
        let thinking = items.compactMap { item -> String? in
            if case .thinking(let text) = item.kind { return text }
            return nil
        }
        XCTAssertEqual(thinking.joined(), reply.reasoning)
        XCTAssertTrue(thinking[0].hasSuffix("instead of guessing."))
        XCTAssertTrue(thinking[1].hasPrefix("\n\nThe first result"))
    }

    // MARK: Labels

    func testActiveLabel() {
        XCTAssertEqual(StepMerge.activeLabel(step("a", status: "running", title: "Searching the web")), "Searching the web…")
        XCTAssertEqual(StepMerge.activeLabel(step("a", status: "running", title: "Reading example.org…")), "Reading example.org…")
        XCTAssertEqual(StepMerge.activeLabel(step("a", status: "running")), "Using a tool…")
        XCTAssertEqual(StepMerge.activeLabel(step("a", kind: "screen", status: "waiting", title: "Click")), StepMerge.screenWaiting)
        XCTAssertEqual(StepMerge.activeLabel(step("a", kind: "files", status: "waiting")), "Waiting for your answer on the bar…")
    }

    func testSummaryText() {
        XCTAssertEqual(StepMerge.summaryText(steps: [], thinkingMs: 0), "")
        XCTAssertEqual(StepMerge.summaryText(steps: [], thinkingMs: 400), "Thought for 1 s")
        XCTAssertEqual(StepMerge.summaryText(steps: [], thinkingMs: 12_400), "Thought for 12 s")
        XCTAssertEqual(StepMerge.summaryText(steps: [step("a")], thinkingMs: 0), "Searched the web")
        XCTAssertEqual(StepMerge.summaryText(steps: [step("a"), step("b")], thinkingMs: 0), "Searched the web 2 times")
        XCTAssertEqual(StepMerge.summaryText(steps: [step("a", status: "error")], thinkingMs: 0), StepMerge.failedPhrase)
        XCTAssertEqual(StepMerge.summaryText(steps: [step("a", status: "error"), step("b")], thinkingMs: 0), "Searched the web")
        XCTAssertEqual(
            StepMerge.summaryText(steps: [step("a", kind: "page"), step("b", kind: "page"), step("c", kind: "files")], thinkingMs: 0),
            "Read 2 pages · Looked in the project files"
        )
        var click = step("c", kind: "screen")
        click.acted = true
        XCTAssertEqual(StepMerge.summaryText(steps: [click], thinkingMs: 0), "1 screen action")
        XCTAssertEqual(StepMerge.summaryText(steps: [click, click], thinkingMs: 0), "2 screen actions")
    }

    func testSummaryPartsMarkTheFailedSearch() {
        let parts = StepMerge.summaryParts("Thought for 7 s · Web search didn't work · Read a page")
        XCTAssertEqual(parts.map { $0.text }, ["Thought for 7 s", "Web search didn't work", "Read a page"])
        XCTAssertEqual(parts.map { $0.failed }, [false, true, false])
        XCTAssertTrue(StepMerge.summaryParts("").isEmpty)
    }

    func testWorkLabel() {
        let running = [step("a", status: "running", title: "Searching the web")]
        XCTAssertEqual(StepMerge.workLabel(stepsSummary: "", live: true, steps: running, writing: false, thinkingMs: 0),
                       StepMerge.WorkLabel(text: "Searching the web…", live: true))
        let done = [step("a", title: "Searched the web")]
        XCTAssertEqual(StepMerge.workLabel(stepsSummary: "", live: true, steps: done, writing: false, thinkingMs: 0),
                       StepMerge.WorkLabel(text: "Thinking…", live: true, thinking: true))
        let asking = [step("a", kind: "folder", status: "waiting")]
        XCTAssertTrue(StepMerge.workLabel(stepsSummary: "", live: true, steps: asking, writing: false, thinkingMs: 0).waiting)
        // While the answer is written after the steps, the row says what was done.
        XCTAssertEqual(StepMerge.workLabel(stepsSummary: "", live: true, steps: done, writing: true, thinkingMs: 0),
                       StepMerge.WorkLabel(text: "Searched the web", live: false))
        // A finished reply shows the PC's words.
        XCTAssertEqual(StepMerge.workLabel(stepsSummary: "Thought for 3 s · Searched the web", live: false, steps: done,
                                           writing: true, thinkingMs: 0),
                       StepMerge.WorkLabel(text: "Thought for 3 s · Searched the web", live: false))
        // Nothing to summarize: the last step's title, else a plain fallback.
        XCTAssertEqual(StepMerge.workLabel(stepsSummary: "", live: false, steps: [step("x", kind: "teleport", title: "Beamed")],
                                           writing: true, thinkingMs: 0).text, "Beamed")
        XCTAssertEqual(StepMerge.workLabel(stepsSummary: "", live: false, steps: [step("x", kind: "teleport")],
                                           writing: true, thinkingMs: 0).text, "Used a tool")
    }

    func testRowSymbolAndStatus() {
        XCTAssertEqual(StepMerge.rowSymbol([step("a"), step("b", kind: "page", status: "running")]), "doc.text")
        XCTAssertEqual(StepMerge.rowSymbol([step("a", kind: "files")]), "folder")
        XCTAssertEqual(StepMerge.rowSymbol([]), "wrench.and.screwdriver")
        XCTAssertEqual(step("a", kind: "teleport").symbol, "wrench.and.screwdriver")
        XCTAssertEqual(step("a", status: "exploded").shownStatus, "done")
        XCTAssertTrue(step("a", status: "waiting").isActive)
        XCTAssertTrue(step("a", status: "refused").failed)
        XCTAssertFalse(step("a", status: "stopped").failed)
    }

    func testAnnouncement() {
        XCTAssertEqual(StepMerge.announcement(step("a", status: "running", title: "Searching the web")), "Searching the web")
        XCTAssertEqual(StepMerge.announcement(step("a", status: "stopped", title: "Searching the web")), "")
        let failed = ToolStep(id: "b", kind: "page", status: "error", title: "Read a page", error: "That site isn't answering.")
        XCTAssertEqual(StepMerge.announcement(failed), "Read a page. That site isn't answering.")
    }

    // MARK: Sources

    func testChipPlanShowsReadOrCitedSources() throws {
        let reply = try Fixture.decode(Chat.self, "search_chat").messages[1]
        let plan = StepMerge.chipPlan(reply.sources)
        XCTAssertEqual(plan.chips.map(\.n), [1, 2])
        XCTAssertEqual(plan.more, 3)
        XCTAssertEqual(StepMerge.moreLabel(plan.more), "+3 results")
        XCTAssertEqual(StepMerge.moreLabel(1), "+1 result")
    }

    func testChipPlanFallsBackToTheFirstThree() {
        let plan = StepMerge.chipPlan((1...5).map { source($0) })
        XCTAssertEqual(plan.chips.map(\.n), [1, 2, 3])
        XCTAssertEqual(plan.more, 2)
        let none = StepMerge.chipPlan([])
        XCTAssertTrue(none.chips.isEmpty)
        XCTAssertEqual(none.more, 0)
    }

    func testSourceName() {
        XCTAssertEqual(StepMerge.sourceName(source(1, site: "example.org", url: "https://other.example")), "example.org")
        XCTAssertEqual(StepMerge.sourceName(source(1, url: "https://www.Example.com/page")), "example.com")
        XCTAssertEqual(StepMerge.sourceName(source(1, title: "A title")), "A title")
        XCTAssertEqual(StepMerge.sourceName(source(1)), "Web page")
        XCTAssertEqual(StepMerge.sourceName(Source(n: 2, kind: "file", title: "Offer roof.pdf", place: "page 3")), "Offer roof.pdf, page 3")
        XCTAssertEqual(StepMerge.sourceName(Source(n: 2, kind: "file")), "File")
    }

    func testOnlyHttpAndHttpsAreOpened() {
        XCTAssertEqual(StepMerge.webURL(source(1, url: "https://example.org/a?b=1"))?.absoluteString, "https://example.org/a?b=1")
        XCTAssertNotNil(StepMerge.webURL(source(1, url: " http://example.org ")))
        XCTAssertNil(StepMerge.webURL(source(1, url: "javascript:alert(1)")))
        XCTAssertNil(StepMerge.webURL(source(1, url: "file:///etc/hosts")))
        XCTAssertNil(StepMerge.webURL(source(1, url: "https://")))
        XCTAssertNil(StepMerge.webURL(source(1, url: "")))
        XCTAssertNil(StepMerge.webURL(Source(n: 1, kind: "file", url: "https://example.org")))

        XCTAssertTrue(SafeLink.mayOpen(URL(string: "https://example.org")!))
        XCTAssertTrue(SafeLink.mayOpen(URL(string: "mailto:alex@example.com")!))
        XCTAssertFalse(SafeLink.mayOpen(URL(string: "tel:123")!))
        XCTAssertFalse(SafeLink.mayOpen(URL(string: "file:///etc/hosts")!))
        XCTAssertFalse(SafeLink.mayOpen(URL(string: "javascript:alert(1)")!))
    }

    // MARK: Folder steps (Oracle 2.4)

    private func folderStep(_ id: String, tool: String, status: String = "done", change: String = "") -> ToolStep {
        var s = ToolStep(id: id, kind: "folder", status: status)
        s.tool = tool
        s.change = change
        return s
    }

    func testFolderStepsAreSummedUpAsThePCDoes() {
        let steps = [
            folderStep("s1", tool: "open_file"),
            folderStep("s2", tool: "edit_file", change: "a1b2c3d4e5f6"),
            folderStep("s3", tool: "write_file", change: "b1b2c3d4e5f6"),
            folderStep("s4", tool: "write_file", status: "refused"),
            folderStep("s5", tool: "edit_file"),
            folderStep("s6", tool: "delete_file", change: "c1b2c3d4e5f6"),
        ]
        XCTAssertEqual(StepMerge.folderPhrases(steps), ["Looked in your folders", "Changed 2 files", "Deleted a file"])
        XCTAssertEqual(StepMerge.summaryText(steps: steps, thinkingMs: 0), "Looked in your folders · Changed 2 files · Deleted a file")
        XCTAssertEqual(StepMerge.folderPhrases([folderStep("s1", tool: "move_file", change: "d1b2c3d4e5f6")]), ["Moved a file"])
    }

    func testAWaitingFolderStepWaitsForAnOK() {
        XCTAssertEqual(StepMerge.activeLabel(folderStep("s1", tool: "edit_file", status: "waiting")), StepMerge.folderWaiting)
        XCTAssertEqual(StepMerge.folderAnswers.map(\.answer), ["allow", "allow-all", "deny"])
        XCTAssertEqual(folderStep("s1", tool: "edit_file").symbol, "folder")
    }

    // MARK: Oracle's own tools (Oracle 2.6)

    func testACommandNamesItsComputerAndFolderAndIsCalledACommand() throws {
        let json = #"""
        {"id": "s1", "kind": "code", "tool": "run_command", "status": "waiting", "title": "Running a command",
         "ask": "Run this command on Mac mini, in /Users/alex/Notes?", "askOnce": true, "askId": "0123456789abcdef", "code": "ls"}
        """#
        let step = try JSONDecoder().decode(ToolStep.self, from: Data(json.utf8))
        XCTAssertEqual(step.codeName, "The command")
        XCTAssertEqual(step.ask, "Run this command on Mac mini, in /Users/alex/Notes?")
        XCTAssertEqual(StepMerge.answers(for: step).map(\.answer), ["allow", "deny"])
    }

    func testACodeStepAsksWithTwoButtonsAndKeepsItsProgram() throws {
        let json = #"""
        {"id": "s1", "kind": "code", "tool": "run_python", "status": "waiting", "title": "Running a program",
         "ask": "Run this program on the PC?", "askOnce": true, "askId": "0123456789abcdef", "code": "print(17 * 23)"}
        """#
        let waiting = try JSONDecoder().decode(ToolStep.self, from: Data(json.utf8))
        XCTAssertTrue(waiting.asksOnStep)
        XCTAssertTrue(waiting.askOnce)
        // The question's own name goes back with the answer, so a late tap can't answer a later question.
        XCTAssertEqual(waiting.askId, "0123456789abcdef")
        let sent = try JSONSerialization.jsonObject(with: JSONEncoder().encode(StepAnswer(answer: "allow", askId: waiting.askId))) as? [String: String]
        XCTAssertEqual(sent, ["answer": "allow", "askId": "0123456789abcdef"])
        let plain = try JSONSerialization.jsonObject(with: JSONEncoder().encode(StepAnswer(answer: "deny", askId: nil))) as? [String: String]
        XCTAssertEqual(plain, ["answer": "deny"])
        XCTAssertEqual(waiting.code, "print(17 * 23)")
        XCTAssertEqual(waiting.symbol, "terminal")
        XCTAssertEqual(StepMerge.activeLabel(waiting), StepMerge.folderWaiting)
        XCTAssertEqual(StepMerge.answers(for: waiting).map(\.answer), ["allow", "deny"])
        XCTAssertEqual(StepMerge.answers(for: folderStep("s2", tool: "edit_file", status: "waiting")).map(\.answer),
                       ["allow", "allow-all", "deny"])
        // An email (Oracle 3.6) waits as a folder step that asks every time: no "all", and no word of a program.
        let mail = try JSONDecoder().decode(ToolStep.self, from: Data(#"""
        {"id": "s3", "kind": "folder", "tool": "write_email", "status": "waiting", "askOnce": true, "ask": "Send this email?",
         "askId": "0123456789abcdef", "diff": " To: ann@example.org\n \n Hi Ann"}
        """#.utf8))
        XCTAssertEqual(StepMerge.answers(for: mail).map(\.label), ["Allow", "Don’t allow"])
        // A computer's screen (Oracle 3.12): buttons only when the step names its question.
        let click = try JSONDecoder().decode(ToolStep.self, from: Data(#"""
        {"id": "s4", "kind": "screen", "status": "waiting", "ask": "Let Oracle use Notepad in this chat?",
         "askId": "0123456789abcdef", "askKind": "screen"}
        """#.utf8))
        XCTAssertTrue(click.asksOnStep)
        XCTAssertEqual(StepMerge.activeLabel(click), StepMerge.folderWaiting)
        XCTAssertEqual(StepMerge.answers(for: click).map(\.label), ["Allow", "Skip"])
        var pause = click
        pause.askKind = "pause"
        XCTAssertEqual(StepMerge.answers(for: pause).map(\.label), ["Continue", "Stop"])
        pause.askId = ""
        XCTAssertFalse(pause.asksOnStep)
        XCTAssertEqual(StepMerge.askText(mail.diff), "To: ann@example.org\n\nHi Ann")

        let done = try JSONDecoder().decode(ToolStep.self, from: Data(#"""
        {"id": "s1", "kind": "code", "status": "done", "code": "print(17 * 23)", "output": "391", "problem": ""}
        """#.utf8))
        XCTAssertEqual(done.output, "391")
        XCTAssertEqual(done.problem, "")
        XCTAssertFalse(done.askOnce)
        XCTAssertEqual(done.askId, "")
        // A step from before 2.6 has none of these.
        let old = try JSONDecoder().decode(ToolStep.self, from: Data(#"{"id": "s9", "kind": "search"}"#.utf8))
        XCTAssertEqual(old.code, "")
        XCTAssertFalse(old.asksOnStep)
    }

    func testTheNewKindsOfStepHaveTheirOwnSymbols() {
        XCTAssertEqual(ToolStep(id: "s1", kind: "chats").symbol, "bubble.left.and.bubble.right")
        XCTAssertEqual(ToolStep(id: "s2", kind: "memory").symbol, "bookmark")
        XCTAssertEqual(ToolStep(id: "s3", kind: "reminder").symbol, "clock")
        XCTAssertEqual(ToolStep(id: "s4", kind: "something new").symbol, "wrench.and.screwdriver")
    }

    func testTheLiveLookupsHaveTheirOwnSymbols() {
        let symbols = [
            "weather": "cloud.sun", "places": "mappin.and.ellipse", "route": "arrow.triangle.turn.up.right.diamond",
            "clock": "clock", "money": "banknote", "scores": "trophy", "news": "newspaper",
        ]
        for (kind, symbol) in symbols {
            XCTAssertEqual(ToolStep(id: "s1", kind: kind).symbol, symbol, kind)
        }
    }

    func testALookupThatNeverWorkedIsMarkedLikeAFailedSearch() {
        let parts = StepMerge.summaryParts("Thought for 2 s · Couldn't check the weather · Read the news")
        XCTAssertEqual(parts.map { $0.text }, ["Thought for 2 s", "Couldn't check the weather", "Read the news"])
        XCTAssertEqual(parts.map { $0.failed }, [false, true, false])
        XCTAssertEqual(StepMerge.liveFailedPhrases.count, 8)
        for phrase in StepMerge.liveFailedPhrases {
            XCTAssertEqual(StepMerge.summaryParts(phrase).map { $0.failed }, [true], phrase)
        }
        XCTAssertEqual(StepMerge.summaryParts("Checked the weather").map { $0.failed }, [false])
    }

    func testADiffIsCutIntoLinesThatKnowWhatTheyAre() {
        let lines = StepMerge.diffLines("--- Notes/a.txt\n+++ Notes/a.txt\n@@ -1,2 +1,2 @@\n same\n-old\n+new\n")
        XCTAssertEqual(lines.map(\.kind), ["file", "file", "hunk", "", "del", "add"])
        XCTAssertEqual(lines.last?.text, "+new")
        XCTAssertTrue(StepMerge.diffLines("").isEmpty)
    }

    /// A long program is drawn in pieces, and every line of it is in one of them (Oracle 3.11.1).
    func testALongProgramIsShownWhole() {
        let long = (1...1_000).map { "print(\($0))" }.joined(separator: "\n")
        let pieces = CodePieces.of(long)
        XCTAssertGreaterThan(pieces.count, 5)
        XCTAssertEqual(pieces.joined(separator: "\n"), long)
        XCTAssertTrue(pieces.allSatisfy { $0.count <= CodePieces.maxCharacters })
        XCTAssertEqual(CodePieces.of("a\n\nb"), ["a\n\nb"])
        let endless = String(repeating: "x", count: 9_000)
        XCTAssertEqual(CodePieces.of(endless).joined(), endless)
        XCTAssertEqual(CodePieces.of(String(repeating: "x", count: 4_000)).count, 1)
        XCTAssertEqual(CodePieces.of("a\r\nb"), ["a\nb"])
    }
}
