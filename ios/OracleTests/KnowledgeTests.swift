import XCTest
@testable import Oracle

/// What Oracle remembers, has learned and will remind of: the same answers of the PC and the same
/// rules as in the web app and on Windows (tests/KnowledgeTests.cs).
final class KnowledgeTests: XCTestCase {
    private func read<T: Decodable>(_ type: T.Type, _ json: String) throws -> T {
        try JSON.decode(type, from: Data(json.utf8))
    }

    func testMemoryDecodesAndLeavesOutWhatCannotBeOpened() throws {
        let memory = try read(MemoryState.self, """
        {"scope":"app","enabled":false,"auto":true,"notes":[
          {"id":"the-garden","name":"The garden","facts":2,"chars":40},
          {"id":"../x","name":"Bad"},{"id":"empty","name":"","facts":-3},5]}
        """)
        XCTAssertFalse(memory.enabled)
        XCTAssertEqual(memory.notes.map(\.id), ["the-garden", "empty"])
        XCTAssertEqual(memory.notes.map(\.displayName), ["The garden", "empty"])
        XCTAssertEqual(memory.notes.map { KnowledgeRules.facts($0.facts) }, ["2 facts", "Empty"])
        XCTAssertEqual(KnowledgeRules.facts(1), "1 fact")
        XCTAssertTrue(try read(MemoryState.self, "{}").notes.isEmpty)
    }

    func testANoteWithoutItsTextIsNeverEdited() throws {
        XCTAssertEqual(try read(MemoryNote.self, #"{"id":"a","name":"A","text":"- b"}"#).text, "- b")
        XCTAssertThrowsError(try read(MemoryNote.self, #"{"id":"a","name":"A"}"#))
        XCTAssertThrowsError(try read(MemoryNote.self, #"{"id":"a","name":"A","text":5}"#))
    }

    func testOneFactPerLine() {
        XCTAssertEqual(KnowledgeRules.shown("- The beds face south.\n* Water early.\n\n- Ends - here "),
                       "The beds face south.\nWater early.\n\nEnds - here")
        XCTAssertEqual(KnowledgeRules.stored("The beds face south.\r\n\r\n  - Water early. \r\n"),
                       "- The beds face south.\n- Water early.")
        XCTAssertEqual(KnowledgeRules.stored(KnowledgeRules.shown("- a\n- b")), "- a\n- b")
        XCTAssertEqual(KnowledgeRules.stored("-5 degrees"), "- -5 degrees")
        XCTAssertEqual(KnowledgeRules.stored(" \n\n"), "")
    }

    func testWhatCanBeSaved() {
        XCTAssertNil(KnowledgeRules.noteProblem(name: " The  garden ", text: "x"))
        XCTAssertNotNil(KnowledgeRules.noteProblem(name: " ", text: "x"))
        XCTAssertNotNil(KnowledgeRules.noteProblem(name: String(repeating: "x", count: 61), text: "x"))
        XCTAssertNotNil(KnowledgeRules.noteProblem(name: "x", text: String(repeating: "x", count: 6000)))
        XCTAssertNil(KnowledgeRules.lessonProblem("Keep answers short."))
        XCTAssertNotNil(KnowledgeRules.lessonProblem("Too short"))
        XCTAssertNotNil(KnowledgeRules.lessonProblem(String(repeating: "x", count: 241)))
    }

    func testLessonsInTheirOrder() throws {
        let state = try read(LessonsState.self, """
        {"mode":"ask","max":15,"lessons":[
          {"id":"a1","text":"Keep answers short.","status":"off","by":"you"},
          {"id":"a2","text":"Use Celsius.","status":"on","by":"oracle"},
          {"id":"a3","text":"Name the plant first.","status":"proposed","by":"oracle"},
          {"id":"a5","text":"Be kind.","status":"on","by":"you"},
          {"id":"zz","text":"Bad id","status":"on"},{"id":"a4","text":"x","status":"other"}]}
        """)
        XCTAssertEqual(state.mode, "ask")
        XCTAssertEqual(state.lessons.map(\.id), ["a3", "a2", "a5", "a1"])
        XCTAssertEqual(state.lessons.map(KnowledgeRules.tag), ["Suggested", "Learned from your feedback", "Written by you", "Paused"])
        XCTAssertEqual(state.lessons.map { KnowledgeRules.action($0).title }, ["Keep", "Pause", "Pause", "Resume"])
        XCTAssertEqual(state.lessons.map { KnowledgeRules.action($0).status }, ["on", "off", "off", "on"])
    }

    func testRemindersNeedATimeAndAMessage() throws {
        let state = try read(RemindersState.self, """
        {"enabled":true,"version":7,"waiting":[
          {"id":"c1","message":"Call the dentist","at":"2026-12-24T17:00:00Z","chatTitle":"Dentist"},
          {"id":"c2","message":"x","at":"soon"},{"id":"c3","message":"","at":"2026-12-24T17:00:00Z"}],
         "shown":[{"id":"c4","message":"Tea","at":"2026-12-10T05:00:00Z","late":true}]}
        """)
        XCTAssertEqual(state.waiting.map(\.id), ["c1"])
        XCTAssertEqual(state.waiting[0].chatTitle, "Dentist")
        XCTAssertEqual(state.waiting[0].at, Date(timeIntervalSince1970: 1_798_131_600))
        XCTAssertTrue(state.shown[0].late)
    }

    func testOnlySafeIdsBecomeAddresses() {
        for id in ["the-garden", "a1", String(repeating: "x", count: 48)] {
            XCTAssertTrue(KnowledgeRules.isNoteId(id), id)
        }
        for id in ["", "-a", "../settings", "a b", "A", "a/b", "a%2f", String(repeating: "x", count: 49)] {
            XCTAssertFalse(KnowledgeRules.isNoteId(id), id)
        }
        XCTAssertTrue(KnowledgeRules.isShortId("0123456789abcdef"))
        XCTAssertFalse(KnowledgeRules.isShortId("0123/"))
    }

    @MainActor
    func testOnlyThePartsThePCHas() throws {
        XCTAssertTrue(KnowledgeView.parts(in: nil).isEmpty)
        let old = try read(OracleStatus.self, #"{"features":["tools"]}"#)
        XCTAssertTrue(KnowledgeView.parts(in: old).isEmpty)
        let new = try read(OracleStatus.self, #"{"features":["memory","lessons","ownTools"]}"#)
        XCTAssertEqual(KnowledgeView.parts(in: new), [.memory, .learning, .reminders])
    }
}
