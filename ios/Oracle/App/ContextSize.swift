import Foundation

/// The context size of the current model: how much of the chat it can see at once (docs/API.md,
/// "Context size"). Same rules and words as ui/context.js on the PC and ContextSize.kt. The size
/// belongs to the model: POST /api/models/context {id, contextSize} (0 Auto, -1 Max). Pure, so
/// OracleTests can check it.
enum ContextSize {
    static let title = "Context size"
    static let auto = 0
    static let max = -1
    static let footnote = "How much of the chat the model can see at once, for this model in every chat. Bigger uses more memory. Changing it reloads the model."
    static let sizes = [8192, 16384, 32768, 65536, 131072, 262144]

    struct Row: Equatable {
        let value: Int
        let label: String
        let help: String
    }

    /// 16384 -> "16K", 1048576 -> "1M", 0 -> "".
    static func short(_ tokens: Int?) -> String {
        let n = tokens ?? 0
        if n <= 0 { return "" }
        if n >= 1_048_576 && n % 1_048_576 == 0 { return "\(n / 1_048_576)M" }
        if n >= 1024 { return "\(Int((Double(n) / 1024).rounded()))K" }
        return String(n)
    }

    /// The chosen value: Auto for anything that isn't Max or a size.
    static func setting(_ raw: Int?) -> Int {
        guard let raw, raw == max || raw > 0 else { return auto }
        return raw
    }

    static func label(_ value: Int, max top: Int = 0) -> String {
        if value == max { return top > 0 ? "Max (\(short(top)))" : "Max" }
        return value > 0 ? short(value) : "Auto"
    }

    /// What the button shows: the real size when the model is loaded, else the choice.
    static func buttonLabel(setting: Int, max top: Int, live: Int?) -> String {
        let now = short(live)
        if !now.isEmpty { return now }
        if setting == max && top > 0 { return short(top) }
        return label(setting)
    }

    private static func help(_ n: Int) -> String {
        if n <= 8192 { return "Least memory, short chats" }
        if n <= 16384 { return "Everyday chats" }
        if n <= 32768 { return "Long chats, web search, files" }
        if n <= 65536 { return "Long documents, more memory" }
        return "Very long, lots of memory"
    }

    /// Auto, the sizes below the model's maximum (all when it isn't known), the current choice, Max.
    static func rows(setting: Int, max top: Int) -> [Row] {
        var list = sizes.filter { top <= 0 || $0 < top }
        if setting > 0 && !list.contains(setting) && (top <= 0 || setting < top) {
            list.append(setting)
            list.sort()
        }
        return [Row(value: auto, label: "Auto", help: "Fits this computer")]
            + list.map { Row(value: $0, label: short($0), help: help($0)) }
            + [Row(value: max, label: label(max, max: top), help: "The most this model takes")]
    }

    /// The ticked row: an exact size at the model's maximum ticks Max.
    static func checked(setting: Int, max top: Int) -> Int {
        if setting > 0 && top > 0 && setting >= top { return max }
        return self.setting(setting)
    }

    static func changed(_ value: Int, max top: Int, modelName: String, loaded: Bool, notice: String) -> String {
        if !notice.isEmpty { return notice }
        let name = modelName.isEmpty ? "the model" : modelName
        if loaded { return "Reloading \(name) with a context size of \(label(value, max: top))…" }
        return "Context size \(label(value, max: top)). It applies when \(name) loads."
    }
}
