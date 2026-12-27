import XCTest
@testable import Oracle

/// The same rules as tests/web/statusmark.test.mjs.
final class StatusMarkTests: XCTestCase {
    func testItTurnsClockwise() {
        var place = StatusLook.Place()
        for _ in 0..<20 { place = StatusLook.ready.advance(place, by: 0.1) }
        XCTAssertEqual(StatusLook.ready.frame(at: place).angle, 90, accuracy: 0.001)
    }

    func testAChangeOfStateOrAPauseNeverJumps() {
        let place = StatusLook.Place(turn: 0.25, color: 0.5, blink: 0.5)
        XCTAssertEqual(StatusLook.working.advance(place, by: 0), place)
        XCTAssertLessThan(StatusLook.ready.frame(at: StatusLook.ready.advance(place, by: 3600)).angle, 105)
        XCTAssertEqual(StatusLook.ready.advance(place, by: -5), place)
    }

    func testReduceMotionKeepsItUprightAndLit() {
        for look in StatusLook.allCases {
            let frame = look.frame(at: StatusLook.Place())
            XCTAssertEqual(frame.angle, 0)
            XCTAssertEqual(frame.light, 1, accuracy: 0.001)
        }
    }

    func testProblemsAndNoModelStandStill() {
        XCTAssertNil(StatusLook.problem.motion)
        XCTAssertNil(StatusLook.empty.motion)
        XCTAssertEqual(StatusLook.problem.advance(StatusLook.Place(turn: 0.4), by: 1), StatusLook.Place())
    }

    func testItNeverBlinksFasterThanTwiceASecond() {
        for motion in StatusLook.allCases.compactMap(\.motion) {
            XCTAssertGreaterThanOrEqual(motion.blink, 0.5)
            XCTAssertLessThanOrEqual(motion.fps, 24)
        }
    }

    func testTheColoursCloseTheCircle() {
        XCTAssertEqual(StatusLook.colorAt(0), [61, 214, 140])
        XCTAssertEqual(StatusLook.colorAt(1), [61, 214, 140])
        for step in 0..<100 {
            let rgb = StatusLook.colorAt(Double(step) / 100)
            XCTAssertLessThan(rgb[0], max(rgb[1], rgb[2]))
        }
    }
}
