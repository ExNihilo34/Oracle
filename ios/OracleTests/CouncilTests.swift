import XCTest
@testable import Oracle

/// The Council (Oracle 2.3) on the phone: decoding what the PC sends (a chat with a Triumvirate
/// reply and a Magi reply, the stream of the Magi reply, both exported from the PC side), the
/// words and rules of Council.swift, and damaged records. The web app has the same rules in
/// oracle/web/assets/ui/council.js (tests/web/council.test.mjs): expected strings here are the
/// web's, so the two stay in step.
final class CouncilTests: XCTestCase {
    private func chat() throws -> Chat {
        try Fixture.decode(Chat.self, "council_chat")
    }

    private func triReply() throws -> ChatMessage {
        try XCTUnwrap(chat().messages.first(where: { $0.id == "m1a1b2c3d4e5" }))
    }

    private func magiReply() throws -> ChatMessage {
        try XCTUnwrap(chat().messages.first(where: { $0.id == "m3a1b2c3d4e5" }))
    }

    // MARK: Decoding

    func testCouncilChatDecodes() throws {
        let chat = try chat()
        XCTAssertEqual(chat.id, "c0c11c1a2b3c4d5e")
        XCTAssertEqual(chat.council, "magi")
        XCTAssertEqual(chat.messages.map(\.id), ["m0u1a2b3c4d5", "m1a1b2c3d4e5", "m1u1a2b3c4d5", "m3a1b2c3d4e5"])
        XCTAssertNil(chat.messages[0].council, "a message of the person never has a council")
        XCTAssertNil(chat.messages[2].council)
    }

    func testTriumvirateReplyDecodes() throws {
        let reply = try triReply()
        let record = try XCTUnwrap(reply.council)
        XCTAssertEqual(record.style, "triumvirate")
        XCTAssertEqual(record.phase, "done")
        XCTAssertEqual(record.seats.map(\.n), [1, 2, 3])
        XCTAssertEqual(record.seats.map(\.name), ["Builder", "Reviewer", "Optimizer"])
        XCTAssertEqual(record.seats.map(\.role), ["builder", "reviewer", "optimizer"])
        XCTAssertEqual(record.seats.map(\.seatId), ["tri-builder", "tri-reviewer", "tri-optimizer"])
        XCTAssertEqual(record.seats[0].modelId, "gemma-4-12b-it-Q4_K_M")
        XCTAssertEqual(record.seats[0].modelText, "Gemma 4 12B")
        XCTAssertEqual(record.seats[0].problem, "")
        XCTAssertFalse(record.seats[0].standIn)
        XCTAssertEqual(record.chair.displayName, "Gemma 4 12B")
        XCTAssertEqual(record.final?.displayName, "Gemma 4 12B")
        XCTAssertEqual(record.ms, 6741)
        XCTAssertEqual(record.sameModel, ["Builder", "Reviewer", "Optimizer"])
        XCTAssertNil(record.magi)

        XCTAssertEqual(record.turns.map(\.id), ["c1", "c2", "c3", "c4", "c5", "c6", "c7"])
        XCTAssertEqual(record.turns.map(\.kind), ["contract", "build", "review", "fix", "spot-check", "optimize", "delta-review"])
        XCTAssertEqual(record.turns.map(\.seat), [2, 1, 2, 1, 2, 3, 2])
        XCTAssertTrue(record.turns.allSatisfy { $0.status == "done" && !$0.text.isEmpty })
        XCTAssertEqual(record.turns[0].tokens, 99)
        XCTAssertEqual(record.turns[0].ms, 891)
        XCTAssertTrue(record.turns[0].text.hasPrefix("GOAL: "))
        // A review's verdict is its count of findings.
        XCTAssertEqual(record.turns[2].verdict, ReviewVerdict(blockers: 0, majors: 1, minors: 1))
        XCTAssertEqual(record.turns[4].verdict, ReviewVerdict())
        XCTAssertNil(record.turns[0].verdict)

        let tri = try XCTUnwrap(record.tri)
        XCTAssertEqual(tri.tier, 1)
        XCTAssertEqual(tri.fixRounds, 1)
        XCTAssertEqual(tri.deltaRounds, 1)
        XCTAssertTrue(tri.optimized)
        XCTAssertFalse(tri.setAside)
        XCTAssertTrue(tri.open.isEmpty)
        XCTAssertEqual(tri.questions, ["About how many photos (or gigabytes) are there?"])
        XCTAssertEqual(tri.state, "done")

        // Its steps carry the kind of work and the seat; the summary step has no seat.
        XCTAssertEqual(reply.steps.map(\.id), ["c1", "c2", "c3", "c4", "c5", "c6", "c7", "summary1"])
        XCTAssertTrue(reply.steps.allSatisfy { $0.kind == "council" })
        XCTAssertEqual(reply.steps.map(\.stage), ["contract", "build", "review", "fix", "spot-check", "optimize", "delta-review", "summary"])
        XCTAssertEqual(reply.steps.map(\.seat), [2, 1, 2, 1, 2, 3, 2, nil])
        XCTAssertEqual(reply.steps[0].title, "Reviewer wrote the contract")
        XCTAssertEqual(reply.stepsSummary, "Triumvirate: approved after 1 fix round, optimized")
        XCTAssertFalse(reply.content.isEmpty)
    }

    func testMagiReplyDecodes() throws {
        let reply = try magiReply()
        let record = try XCTUnwrap(reply.council)
        XCTAssertEqual(record.style, "magi")
        XCTAssertEqual(record.seats.map(\.name), ["Melchior", "Balthasar", "Casper"])
        XCTAssertEqual(record.seats.map(\.role), ["scientist", "protector", "intuitive"])
        XCTAssertEqual(record.seats.map(\.roleLabel), ["Scientist", "Protector", "Intuitive"])
        XCTAssertEqual(record.turns.map(\.kind), ["proposal", "vote", "vote", "vote", "amend", "vote", "vote", "vote"])
        XCTAssertEqual(record.turns.map(\.round), [1, 1, 1, 1, 2, 2, 2, 2])
        XCTAssertEqual(record.turns.map(\.seat), [0, 1, 2, 3, 0, 1, 2, 3])
        XCTAssertEqual(record.turns.map(\.vote), ["", "approve", "deny", "deny", "", "approve", "deny", "deny"])
        XCTAssertEqual(record.turns[1].stakes, "critical")
        XCTAssertNil(record.tri)

        let magi = try XCTUnwrap(record.magi)
        XCTAssertEqual(magi.result, "denied")
        XCTAssertEqual(magi.approvals, 1)
        XCTAssertEqual(magi.denials, 2)
        XCTAssertEqual(magi.of, 3)
        XCTAssertEqual(magi.stakes, "critical")
        XCTAssertEqual(magi.required, 3)
        XCTAssertEqual(magi.round, 2)
        XCTAssertEqual(magi.rounds.map(\.round), [1, 2])
        XCTAssertEqual(magi.rounds.map(\.result), ["denied", "denied"])

        XCTAssertEqual(reply.steps.map(\.stage), ["proposal", "vote", "vote", "vote", "tally", "amend", "vote", "vote", "vote", "tally"])
        XCTAssertEqual(reply.steps.map(\.seat), [0, 1, 2, 3, nil, 0, 1, 2, 3, nil])
    }

    // MARK: The row, the summary and the work row

    func testRowLabelsOfFinishedReplies() throws {
        let tri = try triReply()
        let triRecord = try XCTUnwrap(tri.council)
        let triLabel = Council.label(tri)
        XCTAssertEqual(triLabel, Council.RowLabel(text: "Triumvirate: approved after 1 fix round, optimized", live: false))
        XCTAssertEqual(Council.badge(triRecord, label: triLabel), "", "the label names the style already")
        XCTAssertFalse(Council.isLive(tri))

        let magi = try magiReply()
        let magiRecord = try XCTUnwrap(magi.council)
        let magiLabel = Council.label(magi)
        XCTAssertEqual(magiLabel.text, "Magi: denied on the amended reply, 1 of 3 (critical: all must approve)")
        XCTAssertEqual(magiLabel.text, magi.stepsSummary, "the PC's summary starts with the same phrase")
        XCTAssertFalse(magiLabel.live)
        XCTAssertEqual(Council.badge(magiRecord, label: magiLabel), "")

        // Seats that added something, without a summing-up step: "Council of 3", with the style.
        var merge = CouncilRecord(style: "merge")
        merge.turns = [
            CouncilTurn(id: "c1", kind: "draft", text: "A", seat: 1),
            CouncilTurn(id: "c2", kind: "draft", text: "B", seat: 2),
            CouncilTurn(id: "c3", kind: "draft", status: "error", seat: 3),
        ]
        merge.phase = "done"
        var message = ChatMessage()
        message.council = merge
        XCTAssertEqual(Council.label(message).text, "Council of 2")
        XCTAssertEqual(Council.badge(merge, label: Council.label(message)), "Merge")
        message.council?.turns = []
        XCTAssertEqual(Council.label(message).text, "Merge council")
        message.council = nil
        XCTAssertEqual(Council.label(message), Council.RowLabel(text: "", live: false))
    }

    func testSummaryWithoutTheCouncil() throws {
        let tri = try triReply()
        XCTAssertEqual(Council.phrase(tri.steps), "Triumvirate: approved after 1 fix round, optimized")
        XCTAssertEqual(Council.withoutCouncil(tri.stepsSummary, steps: tri.steps), "")
        let work = Council.workMessage(tri)
        XCTAssertTrue(work.steps.isEmpty, "the council's steps have a row of their own")
        XCTAssertEqual(work.stepsSummary, "")
        XCTAssertEqual(work.content, tri.content)

        // The council's part leads the summary; the rest stays for the work row.
        let steps = [
            ToolStep(id: "c1", kind: "council", status: "done", title: "Analyst answered", stage: "draft", seat: 1),
            ToolStep(id: "c2", kind: "council", status: "done", title: "Creative answered", stage: "draft", seat: 2),
            ToolStep(id: "c3", kind: "council", status: "done", title: "Skeptic answered", stage: "draft", seat: 3),
            ToolStep(id: "s1", kind: "search", status: "done", title: "Searched the web"),
        ]
        XCTAssertEqual(Council.phrase(steps), "Council of 3")
        XCTAssertEqual(Council.withoutCouncil("Council of 3 · Thought for 4 s · Searched the web", steps: steps),
                       "Thought for 4 s · Searched the web")
        XCTAssertEqual(Council.withoutCouncil("Thought for 4 s", steps: steps), "Thought for 4 s")
        XCTAssertEqual(Council.nonCouncilSteps(steps).map(\.id), ["s1"])
        // The route's choice is the phrase when there is one; a seat that didn't finish doesn't count.
        let routed = steps + [ToolStep(id: "route", kind: "council", status: "done", title: "Chose Skeptic", stage: "route")]
        XCTAssertEqual(Council.phrase(routed), "Chose Skeptic")
        XCTAssertEqual(Council.phrase([ToolStep(id: "c1", kind: "council", status: "running", title: "x", stage: "draft", seat: 1)]), "")
        XCTAssertEqual(Council.phrase([]), "")

        // A reply without a council goes to the work row as it is.
        var plain = ChatMessage()
        plain.steps = [steps[3]]
        plain.stepsSummary = "Searched the web"
        XCTAssertEqual(Council.workMessage(plain), plain)
    }

    // MARK: The Triumvirate and the Magi

    func testTriumvirateView() throws {
        let reply = try triReply()
        let record = try XCTUnwrap(reply.council)
        let view = try XCTUnwrap(Council.triView(record, steps: reply.steps))
        XCTAssertEqual(view.title, "Triumvirate: approved after 1 fix round, optimized")
        XCTAssertEqual(view.tier, 1)
        XCTAssertTrue(view.showsTier)
        XCTAssertTrue(view.open.isEmpty)
        XCTAssertEqual(view.questions, ["About how many photos (or gigabytes) are there?"])
        XCTAssertTrue(view.optimized)
        XCTAssertFalse(view.setAside)
        XCTAssertEqual(Council.tierWords(1), Council.Words(label: "Tier 1", help: "Changes you can undo"))
        XCTAssertEqual(Council.tierWords(7).label, "Tier 0")
        XCTAssertEqual(Council.sameModelLine(record), "Builder, Reviewer and Optimizer used the same model.")

        // Without the summing-up step, the state speaks.
        XCTAssertEqual(Council.triView(record, steps: [])?.title, "Triumvirate")
        var other = record
        other.tri?.state = "unseated"
        other.tri?.tier = 5
        other.tri?.open = ["", "  ", "No off-site copy"]
        let unseated = try XCTUnwrap(Council.triView(other, steps: []))
        XCTAssertEqual(unseated.title, "The Triumvirate couldn’t sit")
        XCTAssertFalse(unseated.showsTier)
        XCTAssertEqual(unseated.tier, 0)
        XCTAssertEqual(unseated.open, ["No off-site copy"])
        other.tri?.state = "working"
        XCTAssertEqual(Council.triView(other, steps: [])?.title, "")
        other.sameModel = ["Builder"]
        XCTAssertEqual(Council.sameModelLine(other), "")

        let magi = try XCTUnwrap(magiReply().council)
        XCTAssertNil(Council.triView(magi, steps: []))
    }

    func testMagiTilesAndResult() throws {
        let record = try XCTUnwrap(magiReply().council)
        let tiles = Council.magiTiles(record)
        XCTAssertEqual(tiles.map(\.seat.name), ["Melchior", "Balthasar", "Casper"])
        XCTAssertEqual(tiles.map { $0.turn?.id }, ["c6", "c7", "c8"], "the latest round's votes")
        XCTAssertEqual(tiles.map(\.vote), ["approve", "deny", "deny"])
        XCTAssertEqual(tiles.map(\.voteText), ["Approve", "Deny", "Deny"])
        XCTAssertEqual(tiles.map(\.stakes), ["critical", "critical", "critical"])
        XCTAssertEqual(tiles.map(\.status), ["done", "done", "done"])

        XCTAssertEqual(Council.magiResult(record), Council.MagiOutcome(
            title: "Denied, 1 of 3 approved", detail: "Critical stakes: all 3 must approve.", result: "denied"))

        var approved = record
        approved.magi?.result = "approved"
        approved.magi?.approvals = 3
        XCTAssertEqual(Council.magiResult(approved).title, "Approved on the amended reply, 3 of 3")
        approved.magi?.round = 1
        approved.magi?.approvals = 2
        approved.magi?.stakes = "routine"
        approved.magi?.required = nil
        XCTAssertEqual(Council.magiResult(approved), Council.MagiOutcome(
            title: "Approved, 2 of 3", detail: "Routine stakes: 2 of 3 must approve.", result: "approved"))
        approved.magi?.result = "none"
        XCTAssertEqual(Council.magiResult(approved).title, "No clear vote")
        approved.magi?.result = "pending"
        XCTAssertEqual(Council.magiResult(approved), Council.MagiOutcome(title: "", detail: "", result: "pending"))

        // A judge that sat out, and one still voting.
        var live = CouncilRecord(style: "magi")
        live.seats = record.seats
        live.seats[2].problem = "Its model isn't installed."
        live.turns = [
            CouncilTurn(id: "c1", kind: "proposal", seat: 0),
            CouncilTurn(id: "c2", kind: "vote", status: "running", seat: 1),
        ]
        let liveTiles = Council.magiTiles(live)
        XCTAssertEqual(liveTiles.map(\.status), ["running", "waiting", "skipped"])
        XCTAssertEqual(liveTiles.map(\.voteText), ["Voting…", "Waiting", "Sat out"])
        XCTAssertEqual(Council.magiTiles(CouncilRecord(style: "merge")), [])
        XCTAssertEqual(Council.stakesWord("odd"), "Routine")
    }

    // MARK: Turns

    func testTurnTitlesMetaAndFootLine() throws {
        let reply = try magiReply()
        let record = try XCTUnwrap(reply.council)
        let proposal = record.turns[0]
        XCTAssertEqual(Council.turnTitle(proposal, record: record, steps: reply.steps), "The chair proposed a reply")
        XCTAssertEqual(Council.turnTitle(proposal, record: record, steps: []), "The chair: Proposed reply")
        XCTAssertEqual(Council.turnTitle(CouncilTurn(id: "cx", kind: "vote", seat: 9), record: record, steps: []), "The council: Vote")
        XCTAssertEqual(Council.turnTitle(CouncilTurn(id: "cy", kind: "new-kind"), record: record, steps: []), "The council: Work")
        XCTAssertEqual(Council.turnMeta(proposal, record: record), "Gemma 4 12B · 129 tokens · 1 s")
        XCTAssertEqual(Council.turnMeta(record.turns[1], record: record), "Gemma 4 12B · 34 tokens · under 1 s")
        XCTAssertEqual(Council.seat(record, 0)?.name, "The chair")
        XCTAssertEqual(Council.seat(record, 0)?.modelText, "Gemma 4 12B")
        XCTAssertEqual(Council.seat(record, 2)?.name, "Balthasar")
        XCTAssertNil(Council.seat(record, 9))
        XCTAssertNil(Council.seat(record, nil))
        XCTAssertEqual(Council.footLine(record), "Final answer by Gemma 4 12B, the council took 5 s.")
        var working = record
        working.phase = "seats"
        working.ms = nil
        XCTAssertEqual(Council.footLine(working), "")
        working.sideBySide = true
        XCTAssertEqual(Council.footLine(working), "Seats ran side by side.")

        XCTAssertEqual(Council.statusWord("running"), "Writing")
        XCTAssertEqual(Council.statusWord("skipped"), "Sat out")
        XCTAssertEqual(Council.statusWord("glowing"), "Done")
        XCTAssertEqual(CouncilTurn(id: "c1", kind: "draft", status: "glowing").shownStatus, "done")
        XCTAssertTrue(CouncilTurn(id: "c1", kind: "draft", status: "waiting").isActive)
        XCTAssertFalse(CouncilTurn(id: "c1", kind: "draft", status: "done").isActive)
    }

    func testTurnMarkdownMatchesTheWeb() {
        XCTAssertEqual(
            Council.turnMarkdown("GOAL: Keep the photos safe\nCHECKS:\n- Two copies\n- One off site\nSIDE-EFFECT TIER: 1", kind: "contract"),
            "**Goal:** Keep the photos safe\n\n**Checks**\n\n- Two copies\n- One off site\n\n**Side-effect tier:** 1\n")
        XCTAssertEqual(
            Council.turnMarkdown("## FINDINGS:\n- [MAJOR] No off-site copy\n1. [minor] Wordy\nVERDICT: REVISE", kind: "review"),
            "**Findings**\n\n- **Major:** No off-site copy\n1. **Minor:** Wordy\n\n**Verdict:** Revise\n")
        XCTAssertEqual(
            Council.turnMarkdown("**Reasons:** Solid plan\nSTAKES: CRITICAL\nVOTE: APPROVE", kind: "vote"),
            "**Reasons:** Solid plan\n\n**Stakes:** Critical\n\n**Vote:** Approve\n")
        XCTAssertEqual(Council.turnMarkdown("Just an answer\n\n\n\nwith gaps", kind: "draft"), "Just an answer\n\n\n\nwith gaps")
        XCTAssertEqual(
            Council.turnMarkdown("\n\nANSWER: Use two drives\nASSUMPTIONS:\n- Windows", kind: "build"),
            "**Answer:** Use two drives\n\n**Assumptions**\n\n- Windows")
        // [MAJOR] tags only become words in a review; a heading of another form stays as written.
        XCTAssertEqual(Council.turnMarkdown("[MAJOR] Wordy", kind: "contract"), "[MAJOR] Wordy")
        XCTAssertEqual(Council.turnMarkdown("VOTE: deny", kind: "contract"), "VOTE: deny")
        XCTAssertNil(Council.formHeads("draft"))
        XCTAssertEqual(Council.formHeads("spot-check"), ["FINDINGS", "COVERAGE", "VERDICT"])
    }

    func testTextOfATurnStreamsIn() {
        var record = CouncilRecord(style: "merge")
        record.turns = [
            CouncilTurn(id: "c1", kind: "draft", text: "Think about"),
            CouncilTurn(id: "c2", kind: "draft", status: "running"),
        ]
        XCTAssertTrue(Council.applyText(&record, turnId: "c1", at: 11, add: " which photos"))
        XCTAssertEqual(record.turns[0].text, "Think about which photos")
        // The same piece again (a whole record came first): nothing changes.
        XCTAssertFalse(Council.applyText(&record, turnId: "c1", at: 11, add: " which photos"))
        // A piece that overlaps the end: only what's new is added.
        XCTAssertTrue(Council.applyText(&record, turnId: "c1", at: 18, add: "photos you"))
        XCTAssertEqual(record.turns[0].text, "Think about which photos you")
        // A gap (an event was missed): left for the next whole record.
        XCTAssertFalse(Council.applyText(&record, turnId: "c1", at: 99, add: "later"))
        XCTAssertEqual(record.turns[0].text, "Think about which photos you")
        // Places are counted as the PC counts them: an emoji is one character.
        record.turns[0].text = "Photos 📷 first"
        XCTAssertTrue(Council.applyText(&record, turnId: "c1", at: 14, add: ", then 🎥"))
        XCTAssertEqual(record.turns[0].text, "Photos 📷 first, then 🎥")
        XCTAssertFalse(Council.applyText(&record, turnId: "c1", at: 9, add: "first, then 🎥"))
        XCTAssertTrue(Council.applyText(&record, turnId: "c1", at: 8, add: " second"))
        XCTAssertEqual(record.turns[0].text, "Photos 📷 second")
        // Unknown turns and places before the start are ignored.
        XCTAssertFalse(Council.applyText(&record, turnId: "nope", at: 0, add: "x"))
        XCTAssertFalse(Council.applyText(&record, turnId: "c1", at: -1, add: "x"))
        // Text after thinking: the turn no longer thinks.
        record.turns[1].thinking = true
        XCTAssertTrue(Council.applyText(&record, turnId: "c2", at: 0, add: "Sync"))
        XCTAssertFalse(record.turns[1].thinking)
        XCTAssertEqual(record.turns[1].text, "Sync")
    }

    // MARK: The stream of a Magi reply

    func testStreamReplayGivesTheFinishedRecord() throws {
        let events = try Fixture.decode([StreamEvent].self, "council_events")
        XCTAssertEqual(events.count, 496)
        XCTAssertEqual(events.first?.type, "council")
        XCTAssertEqual(events.filter { $0.type == "councilText" }.count, 358)
        XCTAssertTrue(events.filter { $0.type == "council" }.allSatisfy { $0.council != nil })
        XCTAssertTrue(events.filter { $0.type == "councilText" }.allSatisfy { !$0.turnId.isEmpty && $0.at != nil })

        var message = ChatMessage()
        message.id = "m3a1b2c3d4e5"
        message.pending = true
        var content = ""
        var liveLabels: [String] = []
        var sawFirstVote = false
        for event in events {
            XCTAssertEqual(event.messageId, message.id)
            switch event.type {
            case "council":
                message.council = try XCTUnwrap(event.council)
            case "councilText":
                var record = try XCTUnwrap(message.council, "text comes after the record it belongs to")
                Council.applyText(&record, turnId: event.turnId, at: event.at ?? -1, add: event.add)
                message.council = record
            case "step":
                let step = try XCTUnwrap(event.step)
                message.steps = StepMerge.merge(step, into: message.steps)
            case "delta":
                content += event.content
            default:
                break
            }
            let label = Council.label(message)
            if label.live {
                XCTAssertTrue(label.text.hasSuffix("…"), label.text)
                if liveLabels.last != label.text {
                    liveLabels.append(label.text)
                }
            }
            if !sawFirstVote, let record = message.council, record.turns.first(where: { $0.id == "c2" })?.status == "done" {
                // Melchior has voted; the others have not yet.
                sawFirstVote = true
                let tiles = Council.magiTiles(record)
                XCTAssertEqual(tiles.map(\.vote), ["approve", "", ""])
                XCTAssertEqual(tiles[1].voteText, "Waiting")
                XCTAssertEqual(Council.magiResult(record).title, "", "nothing counted yet")
            }
        }
        XCTAssertTrue(sawFirstVote)
        for expected in ["The chair is proposing a reply…", "Melchior is voting…", "Balthasar is voting…", "Casper is voting…",
                         "The chair is amending the proposal…"] {
            XCTAssertTrue(liveLabels.contains(expected), "\(expected) in \(liveLabels)")
        }

        let done = try XCTUnwrap(events.last)
        XCTAssertEqual(done.type, "done")
        let final = try XCTUnwrap(done.message)
        let finalRecord = try XCTUnwrap(final.council)
        let replayed = try XCTUnwrap(message.council)
        XCTAssertEqual(replayed.phase, "final", "the seats were done before the answer was written")
        XCTAssertEqual(finalRecord.phase, "done")
        XCTAssertEqual(replayed.turns.map(\.id), finalRecord.turns.map(\.id))
        XCTAssertEqual(replayed.turns.map(\.text), finalRecord.turns.map(\.text))
        XCTAssertEqual(replayed.magi, finalRecord.magi)
        XCTAssertEqual(message.steps.map(\.id), final.steps.map(\.id))
        XCTAssertEqual(message.steps.map(\.title), final.steps.map(\.title))
        XCTAssertEqual(message.steps.map(\.stage), final.steps.map(\.stage))
        XCTAssertEqual(content, final.content)

        // Once the seats are done, the row says the outcome (not live), as the finished reply does.
        XCTAssertEqual(Council.label(message), Council.RowLabel(text: Council.phrase(final.steps), live: false))
    }

    // MARK: Damaged records

    func testDamagedCouncilKeepsWhatCanBeRead() throws {
        let json = #"""
        {"id": "m9", "role": "assistant", "content": "Done.", "council": {
          "style": "debate",
          "seats": [{"n": 1, "name": "Analyst", "role": "analyst"}, {"name": "No number"}, "a seat", {"n": -1}],
          "chair": "not an object",
          "turns": [
            {"id": "c1", "kind": "draft", "status": "done", "text": "Yes", "seat": 1, "verdict": "pass", "round": 0},
            {"kind": "draft", "text": "no id"},
            {"id": "c2", "status": "done"},
            7,
            {"id": "c3", "kind": "revision", "status": "glowing", "seat": "two", "tokens": "many"}
          ],
          "magi": "x", "tri": [1], "sameModel": "Builder", "phase": 3, "ms": "slow"
        }}
        """#
        let message = try JSON.decode(ChatMessage.self, from: Data(json.utf8))
        XCTAssertEqual(message.content, "Done.")
        let record = try XCTUnwrap(message.council)
        XCTAssertEqual(record.style, "debate")
        XCTAssertEqual(record.seats.map(\.n), [1])
        XCTAssertEqual(record.chair.displayName, "")
        XCTAssertEqual(record.turns.map(\.id), ["c1", "c3"])
        XCTAssertNil(record.turns[0].verdict)
        XCTAssertEqual(record.turns[0].round, 1)
        XCTAssertNil(record.turns[1].seat)
        XCTAssertNil(record.turns[1].tokens)
        XCTAssertEqual(record.turns[1].shownStatus, "done")
        XCTAssertNil(record.magi)
        XCTAssertNil(record.tri)
        XCTAssertEqual(record.sameModel, [])
        XCTAssertEqual(record.phase, "seats")
        XCTAssertNil(record.ms)

        // A style the app doesn't know, "off", or a council that isn't an object: no council, the reply stays.
        for council in [#""council": {"style": "jury", "turns": []}"#, #""council": {"style": "off"}"#, #""council": "magi""#] {
            let reply = try JSON.decode(ChatMessage.self, from: Data(#"{"id": "m8", "content": "Hi", \#(council)}"#.utf8))
            XCTAssertNil(reply.council, council)
            XCTAssertEqual(reply.content, "Hi")
        }
        // On a message of the person, a council is never read.
        let user = try JSON.decode(ChatMessage.self, from: Data(#"{"id": "m7", "role": "user", "council": {"style": "merge"}}"#.utf8))
        XCTAssertNil(user.council)
    }

    // MARK: Settings, the chat's style, the gate and the request bodies

    func testCouncilSettings() throws {
        let json = #"""
        {"userName": "Alex", "council": false, "councilDefault": "magi", "councilLineups": {
          "magi": {"seats": [{"name": "Melchior", "role": "scientist"}, {"name": "Balthasar", "role": "protector"},
                             {"name": "Casper", "role": "intuitive"}], "chair": {"model": ""}},
          "merge": "broken",
          "jury": {"seats": [{"name": "Juror"}]},
          "route": {"seats": [{"name": " ", "role": "skeptic"}]}
        }}
        """#
        let settings = try JSON.decode(OracleSettings.self, from: Data(json.utf8))
        XCTAssertEqual(settings.council, false)
        XCTAssertEqual(settings.councilDefault, "magi")
        let lineups = try XCTUnwrap(settings.councilLineups)
        XCTAssertEqual(Set(lineups.byStyle.keys), ["magi", "route"])
        XCTAssertEqual(Council.lineupLine(lineups, style: "magi"), "3 seats: Melchior, Balthasar and Casper.")
        XCTAssertEqual(Council.lineupLine(lineups, style: "route"), "1 seat: Skeptic.")
        XCTAssertEqual(Council.lineupLine(lineups, style: "merge"), "")
        XCTAssertEqual(Council.lineupLine(lineups, style: "off"), "")
        XCTAssertEqual(Council.lineupLine(nil, style: "magi"), "")

        let older = try JSON.decode(OracleSettings.self, from: Data(#"{"councilDefault": "jury"}"#.utf8))
        XCTAssertNil(older.council)
        XCTAssertEqual(older.councilDefault, "off")
        XCTAssertNil(older.councilLineups)
    }

    func testStylesAndWords() throws {
        XCTAssertEqual(Council.styles, ["off", "merge", "review", "debate", "route", "triumvirate", "magi"])
        XCTAssertEqual(Council.storedStyles.count, 6)
        XCTAssertEqual(Council.style(""), "off")
        XCTAssertEqual(Council.style("MAGI"), "off")
        XCTAssertEqual(Council.style("triumvirate"), "triumvirate")
        XCTAssertEqual(Council.words("magi"), Council.Words(label: "Magi", help: "Three judges vote on the reply"))
        XCTAssertEqual(Council.words("triumvirate").label, "Triumvirate")
        XCTAssertEqual(Council.words("whatever").label, "Off")
        XCTAssertEqual(Council.roleLabel("protector"), "Protector")
        XCTAssertEqual(Council.roleLabel(""), "Analyst")
        XCTAssertEqual(Council.joinNames([]), "")
        XCTAssertEqual(Council.joinNames(["A"]), "A")
        XCTAssertEqual(Council.joinNames(["A", "B"]), "A and B")
        XCTAssertEqual(Council.joinNames(["A", "B", "C"]), "A, B and C")
        XCTAssertEqual(Council.kindWord("delta-review"), "Review of the changes")

        // A chat's style as the PC stores it: absent or unknown is Off ("").
        let chat = try JSON.decode(Chat.self, from: Data(#"{"id": "c1", "council": "review"}"#.utf8))
        XCTAssertEqual(chat.council, "review")
        for stored in [#""council": "jury""#, #""council": 3"#, #""title": "No council""#] {
            let other = try JSON.decode(Chat.self, from: Data(#"{"id": "c2", \#(stored)}"#.utf8))
            XCTAssertEqual(other.council, "", stored)
        }
    }

    func testFeatureGateAndRequestBodies() throws {
        let status = try JSON.decode(OracleStatus.self, from: Data(#"{"features": ["tools", "effort", "council"]}"#.utf8))
        XCTAssertTrue(Features.has(Features.council, in: status))
        let older = try Fixture.decode(OracleStatus.self, "status_screen")
        XCTAssertFalse(Features.has(Features.council, in: older), "a 2.0 PC has no council")

        func object<T: Encodable>(_ body: T) throws -> [String: Any] {
            try XCTUnwrap(JSONSerialization.jsonObject(with: JSON.encode(body)) as? [String: Any])
        }
        let send = try object(SendRequest(content: "Hi", images: [], effort: nil, council: "magi"))
        XCTAssertEqual(send["council"] as? String, "magi")
        XCTAssertNil(send["effort"])
        XCTAssertNil(try object(SendRequest(content: "Hi", images: []))["council"], "never to a PC without the council")
        var retry = RegenerateRequest()
        retry.council = "off"
        XCTAssertEqual(try object(retry)["council"] as? String, "off")
        let patch = try object(ChatPatch(council: "debate"))
        XCTAssertEqual(patch.count, 1)
        XCTAssertEqual(patch["council"] as? String, "debate")

        let event = try JSON.decode(StreamEvent.self, from: Data(
            #"{"type": "councilText", "messageId": "m1", "turnId": "c2", "at": 12, "add": "more"}"#.utf8))
        XCTAssertEqual(event.turnId, "c2")
        XCTAssertEqual(event.at, 12)
        XCTAssertEqual(event.add, "more")
        XCTAssertNil(event.council)

        let queued = try JSON.decode(QueuedMessage.self, from: Data(#"{"id": "q1", "content": "Next", "council": "route"}"#.utf8))
        XCTAssertEqual(queued.council, "route")
    }
}
