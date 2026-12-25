import Foundation

/// The line that shows Oracle is working before the answer starts (Oracle 3.7): a small ring that
/// blinks, a word that changes every few seconds and is written letter by letter, and how long it
/// has been. The web app and the Windows app have the same words, times and order
/// (oracle/web/assets/ui/thinkingline.js, desktop .../windows/src/ThinkingLine.cs): a reply that is
/// open on two devices says the same thing on both. Change all three together.
///
/// The words are only a sign of life. They never say what the model thinks. Pure functions
/// (ThinkingLineTests); `ThinkingReadout` draws them.
enum ThinkingLine {
    static let words = ["Thinking", "Pondering", "Reasoning", "Considering", "Working it out", "Connecting the dots",
                        "Weighing it up", "Looking closer", "Piecing it together", "Following the thread", "Sifting", "Decoding"]
    /// How long a word stays, the pause between two letters of a new word, and when the time shows
    /// (a quick reply shows none), in milliseconds.
    static let wordMs = 4000.0
    static let letterMs = 35.0
    static let timeAfterMs = 3000.0
    static let longest: TimeInterval = 24 * 3600

    /// Where a reply's words start: the same on every device, from the reply's id.
    static func seed(_ id: String) -> Int {
        id.unicodeScalars.reduce(0) { ($0 + Int($1.value)) % 9973 }
    }

    /// The word after `ms` of work: "Thinking" first, then the others in an order of the reply's own.
    static func word(seed: Int, ms: Double) -> String {
        let n = Int((max(0, ms) / wordMs).rounded(.down))
        return n == 0 ? words[0] : words[1 + (seed + (n - 1) * 5) % (words.count - 1)]
    }

    /// What is on screen of it: a new word is written letter by letter. `still`: no movement wanted.
    static func shown(seed: Int, ms: Double, still: Bool = false) -> String {
        if still { return words[0] + "…" }
        let whole = word(seed: seed, ms: ms) + "…"
        if ms < wordMs { return whole }
        let letters = Int((ms.truncatingRemainder(dividingBy: wordMs) / letterMs).rounded(.down)) + 1
        return String(whole.prefix(letters))
    }

    /// "12 s", "1 m 5 s", "1 h 2 m"; "" for the first seconds.
    static func time(ms: Double) -> String {
        guard ms >= timeAfterMs else { return "" }
        let s = Int(ms / 1000)
        if s < 60 { return "\(s) s" }
        if s < 3600 { return "\(s / 60) m \(s % 60) s" }
        return "\(s / 3600) h \(s % 3600 / 60) m"
    }

    /// When the work began: when the reply was made on the machine that writes it, so a second
    /// device counts from the same moment. A clock that is off (a time to come, or a day ago) is
    /// not used: then it counts from `now`, when this device first saw the reply.
    static func start(created: Date?, now: Date) -> Date {
        guard let created, created <= now, now.timeIntervalSince(created) < longest else { return now }
        return created
    }
}
