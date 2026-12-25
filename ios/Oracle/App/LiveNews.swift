import Foundation

/// A part of the PC's status that only says that something changed. The version counts from 1 again
/// after every start of Oracle, so both numbers are compared.
struct ChangeMark: Decodable, Equatable {
    var version: Int?
    /// Of the reminders: how many came due that nobody closed yet.
    var unseen: Int?

    enum CodingKeys: String, CodingKey { case version, unseen }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        version = c.maybe(.version)
        unseen = c.maybe(.unseen)
    }
}

/// When what another device did is read again. Pure, so OracleTests can check it.
enum LiveNews {
    /// (The first status brings nothing new: the app loads its lists when it starts.)
    static func chatsChanged(from previous: OracleStatus?, to now: OracleStatus) -> Bool {
        previous != nil && now.chats != nil && previous?.chats != now.chats
    }

    /// `showing`: a reminder is on screen, so one that was closed elsewhere counts too.
    static func remindersChanged(from previous: OracleStatus?, to now: OracleStatus, showing: Bool) -> Bool {
        guard let mark = now.reminders, mark != previous?.reminders else { return false }
        return showing || (mark.unseen ?? 0) > 0
    }

    /// The chat list knows a later change of the open chat than the one on screen, and the chat
    /// wasn't loaded for that already.
    static func readAgain(listed: Date?, shown: Date?, caughtUp: Date?) -> Bool {
        guard let listed else { return false }
        return listed != shown && listed != caughtUp
    }
}
