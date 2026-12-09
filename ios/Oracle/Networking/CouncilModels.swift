import Foundation

// The Council (Oracle 2.3, docs/API.md "The council"): what a reply written by a council carries
// (Message.council), the "council" and "councilText" stream events, and the council settings this
// app reads (the Council button's switch, the style of new chats, who sits in each style's seats).
// Decoded as tolerantly as Models.swift: server strings stay strings (never Swift enums), unknown
// values fall back, and a seat or turn that can't be read is left out instead of failing the reply.

/// One seat of a reply's council, as it sat for that reply (Message.council.seats).
struct CouncilSeat: Decodable, Equatable, Identifiable {
    /// 1-based, in the order of the lineup.
    var n = 0
    /// The seat's id in Settings → Council.
    var seatId = ""
    var name = ""
    /// analyst, creative, skeptic, expert, teacher, custom; builder, reviewer, optimizer;
    /// scientist, protector, intuitive.
    var role = ""
    /// The role in words ("Analyst", "Reviewer", "Scientist").
    var roleLabel = ""
    var modelId = ""
    var modelName = ""
    /// Why the seat sat this reply out ("" = it sat).
    var problem = ""
    /// The chat's model took this seat because its own model couldn't (Triumvirate, Magi).
    var standIn = false

    var id: Int { n }

    init(n: Int, name: String, role: String = "", roleLabel: String = "", modelId: String = "", modelName: String = "") {
        self.n = n
        self.name = name
        self.role = role
        self.roleLabel = roleLabel
        self.modelId = modelId
        self.modelName = modelName
    }

    enum CodingKeys: String, CodingKey {
        case n, name, role, roleLabel, modelId, modelName, problem, standIn
        case seatId = "id"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        guard let number: Int = c.maybe(.n), number >= 0 else {
            throw DecodingError.dataCorruptedError(forKey: .n, in: c, debugDescription: "A seat needs a number.")
        }
        n = number
        seatId = c.value(.seatId, default: "")
        name = c.value(.name, default: "")
        role = c.value(.role, default: "")
        roleLabel = c.value(.roleLabel, default: "")
        modelId = c.value(.modelId, default: "")
        modelName = c.value(.modelName, default: "")
        problem = c.value(.problem, default: "")
        standIn = c.value(.standIn, default: false)
    }

    /// The seat's model in words.
    var modelText: String { modelName.isEmpty ? modelId : modelName }
}

/// The chair's model, or the model of the final answer ({modelId, modelName}).
struct CouncilModelRef: Decodable, Equatable {
    var modelId = ""
    var modelName = ""

    init() {}

    enum CodingKeys: String, CodingKey { case modelId, modelName }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        modelId = c.value(.modelId, default: "")
        modelName = c.value(.modelName, default: "")
    }

    var displayName: String { modelName.isEmpty ? modelId : modelName }
}

/// One turn of a reply's council: one piece of work by one seat (an answer, a critique, a
/// contract, a review, a vote...). Its text grows while it is written ("councilText" events).
struct CouncilTurn: Decodable, Equatable, Identifiable {
    static let statuses: Set<String> = ["waiting", "running", "done", "error", "stopped", "skipped"]

    var id = ""
    /// draft, critique, revision, route, contract, build, review, fix, spot-check, optimize,
    /// delta-review, proposal, vote, amend.
    var kind = ""
    var round = 1
    /// waiting, running, done, error, stopped or skipped.
    var status = ""
    var text = ""
    /// The seat (1-based; 0 is the chair; nil: the council as a whole).
    var seat: Int?
    /// Why it didn't work, or why the seat sat out.
    var error = ""
    var ms: Int?
    var tokens: Int?
    /// The seat's model is thinking before it writes.
    var thinking = false
    /// The seat ran out of room part-way (what it wrote still counts).
    var cut = false
    /// A Magi vote: "approve" or "deny" ("" = none could be read).
    var vote = ""
    /// A Magi vote: routine, consequential or critical.
    var stakes = ""
    /// A Triumvirate review's count of findings (nil: no verdict Oracle could read, or no review).
    var verdict: ReviewVerdict?

    init(id: String, kind: String, status: String = "done", text: String = "", seat: Int? = nil, round: Int = 1) {
        self.id = id
        self.kind = kind
        self.status = status
        self.text = text
        self.seat = seat
        self.round = round
    }

    enum CodingKeys: String, CodingKey {
        case id, kind, round, status, text, seat, error, ms, tokens, thinking, cut, vote, stakes, verdict
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let id: String = c.value(.id, default: "")
        let kind: String = c.value(.kind, default: "")
        if id.isEmpty || kind.isEmpty {
            throw DecodingError.dataCorruptedError(forKey: .id, in: c, debugDescription: "A turn needs an id and a kind.")
        }
        self.id = id
        self.kind = kind
        round = max(1, c.value(.round, default: 1))
        status = c.value(.status, default: "")
        text = c.value(.text, default: "")
        seat = c.maybe(.seat)
        error = c.value(.error, default: "")
        ms = c.maybe(.ms)
        tokens = c.maybe(.tokens)
        thinking = c.value(.thinking, default: false)
        cut = c.value(.cut, default: false)
        vote = c.value(.vote, default: "")
        stakes = c.value(.stakes, default: "")
        verdict = c.maybe(.verdict)
    }

    /// The status as it is drawn: an unknown one counts as finished.
    var shownStatus: String { CouncilTurn.statuses.contains(status) ? status : "done" }

    /// Waiting for its turn, or being written.
    var isActive: Bool { status == "waiting" || status == "running" }
}

/// What a Triumvirate review found, by weight (a turn's "verdict": its VERDICT line, read).
struct ReviewVerdict: Decodable, Equatable {
    var blockers = 0
    var majors = 0
    var minors = 0

    init(blockers: Int = 0, majors: Int = 0, minors: Int = 0) {
        self.blockers = blockers
        self.majors = majors
        self.minors = minors
    }

    enum CodingKeys: String, CodingKey { case blockers, majors, minors }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        blockers = max(0, c.value(.blockers, default: 0))
        majors = max(0, c.value(.majors, default: 0))
        minors = max(0, c.value(.minors, default: 0))
    }
}

/// One count of the Magi's votes (Message.council.magi.rounds).
struct MagiTally: Decodable, Equatable {
    var round = 1
    var approvals = 0
    var denials = 0
    var of = 3
    var stakes = "routine"
    var required = 2
    /// approved, denied or none (no judge cast a clear vote).
    var result = ""

    init() {}

    enum CodingKeys: String, CodingKey { case round, approvals, denials, of, stakes, required, result }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        round = c.value(.round, default: 1)
        approvals = c.value(.approvals, default: 0)
        denials = c.value(.denials, default: 0)
        of = c.value(.of, default: 3)
        stakes = c.value(.stakes, default: "routine")
        required = c.value(.required, default: 2)
        result = c.value(.result, default: "")
    }
}

/// The Magi's vote on a reply (Message.council.magi): the latest count, and every round's.
struct MagiState: Decodable, Equatable {
    /// pending (still voting), approved, denied or none.
    var result = "pending"
    var round: Int?
    var approvals: Int?
    var denials: Int?
    var of: Int?
    var stakes = ""
    var required: Int?
    var rounds: [MagiTally] = []

    init() {}

    enum CodingKeys: String, CodingKey { case result, round, approvals, denials, of, stakes, required, rounds }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        result = c.value(.result, default: "pending")
        round = c.maybe(.round)
        approvals = c.maybe(.approvals)
        denials = c.maybe(.denials)
        of = c.maybe(.of)
        stakes = c.value(.stakes, default: "")
        required = c.maybe(.required)
        rounds = c.list(.rounds)
    }
}

/// The Triumvirate's outcome (Message.council.tri).
struct TriState: Decodable, Equatable {
    /// 0 (only informs), 1 (changes that can be undone) or 2 (hard to undo).
    var tier = 0
    var fixRounds = 0
    var deltaRounds = 0
    var optimized = false
    /// The Optimizer's changes never passed review and were left out.
    var setAside = false
    /// Issues still open after the last fix round (they go to the person).
    var open: [String] = []
    /// Questions for the person.
    var questions: [String] = []
    /// working, done, stopped, unseated (a role couldn't sit) or no-answer.
    var state = "working"

    init() {}

    enum CodingKeys: String, CodingKey { case tier, fixRounds, deltaRounds, optimized, setAside, open, questions, state }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        tier = c.value(.tier, default: 0)
        fixRounds = c.value(.fixRounds, default: 0)
        deltaRounds = c.value(.deltaRounds, default: 0)
        optimized = c.value(.optimized, default: false)
        setAside = c.value(.setAside, default: false)
        open = c.list(.open)
        questions = c.list(.questions)
        state = c.value(.state, default: "working")
    }
}

/// What a council did for one reply (Message.council): who sat, every turn with its text, and
/// the Magi's vote or the Triumvirate's outcome. A record whose style isn't one of the council's
/// counts as none (decoding it throws, which `maybe` turns into nil).
struct CouncilRecord: Decodable, Equatable {
    /// merge, review, debate, route, triumvirate or magi.
    var style = ""
    var seats: [CouncilSeat] = []
    var chair = CouncilModelRef()
    var turns: [CouncilTurn] = []
    /// seats (the seats are at work), final (the final answer is being written) or done.
    var phase = "seats"
    /// The model of the final answer (from the "final" phase on).
    var final: CouncilModelRef?
    /// How long the seats worked, in milliseconds.
    var ms: Int?
    /// Seats that share a model ran side by side.
    var sideBySide = false
    /// Triumvirate: the names of the roles that used the same model.
    var sameModel: [String] = []
    /// Route: the seat the chair picked.
    var routedTo: Int?
    var magi: MagiState?
    var tri: TriState?
    /// Why the council stopped early ("" = it didn't).
    var error = ""

    init(style: String) {
        self.style = style
    }

    enum CodingKeys: String, CodingKey {
        case style, seats, chair, turns, phase, final, ms, sideBySide, sameModel, routedTo, magi, tri, error
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let style: String = c.value(.style, default: "")
        guard Council.storedStyles.contains(style) else {
            throw DecodingError.dataCorruptedError(forKey: .style, in: c, debugDescription: "Not a council style.")
        }
        self.style = style
        seats = c.list(.seats)
        chair = c.value(.chair, default: CouncilModelRef())
        turns = c.list(.turns)
        phase = c.value(.phase, default: "seats")
        final = c.maybe(.final)
        ms = c.maybe(.ms)
        sideBySide = c.value(.sideBySide, default: false)
        sameModel = c.list(.sameModel)
        routedTo = c.maybe(.routedTo)
        magi = c.maybe(.magi)
        tri = c.maybe(.tri)
        error = c.value(.error, default: "")
    }
}

// MARK: - Settings (read only: the phone changes no settings)

/// One seat of a style's lineup in Settings → Council: only what the Council sheet says about it.
struct CouncilLineupSeat: Decodable, Equatable {
    var name = ""
    var role = ""

    init(name: String, role: String) {
        self.name = name
        self.role = role
    }

    enum CodingKeys: String, CodingKey { case name, role }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.value(.name, default: "")
        role = c.value(.role, default: "")
    }
}

/// A style's lineup (settings councilLineups[style]): its seats, in order.
struct CouncilLineup: Decodable, Equatable {
    var seats: [CouncilLineupSeat] = []

    init(seats: [CouncilLineupSeat] = []) {
        self.seats = seats
    }

    enum CodingKeys: String, CodingKey { case seats }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        seats = c.list(.seats)
    }
}

/// The settings' councilLineups: a lineup per style. A style whose lineup can't be read is left
/// out (the sheet then says nothing about its seats).
struct CouncilLineups: Decodable, Equatable {
    var byStyle: [String: CouncilLineup] = [:]

    init(_ byStyle: [String: CouncilLineup] = [:]) {
        self.byStyle = byStyle
    }

    private struct StyleKey: CodingKey {
        var stringValue: String
        var intValue: Int? { nil }

        init?(stringValue: String) {
            self.stringValue = stringValue
        }

        init?(intValue: Int) {
            return nil
        }
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: StyleKey.self)
        var found: [String: CouncilLineup] = [:]
        for key in c.allKeys where Council.storedStyles.contains(key.stringValue) {
            if let lineup = try? c.decode(CouncilLineup.self, forKey: key) {
                found[key.stringValue] = lineup
            }
        }
        byStyle = found
    }
}
