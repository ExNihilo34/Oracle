import Foundation

/// Errors shown to the user, in plain English.
enum APIError: LocalizedError, Equatable {
    case unreachable
    case insecureConnection
    case unauthorized
    case invalidAddress
    case invalidResponse
    case server(status: Int, message: String)

    var errorDescription: String? {
        switch self {
        case .unreachable:
            return "Can't reach your PC. Is Oracle running and Tailscale on?"
        case .insecureConnection:
            return "Your iPhone blocked this address because it isn't secure. Use the https:// address shown in Oracle → Settings → Connect iPhone."
        case .unauthorized:
            return "Oracle on your PC doesn't recognise this iPhone anymore. Pair it again with a new code."
        case .invalidAddress:
            return "That doesn't look like a server address. It usually looks like https://your-pc.tailnet.ts.net"
        case .invalidResponse:
            return "Oracle sent an answer this app doesn't understand. Make sure Oracle on your PC is up to date."
        case .server(_, let message):
            if message.isEmpty {
                return "Something went wrong on your PC. Please try again in a moment."
            }
            return message
        }
    }

    var statusCode: Int? {
        if case .server(let status, _) = self { return status }
        return nil
    }
}

/// Talks to the Oracle server (docs/API.md) with `Authorization: Bearer <token>`.
actor APIClient {
    let baseURL: URL
    let token: String?
    private let session: URLSession
    private let streamSession: URLSession

    init(baseURL: URL, token: String?) {
        self.baseURL = baseURL
        self.token = token

        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 30
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.urlCache = nil
        config.waitsForConnectivity = false
        self.session = URLSession(configuration: config)

        // Event streams stay open for a long time; the server sends a ping every 20 s.
        let streamConfig = URLSessionConfiguration.default
        streamConfig.timeoutIntervalForRequest = 75
        streamConfig.timeoutIntervalForResource = 60 * 60 * 24
        streamConfig.requestCachePolicy = .reloadIgnoringLocalCacheData
        streamConfig.urlCache = nil
        self.streamSession = URLSession(configuration: streamConfig)
    }

    // MARK: Requests

    /// GET and decode. Retries once after a short pause when the PC can't be reached, because iOS
    /// may refuse the very first local-network request while it asks for permission.
    func get<T: Decodable>(_ type: T.Type, _ path: String) async throws -> T {
        do {
            let data = try await perform("GET", path, body: nil)
            return try APIClient.decode(type, data)
        } catch APIError.unreachable {
            try await Task.sleep(nanoseconds: 800_000_000)
            let data = try await perform("GET", path, body: nil)
            return try APIClient.decode(type, data)
        }
    }

    /// Sends a JSON body and decodes the JSON answer.
    func send<T: Decodable, Body: Encodable>(_ type: T.Type, _ method: String, _ path: String, body: Body) async throws -> T {
        let encoded = try JSON.encode(body)
        let data = try await perform(method, path, body: encoded)
        return try APIClient.decode(type, data)
    }

    /// Sends a JSON body and ignores the answer (for 202 responses).
    func call<Body: Encodable>(_ method: String, _ path: String, body: Body) async throws {
        let encoded = try JSON.encode(body)
        _ = try await perform(method, path, body: encoded)
    }

    /// Sends a request without a meaningful body and ignores the answer.
    func call(_ method: String, _ path: String) async throws {
        let body: Data? = method == "GET" || method == "DELETE" ? nil : Data("{}".utf8)
        _ = try await perform(method, path, body: body)
    }

    private func perform(_ method: String, _ path: String, body: Data?) async throws -> Data {
        let request = try makeRequest(method, path, body: body, accept: "application/json")
        let result: (Data, URLResponse)
        do {
            result = try await session.data(for: request)
        } catch {
            throw APIClient.map(error)
        }
        try APIClient.check(result.1, data: result.0)
        return result.0
    }

    // MARK: Server-Sent Events

    /// Opens an SSE endpoint and yields the payload of every `data:` line. `AsyncLineSequence`
    /// drops empty lines, so every `data:` line is treated as one complete event (the server
    /// sends single-line JSON events). Comments (`: ping`) and `event:` lines are skipped.
    nonisolated func events(_ path: String) -> AsyncThrowingStream<String, Error> {
        let session = streamSession
        let prepared = Result { try makeRequest("GET", path, body: nil, accept: "text/event-stream") }
        return AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    let request = try prepared.get()
                    let (bytes, response) = try await session.bytes(for: request)
                    try APIClient.check(response, data: nil)
                    for try await line in bytes.lines {
                        if line.hasPrefix("data:") {
                            var payload = line.dropFirst(5)
                            if payload.first == " " {
                                payload = payload.dropFirst()
                            }
                            continuation.yield(String(payload))
                        }
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: APIClient.map(error))
                }
            }
            continuation.onTermination = { _ in
                task.cancel()
            }
        }
    }

    /// Cancels everything this client has in flight (used when signing out).
    nonisolated func invalidate() {
        session.invalidateAndCancel()
        streamSession.invalidateAndCancel()
    }

    // MARK: Helpers

    private nonisolated func makeRequest(_ method: String, _ path: String, body: Data?, accept: String) throws -> URLRequest {
        guard let url = URL(string: baseURL.absoluteString + path) else {
            throw APIError.invalidAddress
        }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue(accept, forHTTPHeaderField: "Accept")
        if let token, !token.isEmpty {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return request
    }

    static func decode<T: Decodable>(_ type: T.Type, _ data: Data) throws -> T {
        do {
            return try JSON.decode(type, from: data)
        } catch {
            throw APIError.invalidResponse
        }
    }

    static func check(_ response: URLResponse, data: Data?) throws {
        guard let http = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }
        let status = http.statusCode
        if (200..<300).contains(status) { return }
        if status == 401 { throw APIError.unauthorized }
        var message = ""
        if let data, let body = try? JSON.decode(ErrorBody.self, from: data) {
            message = body.error
        }
        throw APIError.server(status: status, message: message)
    }

    /// Turns URLSession errors into friendly ones; keeps cancellation recognisable.
    static func map(_ error: Error) -> Error {
        if error is CancellationError { return error }
        if let apiError = error as? APIError { return apiError }
        if let urlError = error as? URLError {
            switch urlError.code {
            case .cancelled:
                return CancellationError()
            case .appTransportSecurityRequiresSecureConnection:
                return APIError.insecureConnection
            default:
                return APIError.unreachable
            }
        }
        return APIError.unreachable
    }
}
