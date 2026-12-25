import Foundation

/// Permissions (Oracle 3.7, three choices since 3.8): who answers when a reply asks before it does
/// something. "Ask": the person, every time. "Auto": Oracle goes ahead and asks only about the
/// actions with the highest risk. "Bypass": Oracle goes ahead with everything, except trading and
/// money and what is on the person's own list.
///
/// The rules and the decision are the PC's (oracle/autopilot.py, oracle/risks.py); the app shows the
/// mode and changes it. The web app and the Windows app have the same words (approvals.js, Permissions.cs).
enum Permissions {
    enum Mode: String, CaseIterable, Identifiable {
        case ask, auto, bypass

        var id: String { rawValue }

        var name: String {
            switch self {
            case .ask: return "Ask"
            case .auto: return "Auto"
            case .bypass: return "Bypass"
            }
        }

        var help: String {
            switch self {
            case .ask: return "Oracle asks before every change, program and command."
            case .auto: return "Asks only about the riskiest actions."
            case .bypass: return "Never asks, except about money and your list."
            }
        }

        /// The line under "Permissions" in the "+" sheet.
        var short: String {
            switch self {
            case .ask: return "Asks every time"
            case .auto: return "Asks about the riskiest only"
            case .bypass: return "Asks about money and your list"
            }
        }

        /// What choosing it means, shown before it is switched on ("" for Ask).
        var note: String {
            switch self {
            case .ask:
                return ""
            case .auto:
                return "Oracle goes ahead by itself. It asks only before it deletes for good, sends something out, touches passwords, "
                    + "changes the computer, stops a program, or does anything that looks like trading or money. It goes by rules and can misjudge an action. "
                    + "Changes in shared folders can be undone for 7 days. This applies to all your devices."
            case .bypass:
                return "Oracle does everything without asking. It can delete files for good, send emails and change the computer, "
                    + "and a web page or an email can mislead it into that. It still asks about trading and money, programs it can't look into, and your "
                    + "“Always ask about” list. This applies to all your devices until you turn it off."
            }
        }

        var confirm: String {
            switch self {
            case .ask: return "Save"
            case .auto: return "Turn on Auto"
            case .bypass: return "Bypass permissions"
            }
        }

        var turnOff: String { "\(name) is on. Turn off" }
    }

    static let title = "Permissions"
    static let list = "Always ask about"
    static let listHelp = "Programs, folders or words, with commas between. Holds in every mode."
    static let listExample = "For example: Broker bot, D:\\Ledger"
    static let listMax = 1000
    static let allowed = "Went ahead without asking"

    /// Whether this PC has the choice at all (an older Oracle always asks).
    static func shown(_ status: OracleStatus?) -> Bool {
        Features.has(Features.approvals, in: status)
    }

    /// The mode the PC says. Anything the app doesn't know counts as Ask.
    static func mode(_ status: OracleStatus?) -> Mode {
        guard shown(status), let approvals = status?.approvals else { return .ask }
        if approvals.bypass == true { return .bypass }
        return approvals.mode == "auto" ? .auto : .ask
    }

    /// Whether this PC has Bypass and the list (Oracle 3.8).
    static func hasBypass(_ status: OracleStatus?) -> Bool {
        shown(status) && status?.approvals?.bypass != nil
    }

    static func choices(_ status: OracleStatus?) -> [Mode] {
        hasBypass(status) ? Mode.allCases : [.ask, .auto]
    }

    /// What to send for this choice and this list: only what is different, or nil.
    static func change(to mode: Mode, list: String, from status: OracleStatus?) -> ApprovalsChange? {
        var change = ApprovalsChange()
        if mode != Permissions.mode(status) {
            change.mode = mode.rawValue
        }
        let words = String(list.trimmingCharacters(in: .whitespacesAndNewlines).prefix(listMax))
        if hasBypass(status) && words != (status?.approvals?.alwaysAsk ?? "") {
            change.alwaysAsk = words
        }
        return change == ApprovalsChange() ? nil : change
    }

    /// Why a waiting question was left to the person, or "".
    static func asking(_ step: ToolStep) -> String {
        let why = step.autoWhy.trimmingCharacters(in: .whitespacesAndNewlines)
        return why.isEmpty || step.status != "waiting" ? "" : "Oracle is asking because \(why)."
    }
}
