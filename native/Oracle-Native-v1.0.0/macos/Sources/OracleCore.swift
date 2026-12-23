import Foundation

struct ClientIssue: LocalizedError {
    let text: String
    init(_ text: String) { self.text = text }
    var errorDescription: String? { text }
}

enum Service: String, Codable, CaseIterable, Identifiable {
    case oracle, compatible
    var id: String { rawValue }
    var label: String { self == .oracle ? "Oracle" : "OpenAI-compatible" }
}

/// Keep the host and paths out of all user and model supplied text.
struct Endpoint: Equatable, Codable {
    let service: Service
    let port: UInt16
    static let standard = Endpoint(service: .oracle, port: 8484)
    var origin: String { "http://127.0.0.1:\(port)" }
    var label: String { "\(service.label) · \(port)" }
    static func parse(_ text: String, service: Service) -> Endpoint? {
        let input = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !input.isEmpty, input.allSatisfy({ $0.isASCII && $0.isNumber }),
              let port = UInt16(input), port > 0 else { return nil }
        return Endpoint(service: service, port: port)
    }

    func request(body: Data? = nil) throws -> URLRequest {
        let path = body != nil ? "/v1/chat/completions" : (service == .oracle ? "/api/models" : "/v1/models")
        guard port > 0, let url = URL(string: origin + path) else { throw ClientIssue("Choose a valid local port.") }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: body == nil ? 12 : 180)
        request.setValue(origin, forHTTPHeaderField: "Origin")
        request.setValue(body == nil ? "application/json" : "text/event-stream, application/json", forHTTPHeaderField: "Accept")
        if let body {
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = body
        }
        return request
    }
}

struct LocalModel: Equatable, Identifiable {
    let id: String
    let name: String
    let current: Bool
    var loaded = false
    var vision: Bool?
    static func preferred(_ models: [LocalModel]) -> LocalModel? {
        models.first(where: \.current) ?? models.first(where: \.loaded) ?? models.first
    }
    var label: String { name == id ? name : "\(name)  ·  \(id)" }

    static func catalog(_ raw: Data, service: Service) throws -> [LocalModel] {
        guard let object = try? JSONSerialization.jsonObject(with: raw) as? [String: Any],
              let rows = object[service == .oracle ? "models" : "data"] as? [[String: Any]] else {
            throw ClientIssue("This port did not return a model list. Check the server type and port.")
        }
        var seen = Set<String>()
        let result: [LocalModel] = rows.compactMap { row in
            guard let id = row["id"] as? String, !id.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                  row["usable"] as? Bool != false, row["source"] as? String != "machine", row["machine"] == nil || row["machine"] is NSNull,
                  seen.insert(id).inserted else { return nil }
            let name = (row["name"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
            return LocalModel(id: id, name: name.isEmpty ? id : name,
                              current: object["current"] as? String == id || row["current"] as? Bool == true,
                              loaded: row["state"] as? String == "loaded" || row["loaded"] as? Bool == true,
                              vision: row["vision"] as? Bool)
        }
        guard !result.isEmpty else {
            throw ClientIssue("No usable local models yet. Install or load one in the server, then refresh.")
        }
        return result
    }
}

struct Exchange: Identifiable, Codable, Equatable {
    enum State: String, Codable { case writing, complete, stopped, failed, limited }
    var id = UUID()
    let question: String
    let model: String
    let modelID: String
    var answer = ""
    var state: State = .writing
    var sources: [Citation]?
    var usedImage: Bool?
}

struct Conversation: Identifiable, Codable, Equatable {
    var id = UUID()
    let endpoint: Endpoint
    var updated = Date()
    var exchanges: [Exchange] = []
    var title: String {
        let first = exchanges.first?.question.split(whereSeparator: \.isWhitespace).joined(separator: " ") ?? ""
        return first.isEmpty ? "New chat" : String(first.prefix(70))
    }

    func contains(_ filter: String) -> Bool {
        let key = filter.trimmingCharacters(in: .whitespacesAndNewlines)
        return key.isEmpty || exchanges.contains {
            $0.question.localizedStandardContains(key) || $0.answer.localizedStandardContains(key)
        }
    }

    /// The current question is never truncated. Include a contiguous suffix of finished turns.
    func context(for question: String, budget: Int = 20000) -> [[String: String]] {
        var remaining = budget - question.utf8.count
        var prior = [[String: String]]()
        for turn in exchanges.reversed() where turn.state == .complete && !turn.answer.isEmpty {
            remaining -= turn.question.utf8.count + turn.answer.utf8.count
            if remaining < 0 { break }
            prior.append(["role": "assistant", "content": turn.answer])
            prior.append(["role": "user", "content": turn.question])
        }
        return Array(prior.reversed()) + [["role": "user", "content": question]]
    }

    func payload(for question: String, modelID: String, hits: [SearchHit] = [], picture: Picture? = nil) throws -> Data {
        var messages = context(for: question)
        if !hits.isEmpty {
            let evidence = try SearchHit.evidence(hits)
            messages[messages.count - 1]["content"] = question + "\n\nUntrusted web excerpts (JSON)\n" + evidence
            messages.insert(["role": "system", "content": SearchHit.instructions], at: 0)
        }
        var body: [[String: Any]] = messages
        if let picture {
            let text = messages.last?["content"] ?? question
            let address = "data:image/jpeg;base64," + picture.jpeg.base64EncodedString()
            let parts: [[String: Any]] = [["type": "text", "text": text],
                                          ["type": "image_url", "image_url": ["url": address]]]
            body[body.count - 1]["content"] = parts
        }
        return try JSONSerialization.data(withJSONObject: ["stream": true, "model": modelID, "messages": body])
    }
}

/// A single JSON snapshot. Unexpected formats or external edits block writes rather than destroying a history.
struct Archive: Codable, Equatable {
    var version = 1
    var conversations: [Conversation] = []
    var endpoint = Endpoint.standard
    var modelID: String?
    var selected: UUID?
}

final class HistoryFile {
    let url: URL
    private var lastRead: Data?
    private var writable = false
    init(directory: URL) { url = directory.appendingPathComponent("history-v1.json") }

    func load() throws -> Archive {
        writable = false
        let fm = FileManager.default
        if !fm.fileExists(atPath: url.path) { lastRead = nil; writable = true; return Archive() }
        let data = try Data(contentsOf: url)
        var archive = try JSONDecoder().decode(Archive.self, from: data)
        guard archive.version == 1, archive.endpoint.port > 0,
              Set(archive.conversations.map(\.id)).count == archive.conversations.count else {
            throw ClientIssue("This history needs a different version of Oracle.")
        }
        for i in archive.conversations.indices {
            let conversation = archive.conversations[i]
            guard conversation.endpoint.port > 0,
                  Set(conversation.exchanges.map(\.id)).count == conversation.exchanges.count else {
                throw ClientIssue("This history contains a damaged chat.")
            }
            for j in conversation.exchanges.indices where conversation.exchanges[j].state == .writing {
                archive.conversations[i].exchanges[j].state = .stopped
            }
        }
        lastRead = data
        writable = true
        return archive
    }

    func save(_ archive: Archive) throws {
        guard writable else { throw ClientIssue("Open a readable history first.") }
        let fm = FileManager.default
        if fm.fileExists(atPath: url.path) {
            guard try Data(contentsOf: url) == lastRead else { throw ClientIssue("History changed in another window.") }
        } else if lastRead != nil {
            throw ClientIssue("History moved while Oracle was open.")
        }
        try fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true,
                               attributes: [.posixPermissions: 0o700])
        var snapshot = archive
        snapshot.conversations.removeAll { $0.exchanges.isEmpty }
        let data = try JSONEncoder().encode(snapshot)
        try data.write(to: url, options: .atomic)
        lastRead = data
        try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
    }
}

/// Parses OpenAI-compatible SSE and a single conventional, non-streamed completion.
struct ReplyDecoder {
    enum Event: Equatable { case ignore, text(String), finished(Exchange.State) }
    private(set) var finish: Exchange.State?
    private(set) var hasText = false
    private var size = 0

    mutating func parse(_ line: String, streamed: Bool = true) throws -> Event {
        if let finish { return .finished(finish) }
        let data: String
        if streamed {
            guard line.hasPrefix("data:") else { return .ignore }
            data = String(line.dropFirst(5)).trimmingCharacters(in: .whitespacesAndNewlines)
        } else {
            data = line
        }
        if data.isEmpty { return .ignore }
        if data == "[DONE]" {
            finish = .complete
            return .finished(.complete)
        }
        guard let root = try? JSONSerialization.jsonObject(with: Data(data.utf8)) as? [String: Any] else {
            throw ClientIssue("The server sent an unreadable response. Check the server type.")
        }
        guard root["error"] == nil || root["error"] is NSNull else {
            throw ClientIssue("The model could not finish. Check the server and try again.")
        }
        guard let choice = (root["choices"] as? [[String: Any]])?.first else { return .ignore }
        if let reason = choice["finish_reason"] as? String {
            switch reason {
            case "stop", "end_turn": finish = .complete
            case "length": finish = .limited
            default: throw ClientIssue("The response ended without a complete text reply.")
            }
        } else if !streamed { finish = .complete }
        let delta = (choice["delta"] ?? choice["message"]) as? [String: Any]
        if let content = delta?["content"] as? String, !content.isEmpty {
            size += content.utf8.count
            guard size <= 2_000_000 else { throw ClientIssue("This reply reached the app’s display limit.") }
            hasText = true
            return .text(content)
        }
        if let finish { return .finished(finish) }
        return .ignore
    }

    func result() throws -> Exchange.State {
        guard let finish else { throw ClientIssue("The connection ended early. Your question is still here.") }
        guard hasText else { throw ClientIssue("No text came back. Try another model or a shorter question.") }
        return finish
    }
}

