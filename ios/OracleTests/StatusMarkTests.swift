import XCTest
@testable import Oracle

/// The same rules as tests/web/statusmark.test.mjs.
final class StatusMarkTests: XCTestCase {
    func testItTurnsClockwise() {
        XCTAssertEqual(StatusLook.ready.frame(at: 2, still: false).angle, 90, accuracy: 0.001)
        XCTAssertEqual(StatusLook.working.frame(at: 0.4, still: false).angle, 90, accuracy: 0.001)
    }

    func testReduceMotionKeepsItUprightAndLit() {
        for look in StatusLook.allCases {
            let frame = look.frame(at: 1234.5, still: true)
            XCTAssertEqual(frame.angle, 0)
            XCTAssertEqual(frame.light, 1, accuracy: 0.001)
        }
    }

    func testProblemsAndNoModelStandStill() {
        XCTAssertNil(StatusLook.problem.motion)
        XCTAssertNil(StatusLook.empty.motion)
        XCTAssertEqual(StatusLook.problem.frame(at: 3, still: false).angle, 0)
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
