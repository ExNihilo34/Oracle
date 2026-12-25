import XCTest
@testable import Oracle

/// What another device wrote appears in the open chat, and a reminder that came due on the phone.
final class LiveNewsTests: XCTestCase {
    private func status(_ json: String) throws -> OracleStatus {
        try JSON.decode(OracleStatus.self, from: Data(json.utf8))
    }

    func testTheListIsReadAgainWhenAnyDeviceChangedAChat() throws {
        let first = try status(#"{"chats":{"version":4}}"#)
        XCTAssertFalse(LiveNews.chatsChanged(from: nil, to: first))
        XCTAssertFalse(LiveNews.chatsChanged(from: first, to: first))
        XCTAssertTrue(LiveNews.chatsChanged(from: first, to: try status(#"{"chats":{"version":5}}"#)))
        // (Oracle was started again: it counts from the beginning.)
        XCTAssertTrue(LiveNews.chatsChanged(from: first, to: try status(#"{"chats":{"version":1}}"#)))
        let old = try status(#"{"model":{"id":"m"}}"#)
        XCTAssertFalse(LiveNews.chatsChanged(from: old, to: old))
        XCTAssertFalse(LiveNews.chatsChanged(from: first, to: try status(#"{"chats":"odd"}"#)))
    }

    func testRemindersAreReadWhenOneIsDueOrWasClosedElsewhere() throws {
        let quiet = try status(#"{"reminders":{"version":2,"unseen":0}}"#)
        let due = try status(#"{"reminders":{"version":3,"unseen":1}}"#)
        XCTAssertFalse(LiveNews.remindersChanged(from: nil, to: quiet, showing: false))
        XCTAssertTrue(LiveNews.remindersChanged(from: nil, to: due, showing: false))
        XCTAssertTrue(LiveNews.remindersChanged(from: quiet, to: due, showing: false))
        XCTAssertFalse(LiveNews.remindersChanged(from: due, to: due, showing: true))
        XCTAssertFalse(LiveNews.remindersChanged(from: due, to: quiet, showing: false))
        XCTAssertTrue(LiveNews.remindersChanged(from: due, to: quiet, showing: true))
        XCTAssertFalse(LiveNews.remindersChanged(from: nil, to: try status("{}"), showing: true))
    }

    func testTheOpenChatIsReadOncePerChange() {
        let early = Date(timeIntervalSince1970: 100), late = Date(timeIntervalSince1970: 200)
        XCTAssertFalse(LiveNews.readAgain(listed: nil, shown: early, caughtUp: nil))
        XCTAssertFalse(LiveNews.readAgain(listed: early, shown: early, caughtUp: nil))
        XCTAssertTrue(LiveNews.readAgain(listed: late, shown: early, caughtUp: nil))
        XCTAssertFalse(LiveNews.readAgain(listed: late, shown: early, caughtUp: late))
        XCTAssertTrue(LiveNews.readAgain(listed: late, shown: nil, caughtUp: early))
    }

    func testTheOldestReminderThatNobodyClosedComesFirst() throws {
        let state = try JSON.decode(RemindersState.self, from: Data("""
        {"waiting":[{"id":"d4","message":"Later","at":"2026-12-10T09:00:00Z"}],"shown":[
          {"id":"d3","message":"Third","at":"2026-12-10T07:00:00Z","chatId":"8f3c"},
          {"id":"d2","message":"Second","at":"2026-12-10T06:00:00Z","seen":true},
          {"id":"d1","message":"First","at":"2026-12-10T05:00:00Z","seen":false}]}
        """.utf8))
        XCTAssertEqual(KnowledgeRules.due(state.shown).map(\.id), ["d1", "d3"])
        XCTAssertEqual(KnowledgeRules.due(state.shown).map(\.chatId), ["", "8f3c"])
    }

    func testAChatThatWaitsForAnAnswerIsShownUnlessItIsOpen() throws {
        let chats = try JSON.decode([ChatSummary].self, from: Data("""
        [{"id":"a1","title":"Sums","generating":true,"asking":true},{"id":"b2","generating":true},
         {"id":"c3","title":"","generating":true,"asking":true},{"id":"d4","asking":"odd"}]
        """.utf8))
        XCTAssertEqual(LiveNews.waiting(chats, open: nil, later: []).map(\.id), ["c3", "a1"])
        XCTAssertEqual(LiveNews.waiting(chats, open: "c3", later: []).map(\.id), ["a1"])
        XCTAssertEqual(LiveNews.waiting(chats, open: "c3", later: ["a1"]).map(\.id), [])
        XCTAssertEqual(LiveNews.waitingText([chats[0]]), "\u{201C}Sums\u{201D} needs your answer")
        XCTAssertEqual(LiveNews.waitingText([chats[2], chats[0]]), "2 chats need your answer")
    }
}
