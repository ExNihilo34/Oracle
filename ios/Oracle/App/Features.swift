import Foundation

/// What this PC's Oracle can do, from `Status.features` (docs/API.md). The gate for everything
/// added in Oracle 2.0: an Oracle 1.0.x PC sends no `features`, and the app then looks and works as
/// it did. Never compare version numbers. Pure, so OracleTests can check the gates.
enum Features {
    static let tools = "tools"
    static let projects = "projects"
    static let screen = "screen"
    static let effort = "effort"
    static let queue = "queue"
    static let voice = "voice"
    /// Voice conversations and Oracle's voice (Oracle 2.2).
    static let talk = "talk"
    /// Message actions: edit and send again, versions, thumbs up or down, delete (Oracle 2.2).
    static let messages = "messages"
    /// The Council: several models work on a reply together (Oracle 2.3).
    static let council = "council"
    /// The Context button: the context size of the current model (Oracle 2.4).
    static let context = "context"
    /// Ask or Auto for what a reply asks before it does (Oracle 3.7).
    static let approvals = "approvals"
    /// What Oracle remembers (2.1), the lessons it wrote for itself (2.7), and its own tools, which
    /// include reminders (2.6).
    static let memory = "memory"
    static let lessons = "lessons"
    static let ownTools = "ownTools"
    /// Documents, pages and programs a reply wrote as something to keep (2.1).
    static let artifacts = "artifacts"

    static func has(_ feature: String, in status: OracleStatus?) -> Bool {
        status?.features.contains(feature) ?? false
    }

    /// Oracle is controlling the PC right now (the banner with Stop shows, sending waits). Only
    /// on a PC that lists "screen".
    static func screenRunning(_ status: OracleStatus?) -> Bool {
        has(screen, in: status) && status?.screen?.active == true
    }
}
