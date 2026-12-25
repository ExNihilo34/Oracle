import XCTest
@testable import Oracle

final class PermissionsTests: XCTestCase {
    private func status(_ json: String) throws -> OracleStatus {
        try JSONDecoder().decode(OracleStatus.self, from: Data(json.utf8))
    }

    private func sent(_ change: ApprovalsChange?) throws -> [String: String]? {
        guard let change else { return nil }
        return try JSONDecoder().decode([String: String].self, from: JSONEncoder().encode(change))
    }

    func testTheModeComesFromThePC() throws {
        let auto = try status(#"{"features":["tools","approvals"],"approvals":{"mode":"auto"}}"#)
        XCTAssertTrue(Permissions.shown(auto))
        XCTAssertEqual(Permissions.mode(auto), .auto)
        let ask = try status(#"{"features":["approvals"],"approvals":{"mode":"ask"}}"#)
        XCTAssertTrue(Permissions.shown(ask))
        XCTAssertEqual(Permissions.mode(ask), .ask)
        // An older Oracle, or a mode this app doesn't know, always counts as asking.
        for json in [#"{"features":["tools"],"approvals":{"mode":"auto","bypass":true}}"#, #"{"features":["approvals"]}"#,
                     #"{"features":["approvals"],"approvals":{"mode":"always"}}"#, #"{"features":["approvals"],"approvals":7}"#] {
            XCTAssertEqual(Permissions.mode(try status(json)), .ask, json)
        }
        XCTAssertFalse(Permissions.shown(nil))
    }

    func testBypassAndTheListComeWithOracle38() throws {
        let old = try status(#"{"features":["approvals"],"approvals":{"mode":"auto"}}"#)
        XCTAssertFalse(Permissions.hasBypass(old))
        XCTAssertEqual(Permissions.choices(old), [.ask, .auto])
        XCTAssertEqual(try sent(Permissions.change(to: .ask, list: "ignored", from: old)), ["mode": "ask"])

        let new = try status(#"{"features":["approvals"],"approvals":{"mode":"auto","bypass":true,"alwaysAsk":"Broker bot"}}"#)
        XCTAssertEqual(Permissions.mode(new), .bypass)
        XCTAssertEqual(Permissions.choices(new), [.ask, .auto, .bypass])
        XCTAssertNil(Permissions.change(to: .bypass, list: " Broker bot\n", from: new))
        XCTAssertEqual(try sent(Permissions.change(to: .bypass, list: "", from: new)), ["alwaysAsk": ""])
        XCTAssertEqual(try sent(Permissions.change(to: .auto, list: "Broker bot, Ledger", from: new)),
                       ["mode": "auto", "alwaysAsk": "Broker bot, Ledger"])

        let off = try status(#"{"features":["approvals"],"approvals":{"mode":"ask","bypass":false,"alwaysAsk":""}}"#)
        XCTAssertEqual(Permissions.mode(off), .ask)
        XCTAssertEqual(try sent(Permissions.change(to: .bypass, list: "", from: off)), ["mode": "bypass"])
    }

    func testBypassSaysWhatItRisksAndWhatStaysAsked() {
        for words in ["without asking", "trading and money", "“Always ask about”", "all your devices"] {
            XCTAssertTrue(Permissions.Mode.bypass.note.contains(words), words)
        }
        XCTAssertEqual(Permissions.Mode.ask.note, "")
    }

    func testAStepSaysWhatHappened() throws {
        let step = try JSONDecoder().decode(ToolStep.self, from: Data(
            #"{"id":"s1","kind":"folder","status":"waiting","autoWhy":"it deletes something for good"}"#.utf8))
        XCTAssertFalse(step.auto)
        XCTAssertEqual(Permissions.asking(step), "Oracle is asking because it deletes something for good.")
        var done = step
        done.status = "done"
        done.auto = true
        XCTAssertEqual(Permissions.asking(done), "")
        XCTAssertEqual(StepMerge.summaryText(steps: [done], thinkingMs: 0), "1 action without asking")
        XCTAssertEqual(StepMerge.summaryText(steps: [done, done], thinkingMs: 2000), "Thought for 2 s · 2 actions without asking")
    }
}
