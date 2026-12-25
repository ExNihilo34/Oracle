import XCTest
@testable import Oracle

/// The same cases as tests/web/thinkingline.test.mjs and the Windows app's ThinkingLineTests.cs.
final class ThinkingLineTests: XCTestCase {
    func testWordsAreTheSameOnEveryDevice() {
        XCTAssertEqual(ThinkingLine.seed("m0000001"), 446)
        XCTAssertEqual(ThinkingLine.seed(""), 0)
        XCTAssertEqual(ThinkingLine.word(seed: 446, ms: 0), "Thinking")
        XCTAssertEqual(ThinkingLine.word(seed: 446, ms: 3999), "Thinking")
        XCTAssertEqual([4000.0, 8000, 12000, 16000].map { ThinkingLine.word(seed: 446, ms: $0) },
                       ["Looking closer", "Pondering", "Weighing it up", "Decoding"])
        XCTAssertEqual(Set(ThinkingLine.words).count, 12)
    }

    func testANewWordIsWrittenLetterByLetter() {
        XCTAssertEqual(ThinkingLine.shown(seed: 446, ms: 0), "Thinking…")
        XCTAssertEqual(ThinkingLine.shown(seed: 446, ms: 4000), "L")
        XCTAssertEqual(ThinkingLine.shown(seed: 446, ms: 4035), "Lo")
        XCTAssertEqual(ThinkingLine.shown(seed: 446, ms: 5000), "Looking closer…")
        XCTAssertEqual(ThinkingLine.shown(seed: 446, ms: 5000, still: true), "Thinking…")
    }

    func testTheTime() {
        XCTAssertEqual([0.0, 2999, 3000, 12400, 65000, 3_720_000].map { ThinkingLine.time(ms: $0) },
                       ["", "", "3 s", "12 s", "1 m 5 s", "1 h 2 m"])
    }

    func testWhereTheTimeStarts() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        XCTAssertEqual(ThinkingLine.start(created: now.addingTimeInterval(-40), now: now), now.addingTimeInterval(-40))
        XCTAssertEqual(ThinkingLine.start(created: now.addingTimeInterval(5), now: now), now)
        XCTAssertEqual(ThinkingLine.start(created: now.addingTimeInterval(-90_000), now: now), now)
        XCTAssertEqual(ThinkingLine.start(created: nil, now: now), now)
    }
}
