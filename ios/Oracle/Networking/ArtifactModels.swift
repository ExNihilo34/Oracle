import Foundation

/// The PC's note on a reply: its document number `at` is kept as version `version` of `id`.
struct ArtifactLink: Decodable, Equatable {
    var id = ""
    var version = 0
    var title = ""
    var kind = "text"
    var language = ""
    var at = -1

    enum CodingKeys: String, CodingKey {
        case id, version, title, kind, language, at
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        version = c.value(.version, default: 0)
        title = ArtifactRules.cleanTitle(c.value(.title, default: ""))
        kind = ArtifactRules.knownKind(c.value(.kind, default: ""))
        language = c.value(.language, default: "")
        at = c.value(.at, default: -1)
    }

    var isUsable: Bool { ArtifactRules.isId(id) && version > 0 && at >= 0 }
}

/// One line of `GET /api/artifacts`.
struct ArtifactInfo: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var kind = "text"
    var language = ""
    var versions = 1
    var chatTitle = ""
    var updatedAt: Date?

    enum CodingKeys: String, CodingKey {
        case id, title, kind, language, versions, chatTitle, updatedAt
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        title = ArtifactRules.cleanTitle(c.value(.title, default: ""))
        kind = ArtifactRules.knownKind(c.value(.kind, default: ""))
        language = c.value(.language, default: "")
        versions = max(1, c.value(.versions, default: 1))
        chatTitle = c.value(.chatTitle, default: "")
        updatedAt = c.date(.updatedAt)
    }
}

struct ArtifactList: Decodable {
    var artifacts: [ArtifactInfo] = []

    enum CodingKeys: String, CodingKey {
        case artifacts
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        artifacts = (c.list(.artifacts) as [ArtifactInfo]).filter { ArtifactRules.isId($0.id) }
    }
}

struct ArtifactVersion: Decodable, Equatable, Identifiable {
    var number = 0
    var content = ""
    var createdAt: Date?

    var id: Int { number }

    enum CodingKeys: String, CodingKey {
        case number = "n"
        case content, createdAt
    }

    init(number: Int, content: String) {
        self.number = number
        self.content = content
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        number = c.value(.number, default: 0)
        content = c.value(.content, default: "")
        createdAt = c.date(.createdAt)
    }
}

/// `GET /api/artifacts/{id}`: a document with every version that is kept.
struct Artifact: Decodable, Equatable {
    var id = ""
    var title = ""
    var kind = "text"
    var language = ""
    var history: [ArtifactVersion] = []

    enum CodingKeys: String, CodingKey {
        case id, title, kind, language, history
    }

    /// What the reply itself says, when the PC no longer has the document.
    init(link: ArtifactLink, block: ArtifactBlock) {
        title = link.title
        kind = link.kind
        language = link.language
        history = [ArtifactVersion(number: link.version, content: block.content)]
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        title = ArtifactRules.cleanTitle(c.value(.title, default: ""))
        kind = ArtifactRules.knownKind(c.value(.kind, default: ""))
        language = c.value(.language, default: "")
        history = (c.list(.history) as [ArtifactVersion]).filter { $0.number > 0 }.sorted { $0.number < $1.number }
    }
}

/// Where a reply's text holds a document: from its title line up to the end of its code block.
struct ArtifactBlock: Equatable {
    let title: String
    let language: String
    let content: String
    /// The lines it takes, title line and closing fence included.
    let lines: Range<Int>
    let closed: Bool
}

/// A reply in the order it is shown: its text, and the cards of what it made.
struct ReplyPiece: Equatable, Identifiable {
    enum Kind: Equatable {
        case text(String)
        case artifact(ArtifactLink, ArtifactBlock)
    }

    let id: Int
    let kind: Kind
}

/// Documents, pages and programs a model wrote as something to keep. The rules are
/// oracle/artifacts.py's; tests/fixtures/artifact_cases.json holds the PC, its page, the Windows app
/// and this app to the same cases. Pure, so OracleTests can check them.
enum ArtifactRules {
    static let maxTitle = 120
    static let maxLanguage = 24

    static func isId(_ id: String) -> Bool {
        (8...32).contains(id.utf8.count) && id.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }

    static func knownKind(_ kind: String) -> String {
        ["html", "svg", "markdown", "code", "text"].contains(kind) ? kind : "text"
    }

    // MARK: Finding them

    private static let titleLine = try? NSRegularExpression(
        pattern: "^[ \\t]{0,3}(?:\\*\\*|__|#{1,6}[ \\t]+)?artifact[ \\t]*:[ \\t]*(\\S.*?)?[ \\t]*\\z",
        options: [.caseInsensitive, .dotMatchesLineSeparators])
    private static let fenceLine = try? NSRegularExpression(
        pattern: "^ {0,3}(`{3,}|~{3,})[ \\t]*([^\\s`]*)[^`]*\\z")

    private struct Fence {
        let mark: Unicode.Scalar
        let length: Int
        let language: String
    }

    /// The groups of a line that matches ("" for one that is not there), or nil.
    private static func groups(_ pattern: NSRegularExpression?, _ line: String) -> [String]? {
        let whole = NSRange(line.startIndex..., in: line)
        guard let found = pattern?.firstMatch(in: line, range: whole) else { return nil }
        return (1..<found.numberOfRanges).map { n in
            Range(found.range(at: n), in: line).map { String(line[$0]) } ?? ""
        }
    }

    private static func title(_ line: String) -> String? {
        guard line.utf8.count <= 8_000, line.range(of: "artifact", options: .caseInsensitive) != nil,
              let found = groups(titleLine, line) else { return nil }
        return cleanTitle(found[0])
    }

    private static func fence(_ line: String) -> Fence? {
        // (A long line without a fence is not looked at letter by letter.)
        let start = line.utf8.drop { $0 == 32 }
        guard start.starts(with: "```".utf8) || start.starts(with: "~~~".utf8),
              let found = groups(fenceLine, line), let mark = found[0].unicodeScalars.first else { return nil }
        let language = String(String.UnicodeScalarView(found[1].lowercased().unicodeScalars.prefix(maxLanguage)))
        return Fence(mark: mark, length: found[0].unicodeScalars.count, language: language)
    }

    private static func closes(_ line: String, _ open: Fence) -> Bool {
        let indent = line.utf8.prefix { $0 == 32 }.count
        let text = line.trimmingCharacters(in: CharacterSet(charactersIn: " \t")).unicodeScalars
        return indent <= 3 && text.count >= open.length && text.allSatisfy { $0 == open.mark }
    }

    /// The last line of the block that opens at line `at`. A Markdown document may hold code blocks
    /// of its own: a fence with a language opens one, and the next bare fence closes that one.
    private static func blockEnd(_ lines: [String], at: Int, open: Fence) -> (last: Int, closed: Bool) {
        let nested = known(open.language) == "markdown"
        var inner: Fence? = nil
        for k in (at + 1)..<max(at + 1, lines.count) {
            if let within = inner {
                if closes(lines[k], within) { inner = nil }
                continue
            }
            if closes(lines[k], open) { return (k, true) }
            if nested, let other = fence(lines[k]), !other.language.isEmpty { inner = other }
        }
        return (lines.count - 1, false)
    }

    static func lines(_ text: String) -> [String] {
        text.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
    }

    static func parse(_ lines: [String]) -> [ArtifactBlock] {
        var found: [ArtifactBlock] = []
        var i = 0
        while i < lines.count {
            if let title = title(lines[i]) {
                var at = i + 1
                if at < lines.count, lines[at].utf8.allSatisfy({ $0 == 32 || $0 == 9 }) { at += 1 }
                if at < lines.count, let open = fence(lines[at]) {
                    let end = blockEnd(lines, at: at, open: open)
                    let stop = max(at + 1, end.closed ? end.last : end.last + 1)
                    found.append(ArtifactBlock(title: title, language: open.language,
                                               content: lines[(at + 1)..<stop].joined(separator: "\n"),
                                               lines: i..<(end.last + 1), closed: end.closed))
                    i = end.last + 1
                    continue
                }
            }
            // Nothing in an ordinary code block counts.
            if let open = fence(lines[i]) {
                i = blockEnd(lines, at: i, open: open).last
            }
            i += 1
        }
        return found
    }

    /// The reply cut into text and cards. The text here is the one the PC looked at; where a note
    /// doesn't agree with it, the code stays as it is: a card never stands for something else.
    static func pieces(_ text: String, links: [ArtifactLink]) -> [ReplyPiece] {
        guard !links.isEmpty else { return [ReplyPiece(id: 0, kind: .text(text))] }
        let all = lines(text)
        let blocks = parse(all)
        var out: [ReplyPiece] = []
        var from = 0
        func add(_ kind: ReplyPiece.Kind) {
            out.append(ReplyPiece(id: out.count, kind: kind))
        }
        func words(upTo end: Int) {
            let part = all[from..<end].joined(separator: "\n")
            if !part.allSatisfy(\.isWhitespace) { add(.text(part)) }
        }
        for link in links.sorted(by: { $0.at < $1.at }) {
            guard link.isUsable, link.at < blocks.count else { continue }
            let block = blocks[link.at]
            guard block.lines.lowerBound >= from, sameTitle(block.title, link.title) else { continue }
            words(upTo: block.lines.lowerBound)
            add(.artifact(link, block))
            from = block.lines.upperBound
        }
        words(upTo: all.count)
        return out
    }

    // MARK: Names

    private static func oneLine(_ text: String) -> String {
        text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }

    static func cleanTitle(_ raw: String) -> String {
        var text = oneLine(raw).trimmingCharacters(in: CharacterSet(charactersIn: "*`\"\u{201C}\u{201D}' \t"))
        if text.count > 4, text.hasPrefix("__"), text.hasSuffix("__") {
            text = String(text.dropFirst(2).dropLast(2)).trimmingCharacters(in: .whitespaces)
        }
        let kept = text.unicodeScalars.filter { scalar in
            switch scalar.properties.generalCategory {
            case .control, .format, .surrogate, .privateUse, .unassigned: return false
            default: return true
            }
        }
        let title = String(String.UnicodeScalarView(kept.prefix(maxTitle))).trimmingCharacters(in: .whitespaces)
        return title.isEmpty ? "Untitled" : title
    }

    /// Letter case and spacing make no other document of it.
    static func sameTitle(_ a: String, _ b: String) -> Bool {
        func plain(_ text: String) -> String { oneLine(text.precomposedStringWithCompatibilityMapping).lowercased() }
        return plain(a) == plain(b)
    }

    private static func known(_ language: String) -> String {
        switch language {
        case "html", "htm", "xhtml": return "html"
        case "svg": return "svg"
        case "markdown", "md", "mdx": return "markdown"
        case "", "text", "txt", "plain", "plaintext": return "text"
        default: return ""
        }
    }

    static func kind(language: String, content: String) -> String {
        let kind = known(language)
        if ["html", "svg", "markdown"].contains(kind) { return kind }
        if kind == "text" || language == "xml" {
            let head = String(content.prefix(400)).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            if head.hasPrefix("<!doctype html") || head.hasPrefix("<html") { return "html" }
            if head.hasPrefix("<svg") || (head.hasPrefix("<?xml") && head.contains("<svg")) { return "svg" }
        }
        return kind.isEmpty ? "code" : kind
    }

    static func words(kind: String, language: String) -> String {
        switch kind {
        case "html": return "Page"
        case "svg": return "Drawing"
        case "markdown": return "Document"
        case "text": return "Text"
        default: return language.isEmpty ? "Code" : language.prefix(1).uppercased() + language.dropFirst()
        }
    }

    static func symbol(kind: String) -> String {
        switch kind {
        case "html": return "globe"
        case "svg": return "photo"
        case "code": return "chevron.left.forwardslash.chevron.right"
        default: return "doc.text"
        }
    }

    private static let endings: [String: String] = [
        "mdx": "mdx", "python": "py", "py": "py", "javascript": "js", "js": "js", "jsx": "jsx", "typescript": "ts",
        "ts": "ts", "tsx": "tsx", "json": "json", "css": "css", "scss": "scss", "bash": "sh", "sh": "sh", "shell": "sh",
        "zsh": "sh", "powershell": "ps1", "ps1": "ps1", "pwsh": "ps1", "batch": "bat", "bat": "bat", "cmd": "bat",
        "c": "c", "cpp": "cpp", "c++": "cpp", "csharp": "cs", "cs": "cs", "java": "java", "kotlin": "kt",
        "swift": "swift", "go": "go", "rust": "rs", "rs": "rs", "ruby": "rb", "rb": "rb", "php": "php", "sql": "sql",
        "yaml": "yaml", "yml": "yaml", "toml": "toml", "ini": "ini", "csv": "csv", "tsv": "tsv", "xml": "xml",
        "latex": "tex", "tex": "tex", "r": "r", "lua": "lua", "perl": "pl", "dart": "dart", "mermaid": "mmd",
        "diff": "diff",
    ]

    /// The name of the file that is shared: one every system takes.
    static func fileName(title: String, language: String, kind: String) -> String {
        let ending: String
        switch kind {
        case "html", "svg": ending = kind
        case "markdown": ending = "md"
        default: ending = endings[language] ?? "txt"
        }
        let safe = cleanTitle(title).unicodeScalars.map { "<>:\"/\\|?*".unicodeScalars.contains($0) ? "-" : Character($0) }
        let edges = CharacterSet(charactersIn: " .")
        var name = String(oneLine(String(safe)).trimmingCharacters(in: edges).prefix(80)).trimmingCharacters(in: edges)
        if name.isEmpty { name = "artifact" }
        return name.lowercased().hasSuffix("." + ending) ? name : name + "." + ending
    }

    // MARK: Words

    static let gone = "The PC no longer has this document. This is its text from the reply."
    static let pageHelp = "This is the code of the page. Share it to open it in another app."
    static let drawingHelp = "This is the code of the drawing. Share it to open it in another app."
    static let listEmpty = "Nothing yet. Ask Oracle for a document, a page or a program."
    static let deleteHelp = "All its versions will be deleted on every device. The text stays in the chat."

    static func detail(_ info: ArtifactInfo, day: String) -> String {
        [words(kind: info.kind, language: info.language), info.versions > 1 ? "\(info.versions) versions" : "", day]
            .filter { !$0.isEmpty }.joined(separator: " \u{00B7} ")
    }
}
