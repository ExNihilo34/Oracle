import Foundation

/// Ask or Auto (Oracle 3.7): who answers when a reply asks before a folder change or a program.
/// The rules and the decision are the PC's (oracle/autopilot.py); the app shows the mode and
/// changes it. The web app and the Windows app have the same words (approvals.js, AutoMode.cs).
enum AutoMode {
    static let row = "Auto"
    static let help = "Low-risk actions without asking"
    static let title = "Turn on Auto?"
    static let message = "Oracle will make small changes in folders you shared and run plain calculations without asking first. "
        + "It still asks before it deletes, sends or runs anything else, and about anything that looks like trading or money. "
        + "Auto can misjudge an action. You can undo folder changes for 7 days. This applies to all your devices."
    static let confirm = "Turn on Auto"
    static let turnOff = "Auto is on. Turn off"
    static let allowed = "Allowed by Auto"

    /// Whether this PC has the mode at all (an older Oracle always asks).
    static func shown(_ status: OracleStatus?) -> Bool {
        Features.has(Features.approvals, in: status)
    }

    static func isOn(_ status: OracleStatus?) -> Bool {
        shown(status) && status?.approvals?.mode == "auto"
    }

    /// Why Auto left a waiting question to the person, or "".
    static func asking(_ step: ToolStep) -> String {
        let why = step.autoWhy.trimmingCharacters(in: .whitespacesAndNewlines)
        return why.isEmpty || step.status != "waiting" ? "" : "Auto is asking because \(why)."
    }
}
