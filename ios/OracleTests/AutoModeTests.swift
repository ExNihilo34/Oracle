import XCTest
@testable import Oracle

final class AutoModeTests: XCTestCase {
    private func status(_ json: String) throws -> OracleStatus {
        try JSONDecoder().decode(OracleStatus.self, from: Data(json.utf8))
    }

    func testTheModeComesFromThePC() throws {
        let auto = try status(#"{"features":["tools","approvals"],"approvals":{"mode":"auto"}}"#)
        XCTAssertTrue(AutoMode.shown(auto) && AutoMode.isOn(auto))
        let ask = try status(#"{"features":["approvals"],"approvals":{"mode":"ask"}}"#)
        XCTAssertTrue(AutoMode.shown(ask))
        XCTAssertFalse(AutoMode.isOn(ask))
        // An older Oracle, or a mode this app doesn't know, never counts as Auto.
        for json in [#"{"features":["tools"],"approvals":{"mode":"auto"}}"#, #"{"features":["approvals"]}"#,
                     #"{"features":["approvals"],"approvals":{"mode":"always"}}"#, #"{"features":["approvals"],"approvals":7}"#] {
            XCTAssertFalse(AutoMode.isOn(try status(json)), json)
        }
        XCTAssertFalse(AutoMode.shown(nil))
    }

    func testAStepSaysWhatAutoDid() throws {
        let step = try JSONDecoder().decode(ToolStep.self, from: Data(
            #"{"id":"s1","kind":"folder","status":"waiting","autoWhy":"it deletes something"}"#.utf8))
        XCTAssertFalse(step.auto)
        XCTAssertEqual(AutoMode.asking(step), "Auto is asking because it deletes something.")
        var done = step
        done.status = "done"
        done.auto = true
        XCTAssertEqual(AutoMode.asking(done), "")
        XCTAssertEqual(StepMerge.summaryText(steps: [done], thinkingMs: 0), "Auto allowed 1 action")
        XCTAssertEqual(StepMerge.summaryText(steps: [done, done], thinkingMs: 2000), "Thought for 2 s · Auto allowed 2 actions")
    }
}
