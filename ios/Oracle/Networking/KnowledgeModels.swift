import Foundation

// What Oracle remembers, has learned and will remind of (docs/API.md "Memory", "Lessons",
// "Reminders"). As in Models.swift, a damaged entry is left out and never costs the rest.

/// A note in the list: one subject, without its text.
struct MemoryNoteInfo: Decodable, Equatable, Identifiable {
    var id = ""
    var name = ""
    var facts = 0

    enum CodingKeys: String, CodingKey { case id, name, facts }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        name = c.value(.name, default: "")
        facts = Swift.max(0, c.value(.facts, default: 0))
    }

    var displayName: String { name.isEmpty ? id : name }
}

/// GET /api/memory.
struct MemoryState: Decodable, Equatable {
    var enabled = true
    var notes: [MemoryNoteInfo] = []

    enum CodingKeys: String, CodingKey { case enabled, notes }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        enabled = c.value(.enabled, default: true)
        let all: [MemoryNoteInfo] = c.list(.notes)
        notes = all.filter { KnowledgeRules.isNoteId($0.id) }
    }
}

/// A note with its text. It is edited and saved again, so a text that can't be read is an error
/// here, not an empty note.
struct MemoryNote: Decodable, Equatable {
    var id: String
    var name: String
    var text: String

    enum CodingKeys: String, CodingKey { case id, name, text }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        name = c.value(.name, default: "")
        text = try c.decode(String.self, forKey: .text)
    }
}

/// A rule Oracle wrote for itself, or the person wrote for it.
struct OracleLesson: Decodable, Equatable, Identifiable {
    var id = ""
    var text = ""
    /// "on" | "off" (paused) | "proposed" (it waits for the person).
    var status = ""
    var by = ""

    enum CodingKeys: String, CodingKey { case id, text, status, by }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        text = c.value(.text, default: "")
        status = c.value(.status, default: "")
        by = c.value(.by, default: "")
    }
}

/// GET /api/lessons.
struct LessonsState: Decodable, Equatable {
    var mode = "auto"
    var lessons: [OracleLesson] = []

    enum CodingKeys: String, CodingKey { case mode, lessons }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        mode = c.value(.mode, default: "auto")
        let all: [OracleLesson] = c.list(.lessons)
        lessons = KnowledgeRules.inOrder(all)
    }
}

/// A reminder that waits, or was shown in the last week.
struct OracleReminder: Decodable, Equatable, Identifiable {
    var id = ""
    var message = ""
    var at: Date?
    var chatId = ""
    var chatTitle = ""
    var late = false
    /// Closed on one of the devices: no other shows it again.
    var seen = false

    enum CodingKeys: String, CodingKey { case id, message, at, chatId, chatTitle, late, seen }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        message = c.value(.message, default: "")
        at = c.date(.at)
        chatId = c.value(.chatId, default: "")
        chatTitle = c.value(.chatTitle, default: "")
        late = c.value(.late, default: false)
        seen = c.value(.seen, default: false)
    }
}

/// GET /api/reminders.
struct RemindersState: Decodable, Equatable {
    var waiting: [OracleReminder] = []
    var shown: [OracleReminder] = []

    enum CodingKeys: String, CodingKey { case waiting, shown }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        waiting = RemindersState.usable(c.list(.waiting))
        shown = RemindersState.usable(c.list(.shown))
    }

    private static func usable(_ all: [OracleReminder]) -> [OracleReminder] {
        all.filter { KnowledgeRules.isShortId($0.id) && $0.at != nil && !$0.message.isEmpty }
    }
}

/// The same words and rules as in the web app (memorystate.js, lessonsstate.js) and on Windows
/// (Knowledge.cs). Pure, so OracleTests can check them.
enum KnowledgeRules {
    static let maxName = 60
    static let maxNote = 6000
    static let minLesson = 12
    static let maxLesson = 240

    static let memoryHelp = "What Oracle knows about you and how you like things, from all your chats. It reads this before it answers, whichever model is loaded."
    static let memoryEmpty = "Nothing is remembered yet. Oracle adds notes as you chat, and you can add your own."
    static let memoryOff = "Memory is switched off on your PC, so these notes are kept but not read."
    static let learningHelp = "When your PC is quiet, Oracle looks back at replies you rated, asked again or corrected, and writes short lessons for itself. Every reply then follows them."
    static let learningEmpty = "No lessons yet. Rate replies with the thumbs up or down under them, and Oracle learns from that the next time your PC is quiet."
    static let remindersHelp = "Oracle has to be running on your PC when a reminder is due. If it isn't, the reminder is shown as soon as Oracle starts."
    static let remindersEmpty = "No reminders are waiting. Ask in any chat, for example \u{201C}Remind me tomorrow at 9 to call the dentist.\u{201D}"
    static let changedElsewhere = "This note was changed meanwhile. Copy what you typed, then open it again."

    /// The reminders that came due and were not closed anywhere yet, the oldest first.
    /// (`shown` has the newest first.)
    static func due(_ shown: [OracleReminder]) -> [OracleReminder] {
        shown.filter { !$0.seen }.reversed()
    }

    /// These become part of an address, so nothing else is taken as an id.
    static func isNoteId(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 48 && !id.hasPrefix("-") && id.unicodeScalars.allSatisfy { noteScalars.contains($0) }
    }

    static func isShortId(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 32 && id.unicodeScalars.allSatisfy { hexScalars.contains($0) }
    }

    private static let noteScalars = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyz0123456789-")
    private static let hexScalars = CharacterSet(charactersIn: "0123456789abcdef")

    static func facts(_ count: Int) -> String {
        count > 1 ? "\(count) facts" : count == 1 ? "1 fact" : "Empty"
    }

    /// The line without the mark of a list in front of it.
    private static func bare(_ line: String) -> String {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        guard let first = trimmed.first, "-*\u{2022}".contains(first) else { return trimmed }
        let rest = trimmed.dropFirst()
        guard let next = rest.first, next == " " || next == "\t" else { return trimmed }
        return rest.trimmingCharacters(in: .whitespaces)
    }

    private static func lines(_ text: String) -> [String] {
        text.replacingOccurrences(of: "\r\n", with: "\n")
            .replacingOccurrences(of: "\r", with: "\n")
            .components(separatedBy: "\n")
    }

    /// A note is stored as lines that start with "- ". The editor shows one fact per line without it.
    static func shown(_ text: String) -> String {
        lines(text).map(bare).joined(separator: "\n").trimmingCharacters(in: .newlines)
    }

    static func stored(_ text: String) -> String {
        lines(text).map(bare).filter { !$0.isEmpty }.map { "- " + $0 }.joined(separator: "\n")
    }

    /// On one line, without spaces around it.
    static func oneLine(_ text: String) -> String {
        text.components(separatedBy: .whitespacesAndNewlines).filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// Why this can't be saved; nil when it can.
    static func noteProblem(name: String, text: String) -> String? {
        let name = oneLine(name)
        if name.isEmpty || name.count > maxName { return "Give the note a name of up to 60 characters." }
        if stored(text).count > maxNote { return "A note can be 6,000 characters at most." }
        return nil
    }

    static func lessonProblem(_ text: String) -> String? {
        let count = oneLine(text).count
        return count < minLesson || count > maxLesson ? "Write one rule of 12 to 240 characters." : nil
    }

    /// What waits for the person first, then what is followed, then what is paused.
    static func inOrder(_ lessons: [OracleLesson]) -> [OracleLesson] {
        let usable = lessons.filter { isShortId($0.id) && !$0.text.isEmpty }
        return ["proposed", "on", "off"].flatMap { status in usable.filter { $0.status == status } }
    }

    static func tag(_ lesson: OracleLesson) -> String {
        switch lesson.status {
        case "proposed": return "Suggested"
        case "off": return "Paused"
        default: return lesson.by == "you" ? "Written by you" : "Learned from your feedback"
        }
    }

    /// The button beside a lesson: its words and the status it sets.
    static func action(_ lesson: OracleLesson) -> (title: String, status: String) {
        switch lesson.status {
        case "proposed": return ("Keep", "on")
        case "off": return ("Resume", "on")
        default: return ("Pause", "off")
        }
    }
}
