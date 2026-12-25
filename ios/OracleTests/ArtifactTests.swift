import XCTest
@testable import Oracle

/// The documents a reply wrote: found in its text by the same rules as on the PC.
final class ArtifactTests: XCTestCase {
    private struct Case: Decodable {
        struct Found: Decodable {
            let title: String
            let language: String
            let content: String
            let closed: Bool
            let kind: String
        }

        let name: String
        let text: String
        let found: [Found]
    }

    /// tests/fixtures/artifact_cases.json, which the PC, its page and the Windows app are held to
    /// as well (read where it is: the simulator can read the Mac's files).
    static func cases(_ file: StaticString = #filePath) throws -> Data {
        let repository = URL(fileURLWithPath: "\(file)").deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        return try Data(contentsOf: repository.appendingPathComponent("tests/fixtures/artifact_cases.json"))
    }

    private func link(_ at: Int, _ title: String, version: Int = 1) throws -> ArtifactLink {
        let json = "{\"id\": \"0123456789abcdef\", \"version\": \(version), \"title\": \"\(title)\", \"kind\": \"markdown\", \"language\": \"md\", \"at\": \(at)}"
        return try JSON.decode(ArtifactLink.self, from: Data(json.utf8))
    }

    func testTheSameDocumentsAreFoundAsOnThePC() throws {
        let cases = try JSON.decode([Case].self, from: ArtifactTests.cases())
        XCTAssertTrue(cases.count >= 19)
        for one in cases {
            let found = ArtifactRules.parse(ArtifactRules.lines(one.text))
            XCTAssertEqual(found.map(\.title), one.found.map(\.title), one.name)
            XCTAssertEqual(found.map(\.language), one.found.map(\.language), one.name)
            XCTAssertEqual(found.map(\.content), one.found.map(\.content), one.name)
            XCTAssertEqual(found.map(\.closed), one.found.map(\.closed), one.name)
            XCTAssertEqual(found.map { ArtifactRules.kind(language: $0.language, content: $0.content) }, one.found.map(\.kind), one.name)
        }
    }

    func testACardStandsWhereTheDocumentWas() throws {
        let text = "Here it is.\n\nArtifact: Plan\n```md\n# Plan\n```\n\nAnd a second.\r\n\r\nArtifact: List\r\n```md\r\n- a\r\n```"
        let pieces = ArtifactRules.pieces(text, links: [try link(1, "list"), try link(0, "Plan", version: 3)])
        XCTAssertEqual(pieces.count, 4)
        guard case .text(let before) = pieces[0].kind, case .artifact(let first, let block) = pieces[1].kind,
              case .text(let between) = pieces[2].kind, case .artifact(_, let second) = pieces[3].kind else {
            return XCTAssertTrue(false, "in another order")
        }
        XCTAssertEqual(before, "Here it is.\n")
        XCTAssertEqual(first.version, 3)
        XCTAssertEqual(block.content, "# Plan")
        XCTAssertEqual(between, "\nAnd a second.\n")
        XCTAssertEqual(second.content, "- a")
        XCTAssertEqual(Artifact(link: first, block: block).history, [ArtifactVersion(number: 3, content: "# Plan")])
    }

    func testANoteThatDoesNotAgreeLeavesTheTextAlone() throws {
        let text = "Artifact: Plan\n```md\n# Plan\n```"
        let whole = [ReplyPiece(id: 0, kind: .text(text))]
        XCTAssertEqual(ArtifactRules.pieces(text, links: []), whole)
        XCTAssertEqual(ArtifactRules.pieces(text, links: [try link(0, "Another")]), whole)
        XCTAssertEqual(ArtifactRules.pieces(text, links: [try link(7, "Plan")]), whole)
        XCTAssertEqual(ArtifactRules.pieces(text, links: [try link(0, "Plan", version: 0)]), whole)
        XCTAssertEqual(ArtifactRules.pieces(text, links: [try link(0, "Plan"), try link(0, "Plan")]).count, 1)
    }

    func testAReplyBringsItsNotes() throws {
        let json = """
        {"id": "a", "role": "assistant", "content": "x", "artifacts": [
          {"id": "0123456789abcdef", "version": 2, "title": "  Plan ", "kind": "weird", "language": "md", "at": 0},
          {"id": "../../settings", "version": 1, "title": "No", "kind": "text", "at": 1}, 5]}
        """
        let message = try JSON.decode(ChatMessage.self, from: Data(json.utf8))
        XCTAssertEqual(message.artifacts.map(\.title), ["Plan"])
        XCTAssertEqual(message.artifacts.map(\.kind), ["text"])
        let user = try JSON.decode(ChatMessage.self, from: Data(json.replacingOccurrences(of: "assistant", with: "user").utf8))
        XCTAssertTrue(user.artifacts.isEmpty)
    }

    func testVersionsComeInTheirOrder() throws {
        let json = """
        {"id": "0123456789abcdef", "title": "Plan", "kind": "markdown", "language": "md", "versions": 3, "history": [
          {"n": 3, "content": "c", "createdAt": "2026-12-25T10:00:00Z"}, {"n": 1, "content": "a"}, {"content": "?"}]}
        """
        let item = try JSON.decode(Artifact.self, from: Data(json.utf8))
        XCTAssertEqual(item.history.map(\.number), [1, 3])
        XCTAssertNotNil(item.history.last?.createdAt)
        let list = try JSON.decode(ArtifactList.self, from: Data("{\"artifacts\": [\(json), {\"id\": \"x\"}]}".utf8))
        XCTAssertEqual(list.artifacts.count, 1)
        XCTAssertEqual(ArtifactRules.detail(list.artifacts[0], day: "Today"), "Document \u{00B7} 3 versions \u{00B7} Today")
    }

    func testTheNameOfASharedFile() {
        XCTAssertEqual(ArtifactRules.fileName(title: "Budget: 2026/27", language: "md", kind: "markdown"), "Budget- 2026-27.md")
        XCTAssertEqual(ArtifactRules.fileName(title: "../../etc", language: "", kind: "text"), "-..-etc.txt")
        XCTAssertEqual(ArtifactRules.fileName(title: "snake.py", language: "python", kind: "code"), "snake.py")
        XCTAssertEqual(ArtifactRules.fileName(title: "\u{202E}", language: "html", kind: "html"), "Untitled.html")
        XCTAssertEqual(ArtifactRules.fileName(title: String(repeating: "a", count: 300), language: "json", kind: "code").count, 85)
    }

    func testOnlySafeIdsBecomeAddresses() {
        XCTAssertTrue(ArtifactRules.isId("0123456789abcdef"))
        for id in ["", "abc", "0123456789ABCDEF", "../0123456789ab", "0123456789abcdé", String(repeating: "a", count: 33)] {
            XCTAssertFalse(ArtifactRules.isId(id), id)
        }
    }
}
