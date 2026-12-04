import Foundation

// JSON shapes from oracle/schema.py (camelCase keys). Every decoder is tolerant: unknown keys are
// ignored and missing or malformed values fall back to defaults, so a newer or older server never
// crashes the app.

// MARK: - Status (GET /api/status, event "status" on GET /api/events)

struct AppInfo: Decodable, Equatable {
    var name = "Oracle"
    var version = ""
    var os = ""

    init() {}

    enum CodingKeys: String, CodingKey { case name, version, os }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.value(.name, default: "Oracle")
        version = c.value(.version, default: "")
        os = c.value(.os, default: "")
    }
}

struct EngineStatus: Decodable, Equatable {
    var state = ""
    var version = ""
    var backend = ""
    var progress: Double = 0
    var message = ""
    var updateAvailable = ""

    init() {}

    enum CodingKeys: String, CodingKey { case state, version, backend, progress, message, updateAvailable }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = c.value(.state, default: "")
        version = c.value(.version, default: "")
        backend = c.value(.backend, default: "")
        progress = c.value(.progress, default: 0)
        message = c.value(.message, default: "")
        updateAvailable = c.value(.updateAvailable, default: "")
    }
}

struct ServerProcessStatus: Decodable, Equatable {
    var state = ""
    var message = ""

    init() {}

    enum CodingKeys: String, CodingKey { case state, message }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = c.value(.state, default: "")
        message = c.value(.message, default: "")
    }
}

struct CurrentModel: Decodable, Equatable {
    var id = ""
    var name = ""
    var state = ""
    var progress: Double = 0
    var message = ""
    var vision = false

    init() {}

    enum CodingKeys: String, CodingKey { case id, name, state, progress, message, vision }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        name = c.value(.name, default: "")
        state = c.value(.state, default: "")
        progress = c.value(.progress, default: 0)
        message = c.value(.message, default: "")
        vision = c.value(.vision, default: false)
    }

    var displayName: String { name.isEmpty ? id : name }
}

struct DownloadStatus: Decodable, Equatable, Identifiable {
    var id = ""
    var name = ""
    var done: Int64 = 0
    var total: Int64 = 0
    var state = ""
    var error = ""

    enum CodingKeys: String, CodingKey { case id, name, done, total, state, error }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        name = c.value(.name, default: "")
        done = c.value(.done, default: Int64(0))
        total = c.value(.total, default: Int64(0))
        state = c.value(.state, default: "")
        error = c.value(.error, default: "")
    }
}

struct RemoteStatus: Decodable, Equatable {
    var mode = ""
    var state = ""
    var url = ""
    var message = ""
    var actionUrl = ""

    init() {}

    enum CodingKeys: String, CodingKey { case mode, state, url, message, actionUrl }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        mode = c.value(.mode, default: "")
        state = c.value(.state, default: "")
        url = c.value(.url, default: "")
        message = c.value(.message, default: "")
        actionUrl = c.value(.actionUrl, default: "")
    }
}

struct HardwareSummary: Decodable, Equatable {
    var text = ""

    init() {}

    enum CodingKeys: String, CodingKey { case text }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        text = c.value(.text, default: "")
    }
}

struct OracleStatus: Decodable, Equatable {
    var app = AppInfo()
    var engine = EngineStatus()
    var server = ServerProcessStatus()
    var model = CurrentModel()
    var downloads: [DownloadStatus] = []
    var remote = RemoteStatus()
    var hardware = HardwareSummary()
    var firstRun = false

    init() {}

    enum CodingKeys: String, CodingKey { case app, engine, server, model, downloads, remote, hardware, firstRun }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        app = c.value(.app, default: AppInfo())
        engine = c.value(.engine, default: EngineStatus())
        server = c.value(.server, default: ServerProcessStatus())
        model = c.value(.model, default: CurrentModel())
        downloads = c.value(.downloads, default: [DownloadStatus]())
        remote = c.value(.remote, default: RemoteStatus())
        hardware = c.value(.hardware, default: HardwareSummary())
        firstRun = c.value(.firstRun, default: false)
    }
}

// MARK: - Models (GET /api/models)

struct AIModel: Decodable, Equatable, Identifiable {
    var id = ""
    var name = ""
    var quant = ""
    var params = ""
    var arch = ""
    var sizeBytes: Int64 = 0
    var contextMax = 0
    var vision = false
    var source = ""
    var state = ""
    var progress: Double = 0
    var current = false
    var fit = ""
    var fitText = ""
    var usable = true
    var problem = ""

    enum CodingKeys: String, CodingKey {
        case id, name, quant, params, arch, sizeBytes, contextMax, vision, source, state, progress
        case current, fit, fitText, usable, problem
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        name = c.value(.name, default: "")
        quant = c.value(.quant, default: "")
        params = c.value(.params, default: "")
        arch = c.value(.arch, default: "")
        sizeBytes = c.value(.sizeBytes, default: Int64(0))
        contextMax = c.value(.contextMax, default: 0)
        vision = c.value(.vision, default: false)
        source = c.value(.source, default: "")
        state = c.value(.state, default: "")
        progress = c.value(.progress, default: 0)
        current = c.value(.current, default: false)
        fit = c.value(.fit, default: "")
        fitText = c.value(.fitText, default: "")
        usable = c.value(.usable, default: true)
        problem = c.value(.problem, default: "")
    }

    var displayName: String { name.isEmpty ? id : name }
}

struct ModelsResponse: Decodable {
    var current = ""
    var models: [AIModel] = []

    enum CodingKeys: String, CodingKey { case current, models }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        current = c.value(.current, default: "")
        models = c.value(.models, default: [AIModel]())
    }
}

// MARK: - Chats

struct MessageStats: Decodable, Equatable {
    var promptTokens: Int?
    var completionTokens: Int?
    var tokensPerSecond: Double?
    var durationMs: Int?
    var thinkingMs: Int?

    enum CodingKeys: String, CodingKey { case promptTokens, completionTokens, tokensPerSecond, durationMs, thinkingMs }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        promptTokens = c.maybe(.promptTokens)
        completionTokens = c.maybe(.completionTokens)
        tokensPerSecond = c.maybe(.tokensPerSecond)
        durationMs = c.maybe(.durationMs)
        thinkingMs = c.maybe(.thinkingMs)
    }
}

struct ChatMessage: Decodable, Equatable, Identifiable {
    var id = ""
    var role = "assistant"
    var content = ""
    var images: [String] = []
    var reasoning = ""
    var modelId = ""
    var modelName = ""
    var createdAt: Date?
    var stats: MessageStats?
    var pending = false
    var error = ""
    /// The reply was cut off because the model's context filled up while it was written.
    var truncated = false

    init() {}

    enum CodingKeys: String, CodingKey {
        case id, role, content, images, reasoning, modelId, modelName, createdAt, stats, pending, error, truncated
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        role = c.value(.role, default: "assistant")
        content = c.value(.content, default: "")
        images = c.value(.images, default: [String]())
        reasoning = c.value(.reasoning, default: "")
        modelId = c.value(.modelId, default: "")
        modelName = c.value(.modelName, default: "")
        createdAt = c.date(.createdAt)
        stats = c.maybe(.stats)
        pending = c.value(.pending, default: false)
        error = c.value(.error, default: "")
        truncated = c.value(.truncated, default: false)
    }

    var isUser: Bool { role == "user" }

    /// The quiet "stopped by you" state, shown as tertiary text instead of an error.
    var wasStopped: Bool { error.trimmingCharacters(in: .whitespaces).lowercased() == "stopped" }

    static func localUser(text: String, images: [String]) -> ChatMessage {
        var message = ChatMessage()
        message.id = "local-" + UUID().uuidString
        message.role = "user"
        message.content = text
        message.images = images
        message.createdAt = Date()
        return message
    }

    static func pendingAssistant(id: String, modelName: String) -> ChatMessage {
        var message = ChatMessage()
        message.id = id
        message.role = "assistant"
        message.modelName = modelName
        message.pending = true
        message.createdAt = Date()
        return message
    }
}

struct Chat: Decodable, Equatable, Identifiable {
    var id = ""
    var title = ""
    var systemPrompt = ""
    var createdAt: Date?
    var updatedAt: Date?
    var messages: [ChatMessage] = []
    var generating = false
    var starred = false

    enum CodingKeys: String, CodingKey { case id, title, systemPrompt, createdAt, updatedAt, messages, generating, starred }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        title = c.value(.title, default: "")
        systemPrompt = c.value(.systemPrompt, default: "")
        createdAt = c.date(.createdAt)
        updatedAt = c.date(.updatedAt)
        messages = c.value(.messages, default: [ChatMessage]())
        generating = c.value(.generating, default: false)
        starred = c.value(.starred, default: false)
    }
}

struct ChatSummary: Decodable, Equatable, Identifiable, Hashable {
    var id = ""
    var title = ""
    var updatedAt: Date?
    var preview = ""
    var generating = false
    var messages = 0
    var starred = false

    init(id: String, title: String, updatedAt: Date?, preview: String, generating: Bool, messages: Int, starred: Bool) {
        self.id = id
        self.title = title
        self.updatedAt = updatedAt
        self.preview = preview
        self.generating = generating
        self.messages = messages
        self.starred = starred
    }

    init(chat: Chat) {
        self.init(
            id: chat.id,
            title: chat.title,
            updatedAt: chat.updatedAt ?? Date(),
            preview: "",
            generating: chat.generating,
            messages: chat.messages.count,
            starred: chat.starred
        )
    }

    enum CodingKeys: String, CodingKey { case id, title, updatedAt, preview, generating, messages, starred }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        title = c.value(.title, default: "")
        updatedAt = c.date(.updatedAt)
        preview = c.value(.preview, default: "")
        generating = c.value(.generating, default: false)
        messages = c.value(.messages, default: 0)
        starred = c.value(.starred, default: false)
    }

    var displayTitle: String {
        let trimmed = title.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? "New chat" : trimmed
    }
}

/// One event of GET /api/chats/{id}/stream. type: snapshot | delta | done | error | idle.
struct StreamEvent: Decodable {
    var type = ""
    var messageId = ""
    var content = ""
    var reasoning = ""
    var message: ChatMessage?
    var error = ""

    enum CodingKeys: String, CodingKey { case type, messageId, content, reasoning, message, error }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        type = c.value(.type, default: "")
        messageId = c.value(.messageId, default: "")
        content = c.value(.content, default: "")
        reasoning = c.value(.reasoning, default: "")
        message = c.maybe(.message)
        error = c.value(.error, default: "")
    }
}

// MARK: - Devices, pairing, settings

struct PairedDevice: Decodable, Equatable {
    var id = ""
    var name = ""
    var kind = ""
    var createdAt: Date?
    var lastSeen: Date?
    var current = false

    enum CodingKeys: String, CodingKey { case id, name, kind, createdAt, lastSeen, current }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.value(.id, default: "")
        name = c.value(.name, default: "")
        kind = c.value(.kind, default: "")
        createdAt = c.date(.createdAt)
        lastSeen = c.date(.lastSeen)
        current = c.value(.current, default: false)
    }
}

struct PairResponse: Decodable {
    var token = ""
    var device: PairedDevice?

    enum CodingKeys: String, CodingKey { case token, device }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        token = c.value(.token, default: "")
        device = c.maybe(.device)
    }
}

struct SendResponse: Decodable {
    var message: ChatMessage?
    var assistantId = ""

    enum CodingKeys: String, CodingKey { case message, assistantId }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        message = c.maybe(.message)
        assistantId = c.value(.assistantId, default: "")
    }
}

struct RegenerateResponse: Decodable {
    var assistantId = ""

    enum CodingKeys: String, CodingKey { case assistantId }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        assistantId = c.value(.assistantId, default: "")
    }
}

struct OracleSettings: Decodable {
    var userName = ""

    enum CodingKeys: String, CodingKey { case userName }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        userName = c.value(.userName, default: "")
    }
}

struct ErrorBody: Decodable {
    var error = ""

    enum CodingKeys: String, CodingKey { case error }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        error = c.value(.error, default: "")
    }
}

// MARK: - Request bodies

struct PairRequest: Encodable {
    let code: String
    let name: String
    let kind: String
}

struct NewChatRequest: Encodable {
    let title: String
    let systemPrompt: String
}

struct SendRequest: Encodable {
    let content: String
    let images: [String]
}

struct ChatPatch: Encodable {
    var title: String?
    var starred: Bool?
}

struct ModelIDRequest: Encodable {
    let id: String
}

struct EmptyBody: Encodable {}
