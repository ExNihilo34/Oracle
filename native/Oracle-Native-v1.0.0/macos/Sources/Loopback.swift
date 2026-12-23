import Foundation

/// Stateless, ephemeral sessions. No cookies, user credentials, redirects or web caches.
final class Loopback: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        completionHandler(.cancelAuthenticationChallenge, nil)
    }

    private func makeSession() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCredentialStorage = nil
        config.urlCache = nil
        config.waitsForConnectivity = false
        config.connectionProxyDictionary = [
            "HTTPEnable": 0, "HTTPSEnable": 0, "SOCKSEnable": 0,
            "ProxyAutoConfigEnable": 0, "ProxyAutoDiscoveryEnable": 0
        ]
        return URLSession(configuration: config, delegate: self, delegateQueue: nil)
    }

    static func check(_ response: URLResponse) throws {
        guard let http = response as? HTTPURLResponse else { throw ClientIssue("Expected a local HTTP server.") }
        switch http.statusCode {
        case 200...299: return
        case 300...399: throw ClientIssue("Oracle refused a redirect. Choose the server’s own local port.")
        case 401, 403: throw ClientIssue("This server requires sign-in. Use its paired app. Native Chat doesn’t accept credentials.")
        case 404, 405: throw ClientIssue("No matching API here. Check the server type and port.")
        case 400, 413, 422: throw ClientIssue("The model declined this request. Try a shorter question or a new chat.")
        case 409, 429, 503: throw ClientIssue("The local server is busy or loading a model. Try again shortly.")
        default: throw ClientIssue("Local server error \(http.statusCode). Check the server and try again.")
        }
    }

    static func describe(_ error: Error, at endpoint: Endpoint) -> String {
        if let issue = error as? ClientIssue { return issue.text }
        if let network = error as? URLError {
            switch network.code {
            case .timedOut: return "The server took too long. Check that the model fits in memory and try again."
            case .userCancelledAuthentication, .userAuthenticationRequired:
                return "This server requires sign-in. Open its paired app instead."
            case .networkConnectionLost: return "Connection lost. Confirm the local server is running, then refresh."
            default: break
            }
        }
        return "Can’t reach \(endpoint.label). Start the server on this Mac or change its port, then refresh."
    }

    func models(at endpoint: Endpoint) async throws -> [LocalModel] {
        let session = makeSession()
        defer { session.invalidateAndCancel() }
        let (body, response) = try await session.data(for: endpoint.request())
        try Self.check(response)
        try Task.checkCancellation()
        return try LocalModel.catalog(body, service: endpoint.service)
    }

    func workspace(at endpoint: Endpoint) async throws -> String {
        guard endpoint.service == .oracle, let url = URL(string: endpoint.origin + "/api/status") else {
            throw ClientIssue("Select an Oracle server to open Workspace.")
        }
        var request = try endpoint.request()
        request.url = url
        request.timeoutInterval = 5
        let session = makeSession()
        defer { session.invalidateAndCancel() }
        let (body, response) = try await session.data(for: request)
        try Self.check(response)
        return try WorkspacePolicy.identity(body)
    }

    // The detailed Machines endpoint can contain a pairing code. Read only status.
    static func machinesText(_ body: Data) throws -> String {
        guard let root = try JSONSerialization.jsonObject(with: body) as? [String: Any],
              let summary = root["machines"] as? [String: Any],
              let paired = summary["paired"] as? Int, let ready = summary["ready"] as? Int,
              paired >= 0, ready >= 0, ready <= paired else {
            throw ClientIssue("Open Oracle for Machines details.")
        }
        let lending = summary["lending"] as? Bool == true ? "on" : "off"
        return "\(ready) of \(paired) paired helpers ready  ·  Lending \(lending)"
    }

    func machines(at endpoint: Endpoint) async throws -> String {
        guard endpoint.service == .oracle, let url = URL(string: endpoint.origin + "/api/status") else {
            throw ClientIssue("Choose an Oracle server.")
        }
        var request = try endpoint.request()
        request.url = url
        let session = makeSession()
        defer { session.invalidateAndCancel() }
        let (body, response) = try await session.data(for: request)
        try Self.check(response)
        return try Self.machinesText(body)
    }

    func answer(at endpoint: Endpoint, body: Data, receive: @escaping @MainActor (String) -> Void) async throws -> Exchange.State {
        let session = makeSession()
        defer { session.invalidateAndCancel() }
        return try await withTaskCancellationHandler(operation: {
            let (stream, response) = try await session.bytes(for: endpoint.request(body: body))
            try Self.check(response)
            var parser = ReplyDecoder()
            let isJSON = response.mimeType == "application/json"
            if isJSON {
                var bytes = Data()
                for try await byte in stream {
                    try Task.checkCancellation()
                    guard bytes.count < 4_000_000 else { throw ClientIssue("The server’s response is too large to display.") }
                    bytes.append(byte)
                }
                if case .text(let text) = try parser.parse(String(decoding: bytes, as: UTF8.self), streamed: false) {
                    await receive(text)
                }
            } else {
                var pending = ""
                var lastFlush = Date.distantPast
                do {
                    for try await line in stream.lines {
                        try Task.checkCancellation()
                        if case .text(let text) = try parser.parse(line) {
                            pending += text
                            if Date().timeIntervalSince(lastFlush) >= 0.04 {
                                await receive(pending)
                                pending.removeAll(keepingCapacity: true)
                                lastFlush = Date()
                            }
                        }
                        if parser.finish != nil { break }
                    }
                } catch {
                    if !pending.isEmpty && !Task.isCancelled { await receive(pending) }
                    throw error
                }
                if !pending.isEmpty { await receive(pending) }
            }
            try Task.checkCancellation()
            return try parser.result()
        }, onCancel: { session.invalidateAndCancel() })
    }
}

