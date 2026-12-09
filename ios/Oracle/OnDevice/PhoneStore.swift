import Foundation

/// A message in a chat that runs on this iPhone.
struct PhoneMessage: Codable, Identifiable, Equatable {
    enum Role: String, Codable {
        case user
        case assistant
    }

    var id: String = UUID().uuidString
    var role: Role
    var content: String
    var reasoning: String = ""
    /// The model that wrote a reply ("Qwen 3.5 4B").
    var modelName: String = ""
    var createdAt: Date = Date()
    /// "18.4 tokens/s" under a finished reply.
    var stats: String = ""
    /// A line under a reply that ended early (stopped, cut short) or failed.
    var note: String = ""
    var failed: Bool = false
    /// Being written now (never saved as true: a reply cut off by a crash is shown as stopped).
    var pending: Bool = false
}

/// A chat that runs on this iPhone. It is kept on the iPhone only (your PC never sees it).
struct PhoneChat: Codable, Identifiable, Equatable {
    var id: String = UUID().uuidString
    var title: String = "New chat"
    var createdAt: Date = Date()
    var updatedAt: Date = Date()
    var messages: [PhoneMessage] = []

    var preview: String {
        messages.last(where: { !$0.content.isEmpty })?.content ?? ""
    }
}

/// Saves the iPhone's own chats as JSON files in Application Support (included in the iPhone's
/// backups, like any app's data).
struct PhoneStore {
    let folder: URL

    init(folder: URL = PhoneStore.defaultFolder) {
        self.folder = folder
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    static var defaultFolder: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return base.appendingPathComponent("OnDevice/Chats", isDirectory: true)
    }

    private static let encoder: JSONEncoder = {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        return encoder
    }()

    private static let decoder: JSONDecoder = {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return decoder
    }()

    private func url(_ id: String) -> URL {
        // Ids are UUIDs made here; anything else is never turned into a path.
        let safe = id.filter { $0.isLetter || $0.isNumber || $0 == "-" }
        return folder.appendingPathComponent("\(safe).json")
    }

    /// Every chat, newest first. A reply that was still being written when the app stopped is
    /// shown as stopped.
    func loadAll() -> [PhoneChat] {
        let files = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        var chats: [PhoneChat] = []
        for file in files where file.pathExtension == "json" {
            guard let data = try? Data(contentsOf: file),
                  var chat = try? PhoneStore.decoder.decode(PhoneChat.self, from: data) else { continue }
            for index in chat.messages.indices where chat.messages[index].pending {
                chat.messages[index].pending = false
                if chat.messages[index].note.isEmpty {
                    chat.messages[index].note = "Stopped."
                }
            }
            chats.append(chat)
        }
        return chats.sorted { $0.updatedAt > $1.updatedAt }
    }

    func save(_ chat: PhoneChat) {
        var copy = chat
        for index in copy.messages.indices {
            copy.messages[index].pending = false
        }
        guard let data = try? PhoneStore.encoder.encode(copy) else { return }
        try? data.write(to: url(chat.id), options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    func delete(_ id: String) {
        try? FileManager.default.removeItem(at: url(id))
    }
}
