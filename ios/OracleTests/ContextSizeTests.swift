import XCTest
@testable import Oracle

/// The Context button (Oracle 2.4): the words and rules of ContextSize.swift, and decoding the
/// model's context fields. Expected strings are the web's (tests/web/context.test.mjs).
final class ContextSizeTests: XCTestCase {
    func testShortSizes() {
        XCTAssertEqual(ContextSize.short(16384), "16K")
        XCTAssertEqual(ContextSize.short(40960), "40K")
        XCTAssertEqual(ContextSize.short(1_048_576), "1M")
        XCTAssertEqual(ContextSize.short(0), "")
        XCTAssertEqual(ContextSize.short(nil), "")
    }

    func testRowsFollowTheModelsMaximum() {
        XCTAssertEqual(ContextSize.rows(setting: 0, max: 40960).map(\.value), [0, 8192, 16384, 32768, -1])
        XCTAssertEqual(ContextSize.rows(setting: 0, max: 40960).last?.label, "Max (40K)")
        XCTAssertEqual(ContextSize.rows(setting: 0, max: 0).map(\.value), [0] + ContextSize.sizes + [-1])
        XCTAssertTrue(ContextSize.rows(setting: 12000, max: 131072).contains { $0.value == 12000 })
    }

    func testTickedRowAndWords() {
        XCTAssertEqual(ContextSize.checked(setting: 131072, max: 131072), -1)
        XCTAssertEqual(ContextSize.checked(setting: 32768, max: 131072), 32768)
        XCTAssertEqual(ContextSize.setting(-5), 0)
        XCTAssertEqual(ContextSize.buttonLabel(setting: 0, max: 131072, live: 16384), "16K")
        XCTAssertEqual(ContextSize.buttonLabel(setting: -1, max: 131072, live: nil), "128K")
        XCTAssertEqual(ContextSize.changed(32768, max: 0, modelName: "Qwen", loaded: true, notice: ""),
                       "Reloading Qwen with a context size of 32K…")
    }

    func testDecodesTheModelsContextFields() throws {
        let json = #"{"id":"q","name":"Qwen","state":"loaded","contextSize":16384,"contextSetting":32768,"contextMax":131072}"#
        let m = try JSONDecoder().decode(CurrentModel.self, from: Data(json.utf8))
        XCTAssertEqual(m.contextSetting, 32768)
        XCTAssertEqual(m.contextMax, 131072)
        let old = try JSONDecoder().decode(CurrentModel.self, from: Data(#"{"id":"q","contextSetting":"x"}"#.utf8))
        XCTAssertEqual(old.contextSetting, 0)
        XCTAssertEqual(old.contextMax, 0)
    }
}
