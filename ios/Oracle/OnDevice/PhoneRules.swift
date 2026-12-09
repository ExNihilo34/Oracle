import Foundation

/// The rules of Oracle's on-phone brain (offline mode): which models it offers, how a chat
/// becomes a prompt, how a reply's thinking is told apart from its answer, and when the app
/// answers on the iPhone instead of the PC. Pure, so OracleTests can check every rule.
enum PhoneRules {
    // MARK: Models

    /// How a model wants its conversation written out.
    enum PromptFormat: String, Sendable {
        /// `<|im_start|>role … <|im_end|>`, with an empty `<think>` block to answer at once
        /// (the Qwen family).
        case chatml
    }

    /// A model this iPhone can download and run.
    struct CatalogModel: Identifiable, Equatable, Sendable {
        let id: String
        let name: String
        /// One plain sentence for the list.
        let detail: String
        let file: String
        let url: URL
        /// The file's size in bytes (Hugging Face, December 2026).
        let bytes: Int64
        /// How much of the conversation it keeps in mind, in tokens.
        let contextTokens: Int32
        let format: PromptFormat
        let recommended: Bool
    }

    /// The models offered, best first. Chosen for an iPhone with 8 GB of memory (iPhone 15 Pro
    /// and newer): an app may use only part of that, so 4 billion parameters at 4-bit is the
    /// largest that leaves room for the conversation and the rest of the phone.
    static let catalog: [CatalogModel] = [
        CatalogModel(
            id: "qwen3.5-4b-q4km",
            name: "Qwen 3.5 4B",
            detail: "The smartest model that fits an iPhone. Best for most questions.",
            file: "Qwen3.5-4B-Q4_K_M.gguf",
            url: URL(string: "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/main/Qwen3.5-4B-Q4_K_M.gguf")!,
            bytes: 2_740_937_888,
            contextTokens: 8192,
            format: .chatml,
            recommended: true
        ),
        CatalogModel(
            id: "qwen3.5-2b-q4km",
            name: "Qwen 3.5 2B",
            detail: "About twice as fast and half the size, but a little less smart.",
            file: "Qwen3.5-2B-Q4_K_M.gguf",
            url: URL(string: "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/main/Qwen3.5-2B-Q4_K_M.gguf")!,
            bytes: 1_280_835_840,
            contextTokens: 8192,
            format: .chatml,
            recommended: false
        ),
        CatalogModel(
            id: "qwen3.5-0.8b-q8",
            name: "Qwen 3.5 0.8B",
            detail: "Tiny and very fast. Fine for simple questions and short drafts.",
            file: "Qwen3.5-0.8B-Q8_0.gguf",
            url: URL(string: "https://huggingface.co/unsloth/Qwen3.5-0.8B-GGUF/resolve/main/Qwen3.5-0.8B-Q8_0.gguf")!,
            bytes: 811_843_840,
            contextTokens: 8192,
            format: .chatml,
            recommended: false
        ),
    ]

    static func model(_ id: String) -> CatalogModel? {
        catalog.first { $0.id == id }
    }

    static var recommended: CatalogModel {
        catalog.first(where: { $0.recommended }) ?? catalog[0]
    }

    // MARK: Fit for this iPhone

    /// How well a model suits an iPhone's memory.
    enum Fit: Equatable {
        /// Runs comfortably.
        case good
        /// May load, but long chats or other open apps can make iOS close Oracle.
        case tight
        /// Won't load on this iPhone.
        case tooBig

        var label: String {
            switch self {
            case .good: return "Runs well on this iPhone"
            case .tight: return "Tight fit on this iPhone"
            case .tooBig: return "Too big for this iPhone"
            }
        }
    }

    /// iOS lets one app use roughly half of an iPhone's memory.
    static func usableMemory(physical: UInt64) -> Int64 {
        Int64(physical / 2)
    }

    static func fit(_ model: CatalogModel, physicalMemory: UInt64) -> Fit {
        let usable = usableMemory(physical: physicalMemory)
        let needed = model.bytes + memoryHeadroom
        if needed <= usable { return .good }
        if Double(needed) <= Double(usable) * 1.2 { return .tight }
        return .tooBig
    }

    /// The best model that runs well on this iPhone (the smallest one if none does).
    static func recommended(physicalMemory: UInt64) -> CatalogModel {
        catalog.first { fit($0, physicalMemory: physicalMemory) == .good } ?? catalog.last!
    }

    /// "8 GB" for an iPhone's memory (8,589,934,592 bytes is sold as 8 GB).
    static func memoryText(_ physical: UInt64) -> String {
        let gigabytes = Double(physical) / 1_073_741_824
        return "\(Int(gigabytes.rounded())) GB"
    }

    /// The model the phone answers with: the chosen one when it is downloaded, else the best
    /// downloaded one, else none.
    static func activeModel(chosen: String, installed: Set<String>) -> CatalogModel? {
        if let model = model(chosen), installed.contains(model.id) {
            return model
        }
        return catalog.first { installed.contains($0.id) }
    }

    /// Memory the phone needs on top of the model file: the conversation's working memory and
    /// the graphics chip's scratch space.
    static let memoryHeadroom: Int64 = 700_000_000

    /// Whether a model fits in the memory iOS still gives this app. 0 means "not known" (the
    /// Simulator), which is never a reason to refuse.
    static func fitsInMemory(modelBytes: Int64, available: Int64) -> Bool {
        available <= 0 || available >= modelBytes + memoryHeadroom
    }

    /// Whether a download fits on the phone, leaving 1 GB free for everything else.
    static func fitsOnDisk(modelBytes: Int64, free: Int64) -> Bool {
        free <= 0 || free >= modelBytes + 1_000_000_000
    }

    /// A downloaded file is a whole model: it starts with "GGUF" and is about the size the
    /// catalog says (a file that was updated online may differ a little).
    static func looksComplete(header: Data, size: Int64, expected: Int64) -> Bool {
        guard header.count >= 4, Array(header.prefix(4)) == Array("GGUF".utf8) else { return false }
        return Double(size) >= Double(expected) * 0.9
    }

    // MARK: Which brain answers

    /// Who answers new messages: "automatic" uses the PC while it can be reached and the iPhone
    /// when it can't; "phone" always uses the iPhone; "pc" never uses the iPhone by itself.
    enum Mode: String, CaseIterable, Identifiable, Sendable {
        case automatic
        case phone
        case pc

        var id: String { rawValue }

        var title: String {
            switch self {
            case .automatic: return "Automatic"
            case .phone: return "Always this iPhone"
            case .pc: return "Only my PC"
            }
        }

        var detail: String {
            switch self {
            case .automatic: return "Your PC answers when the iPhone can reach it. When it can't, Oracle answers on this iPhone."
            case .phone: return "Every new chat runs on this iPhone, even when your PC is reachable."
            case .pc: return "Oracle never switches by itself. You can still open a chat on this iPhone from the chat list."
            }
        }
    }

    /// How long the PC must be out of reach before Oracle answers on the iPhone (a short blip,
    /// such as switching from Wi-Fi to mobile data, shouldn't switch).
    static let switchAfter: TimeInterval = 6

    /// Whether a new chat should run on the iPhone now.
    static func usePhone(mode: Mode, pcOutFor: TimeInterval?, hasModel: Bool) -> Bool {
        guard hasModel else { return false }
        switch mode {
        case .phone:
            return true
        case .pc:
            return false
        case .automatic:
            guard let pcOutFor else { return false }
            return pcOutFor >= switchAfter
        }
    }

    // MARK: Prompts

    struct Turn: Equatable, Sendable {
        enum Role: String, Sendable {
            case user
            case assistant
        }

        let role: Role
        let text: String
    }

    /// What Oracle is told before every chat on the iPhone.
    static func systemPrompt(now: Date = Date(), name: String = "") -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "EEEE, MMMM d, yyyy"
        var lines = [
            "You are Oracle, a helpful, honest assistant.",
            "Right now you are running entirely on the user's iPhone, offline, as a small model. You can't search the web, open links or see files.",
            "Answer clearly and briefly unless asked for detail. Use Markdown when it helps.",
            "If a question needs current information or is beyond what you can do well, say so plainly.",
            "Today is \(formatter.string(from: now)).",
        ]
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty {
            lines.append("The user's name is \(trimmed).")
        }
        return lines.joined(separator: "\n")
    }

    /// The whole prompt, ending where the model writes its reply. With `think` off an empty
    /// thinking block is written for the model, so it answers at once.
    static func prompt(format: PromptFormat, system: String, turns: [Turn], think: Bool) -> String {
        switch format {
        case .chatml:
            var text = "<|im_start|>system\n\(system)<|im_end|>\n"
            for turn in turns {
                text += "<|im_start|>\(turn.role.rawValue)\n\(turn.text)<|im_end|>\n"
            }
            text += "<|im_start|>assistant\n"
            text += think ? "<think>\n" : "<think>\n\n</think>\n\n"
            return text
        }
    }

    /// The newest turns that fit in `budget` tokens (oldest dropped first). The last turn (the
    /// message being answered) always stays; nil when even it doesn't fit.
    static func fit(_ turns: [Turn], budget: Int, count: ([Turn]) -> Int) -> [Turn]? {
        var kept = turns
        while count(kept) > budget {
            if kept.count <= 1 { return nil }
            kept.removeFirst()
            // A conversation starts with the user: drop an assistant turn left at the front.
            while kept.count > 1 && kept.first?.role == .assistant {
                kept.removeFirst()
            }
        }
        return kept
    }

    // MARK: Replies

    /// A reply split into its thinking and its answer.
    struct Split: Equatable {
        var reasoning = ""
        var answer = ""
        /// Still thinking: the closing tag hasn't come yet.
        var thinking = false
    }

    /// Splits what the model has written so far. `startsThinking`: the prompt already opened the
    /// thinking block (think on). A model may also open one by itself.
    static func split(_ raw: String, startsThinking: Bool) -> Split {
        let open = "<think>"
        let close = "</think>"
        var text = raw
        if startsThinking {
            text = open + text
        }
        let lead = text.drop(while: { $0.isWhitespace })
        guard lead.hasPrefix(open) else {
            // Not thinking, but hide an opening tag that is still arriving.
            if open.hasPrefix(String(lead)) && !lead.isEmpty {
                return Split()
            }
            return Split(answer: text.trimmingLeadingWhitespace())
        }
        let body = lead.dropFirst(open.count)
        if let end = body.range(of: close) {
            let reasoning = String(body[..<end.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
            let answer = String(body[end.upperBound...]).trimmingLeadingWhitespace()
            return Split(reasoning: reasoning, answer: answer, thinking: false)
        }
        var reasoning = String(body)
        // Hide the part of "</think>" that has arrived so far.
        for length in stride(from: close.count - 1, through: 1, by: -1) where reasoning.hasSuffix(String(close.prefix(length))) {
            reasoning.removeLast(length)
            break
        }
        return Split(reasoning: reasoning.trimmingCharacters(in: .whitespacesAndNewlines), answer: "", thinking: true)
    }

    /// A short chat title from the first message.
    static func title(from message: String) -> String {
        let line = message
            .split(whereSeparator: \.isNewline)
            .first
            .map(String.init)?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        guard !line.isEmpty else { return "New chat" }
        if line.count <= 48 { return line }
        let cut = line.prefix(48)
        if let space = cut.lastIndex(of: " "), cut.distance(from: cut.startIndex, to: space) > 24 {
            return String(cut[..<space]) + "…"
        }
        return String(cut) + "…"
    }

    /// "18.4 tokens/s" (shown under a finished reply).
    static func speed(tokens: Int, seconds: Double) -> String {
        guard tokens > 0, seconds > 0 else { return "" }
        let rate = Double(tokens) / seconds
        return String(format: "%.1f tokens/s", rate)
    }

    // MARK: Words

    enum Words {
        static let place = "On this iPhone"
        static let pcOut = "Your PC is out of reach. Oracle is answering on this iPhone."
        static let pcBack = "Your PC is back."
        static let pcBackOffer = "Your PC is back. New chats use it again."
        static let noModel = "To keep chatting when your PC is out of reach, download a model to this iPhone."
        static let background = "Stopped: iPhones don't let apps use the graphics chip in the background."
        static let cutShort = "The reply reached the end of what this model can keep in mind."
        static let tooLong = "This message is too long for the model on this iPhone. Try a shorter one."

        static func notEnoughMemory(_ name: String) -> String {
            "This iPhone doesn't have enough free memory for \(name) right now. Close a few apps and try again, or use a smaller model."
        }

        static func notEnoughSpace(_ size: String) -> String {
            "Not enough free space. This model needs \(size) plus some room to spare."
        }

        static func loading(_ name: String) -> String {
            "Loading \(name)…"
        }
    }
}

extension String {
    func trimmingLeadingWhitespace() -> String {
        String(drop(while: { $0.isWhitespace }))
    }
}

extension Substring {
    func trimmingLeadingWhitespace() -> String {
        String(drop(while: { $0.isWhitespace }))
    }
}

/// Turns the bytes of a reply into text as they arrive. A character can be split across two
/// pieces (an emoji, an accented letter): the bytes of an unfinished character wait for the rest.
struct UTF8Assembler {
    private var pending: [UInt8] = []

    /// Adds bytes and returns the text that is now complete.
    mutating func add(_ bytes: [UInt8]) -> String {
        pending += bytes
        let cut = UTF8Assembler.completeLength(pending)
        guard cut > 0 else { return "" }
        let text = String(decoding: pending[..<cut], as: UTF8.self)
        pending.removeFirst(cut)
        return text
    }

    /// The bytes still waiting (shown as they are at the end of a reply).
    mutating func flush() -> String {
        defer { pending = [] }
        return String(decoding: pending, as: UTF8.self)
    }

    /// How many leading bytes form whole characters: an unfinished character at the end waits.
    static func completeLength(_ bytes: [UInt8]) -> Int {
        let count = bytes.count
        var index = count - 1
        var back = 0
        // Walk back over continuation bytes (10xxxxxx) to the start of the last character.
        while index >= 0 && back < 4 && bytes[index] & 0xC0 == 0x80 {
            index -= 1
            back += 1
        }
        guard index >= 0 else { return count }
        let lead = bytes[index]
        let needed: Int
        if lead & 0x80 == 0 {
            needed = 1
        } else if lead & 0xE0 == 0xC0 {
            needed = 2
        } else if lead & 0xF0 == 0xE0 {
            needed = 3
        } else if lead & 0xF8 == 0xF0 {
            needed = 4
        } else {
            return count
        }
        let have = count - index
        return have < needed ? index : count
    }
}
