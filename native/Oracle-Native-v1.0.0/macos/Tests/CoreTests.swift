import Foundation

private func check(_ condition: Bool, _ message: String) throws {
    guard condition else { throw ClientIssue("TEST FAILED — " + message) }
}

private func rejects(_ operation: () throws -> Void, _ message: String) throws {
    do { try operation() } catch { return }
    throw ClientIssue("TEST FAILED — expected rejection of " + message)
}

/// No network access, no live profile, no credentials. Uncooperative delivery after
/// cancellation simulates a chunk that was already in flight when Stop was pressed.
private actor Fixture: ChatService {
    enum Behavior { case complete, paused, failed }
    var behavior: Behavior = .complete
    var id = "alpha"
    var sends = 0
    var savedBody: Data?

    func switchTo(_ value: Behavior) { behavior = value }
    func choose(_ value: String) { id = value }

    func models(at endpoint: Endpoint) async throws -> [LocalModel] {
        [LocalModel(id: id, name: "Model " + id, current: true)]
    }

    func answer(at endpoint: Endpoint, body: Data,
                receive: @escaping @MainActor (String) -> Void) async throws -> Exchange.State {
        sends += 1
        savedBody = body
        switch behavior {
        case .complete:
            await receive("Part one")
            await receive(" → two")
            return .complete
        case .paused:
            await receive("Partial")
            try? await Task.sleep(nanoseconds: 4_000_000_000)
            await receive("late text")
            return .complete
        case .failed:
            throw ClientIssue("Synthetic failure")
        }
    }
}

@main
struct CoreTests {
    @MainActor static func main() async throws {
        try endpoints()
        try workspacePolicy()
        try publicSearch()
        try streaming()
        try context()
        let fm = FileManager.default
        let root = fm.temporaryDirectory.appendingPathComponent("oracle-synthetic-" + UUID().uuidString)
        try fm.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: root) }
        try history(root.appendingPathComponent("HistoryTest"))
        try pictures(root)
        try await store(root.appendingPathComponent("ViewModelTest"))
        print("PASS  Oracle Native v1.0.0   •   workspace boundaries, pictures, exports, models, SSE, context, history, stop, retry, isolation, offline search and Machines")
    }

    static func workspacePolicy() throws {
        let policy = WorkspacePolicy(endpoint: .standard)
        try check(policy.launchURL?.absoluteString == "http://127.0.0.1:8484/?w=app#/new", "official app-window launch")
        try check(policy.page(policy.launchURL), "app query on verified Oracle launch")
        try check(policy.page(URL(string: "http://127.0.0.1:8484/?w=app#/settings/tools")), "app query survives navigation")
        try check(!policy.page(URL(string: "http://127.0.0.1:8484/?w=app&other=yes")), "only exact official app query")
        try check(WorkspacePolicy.windowTitle("") == "Oracle" && WorkspacePolicy.windowTitle("Oracle") == "Oracle", "main title")
        try check(WorkspacePolicy.windowTitle("Export") == "Export – Oracle" && WorkspacePolicy.windowTitle("Export – Oracle") == "Export – Oracle", "protected panel titles")
        let identity = Data(#"{"app":{"name":"Oracle","version":"3.5.0","os":"darwin"}}"#.utf8)
        try check(try WorkspacePolicy.identity(identity) == "Oracle 3.5.0", "workspace version from local status")
        try rejects({ _ = try WorkspacePolicy.identity(Data(#"{"app":{"name":"Other","version":"3.5.0"}}"#.utf8)) }, "non-Oracle status")
        for suffix in ["/", "/#/new", "/#/projects", "/#/settings/voice", "/index.html#/settings/machines"] {
            try check(policy.page(URL(string: "http://127.0.0.1:8484" + suffix)), "allowed Oracle page")
        }
        for value in ["file:///sample", "javascript:void(0)", "https://example.org", "http://localhost:8484",
                      "http://127.0.0.1:8485/", "http://127.0.0.1:8484/api/status",
                      "http://local@127.0.0.1:8484/", "http://127.0.0.1.example.org:8484/",
                      "http://127.0.0.1:8484/?other=server", "data:text/html,not-a-page"] {
            try check(!policy.page(URL(string: value)), "navigation boundary")
        }
        let direct = WorkspacePolicy(endpoint: Endpoint(service: .compatible, port: 8484))
        try check(direct.launchURL == nil && !direct.page(URL(string: "http://127.0.0.1:8484/")), "no web UI on a compatible server")
        try check(policy.external(URL(string: "https://example.org/help")), "public HTTPS offered separately")
        try check(!policy.external(URL(string: "https://127.0.0.1/")), "no local external handler")
        try check(policy.downloadable(URL(string: "blob:http://127.0.0.1:8484/" + UUID().uuidString)), "local blob export")
        try check(!policy.downloadable(URL(string: "blob:http://127.0.0.1:8282/" + UUID().uuidString)), "wrong port blob")
        try check(policy.downloadable(URL(string: "http://127.0.0.1:8484/api/artifacts/example/versions/1/download")), "artifact export")
        try check(!policy.downloadable(URL(string: "https://example.org/api/files/download")), "external download blocked")
        try check(!WorkspacePolicy.fileName("../sample.command").contains("/"), "clean file name")
        try check(WorkspacePolicy.fileName("sample.app").hasSuffix(".txt"), "safe default extension")
        let rules = try JSONSerialization.jsonObject(with: Data(policy.contentRules().utf8)) as! [[String: [String: String]]]
        try check(rules.count == 3 && rules[0]["action"]?["type"] == "block", "network filter defaults")
        for row in rules.dropFirst() {
            try check(row["trigger"]?["url-filter"]?.contains("127[.]0[.]0[.]1:8484/") == true, "exact workspace port")
        }
    }

    static func pictures(_ root: URL) throws {
        let picture = try Picture.load(URL(fileURLWithPath: "Resources/icon-512.png"))
        try check(picture.jpeg.prefix(2) == Data([0xFF, 0xD8]), "metadata-free image conversion")
        let invalid = root.appendingPathComponent("unreadable.png")
        try Data("unreadable".utf8).write(to: invalid)
        try rejects({ _ = try Picture.load(invalid) }, "unreadable image")
        var chat = Conversation(endpoint: .standard)
        let payload = try chat.payload(for: "What is shown?", modelID: "test", picture: picture)
        let object = try JSONSerialization.jsonObject(with: payload) as! [String: Any]
        let rows = object["messages"] as! [[String: Any]]
        let parts = rows.last?["content"] as! [[String: Any]]
        let image = parts[1]["image_url"] as! [String: String]
        try check(parts.first?["text"] as? String == "What is shown?" && image["url"]?.hasPrefix("data:image/jpeg;base64,") == true, "vision message format")
        chat.exchanges.append(Exchange(question: "What is shown?", model: "Vision", modelID: "test", answer: "A logo", state: .complete, usedImage: true))
        let saved = try JSONEncoder().encode(chat)
        try check(saved.count < 1200 && !String(decoding: saved, as: UTF8.self).contains("base64"), "photo excluded from saved history")
        try check(chat.markdown().contains("Picture omitted") && chat.markdown().contains("A logo"), "native export")
        let catalog = try LocalModel.catalog(Data(#"{"models":[{"id":"test","vision":false}]}"#.utf8), service: .oracle)
        try check(catalog.first?.vision == false, "respect explicit vision capability")
    }

    static func endpoints() throws {
        for value in ["", "0", "65536", "-1", "+8443", "8484/path", "localhost:8484", "0.0.0.0", "https://example.invalid", "80?name"] {
            try check(Endpoint.parse(value, service: .oracle) == nil, "invalid port")
        }
        let compatible = Endpoint(service: .compatible, port: 1234)
        try check(Endpoint.parse(" 1234 ", service: .compatible) == compatible, "custom port")
        try check(try Endpoint.standard.request().url?.absoluteString == "http://127.0.0.1:8484/api/models", "Oracle catalog route")
        try check(try compatible.request().url?.absoluteString == "http://127.0.0.1:1234/v1/models", "direct catalog route")
        let post = try compatible.request(body: Data("{}".utf8))
        try check(post.httpMethod == "POST" && post.url?.path == "/v1/chat/completions", "chat route")
        try check(post.value(forHTTPHeaderField: "Origin") == compatible.origin, "same origin")
        try check(post.value(forHTTPHeaderField: "Authorization") == nil && post.value(forHTTPHeaderField: "Cookie") == nil, "credential-free request")
        let catalog = Data(#"{"current":"A","models":[{"id":"A","name":"Alpha"},{"id":"A"},{"id":"bad","usable":false},{"id":"other","source":"machine"},{"id":"B","machine":{"name":"Elsewhere"}}]}"#.utf8)
        let models = try LocalModel.catalog(catalog, service: .oracle)
        try check(models == [LocalModel(id: "A", name: "Alpha", current: true)], "Oracle ID, name and filtering")
        let secondLoaded = Data(#"{"models":[{"id":"A","state":"unloaded"},{"id":"B","state":"loaded"}]}"#.utf8)
        let choices = try LocalModel.catalog(secondLoaded, service: .oracle)
        try check(LocalModel.preferred(choices)?.id == "B", "use loaded model when no current selection")
        try check(LocalModel.preferred(choices + models)?.current == true, "current selection wins")
        let overview = Data(#"{"machines":{"paired":3,"ready":2,"lending":true}}"#.utf8)
        try check(try Loopback.machinesText(overview).contains("2 of 3"), "read only Machines summary")
        try rejects({ _ = try Loopback.machinesText(Data("{}".utf8)) }, "missing Machines summary")
        let direct = Data(#"{"data":[{"id":"Q"},{"id":"R"}]}"#.utf8)
        try check(try LocalModel.catalog(direct, service: .compatible).map(\.id) == ["Q", "R"], "compatible catalog")
        try rejects({ _ = try LocalModel.catalog(direct, service: .oracle) }, "wrong server mode")
        try rejects({ _ = try LocalModel.catalog(Data(#"{"data":[]}"#.utf8), service: .compatible) }, "empty catalog")
        for code in [302, 307, 401, 403, 404, 429, 500, 503] {
            let response = HTTPURLResponse(url: post.url!, statusCode: code, httpVersion: "HTTP/1.1", headerFields: nil)!
            try rejects({ try Loopback.check(response) }, "HTTP \(code)")
        }
    }

    static func publicSearch() throws {
        for word in ["", "aa", " address", "account number", "email somebody", "phone 1234567",
                     "localhost", "user@example.invalid", "https://example.invalid", "127.0.0.1",
                     "New\nline", "private document", "my home", " token", "passphrase",
                     "x\u{202E}z", "a/b/c", String(repeating: "abc ", count: 50)] {
            try check(PublicTerms(word) == nil, "sensitive or invalid terms blocked")
        }
        let words = "C++ guide 日本"
        guard let terms = PublicTerms(words), let url = try terms.request().url,
              let parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            throw ClientIssue("Valid public terms rejected")
        }
        try check(parts.host == "www.bing.com" && parts.scheme == "https", "fixed search provider")
        try check(parts.queryItems?.count == 2 && parts.queryItems?.last?.value == words, "only exact reviewed words")
        try check(url.absoluteString.contains("%2B"), "literal plus preserved")
        for link in ["file:///sample", "http://example.org", "https://127.0.0.1/a",
                     "https://test.local/a", "https://example.org:443", "https://example.org/?auth=unsuitable"] {
            try check(Citation(title: "Fixture", address: link).url == nil, "invalid citation blocked")
        }
        let rss = """
        <rss><channel>
        <item><title>Example &amp; guide</title><link>https://example.org/guide</link><description><![CDATA[<b>One</b> fact.]]></description></item>
        <item><title>Repeated</title><link>https://example.org/guide</link><description>Same page</description></item>
        <item><title>Local</title><link>https://host.local/</link><description>Local link</description></item>
        </channel></rss>
        """
        let hits = try PublicSearch.read(Data(rss.utf8))
        try check(hits.count == 1 && hits.first?.snippet == "One fact.", "deduplicated RSS and markup removal")
        try rejects({ _ = try PublicSearch.read(Data(("<!DOCTYPE rss>" + rss).utf8)) }, "RSS document declaration")
        try rejects({ _ = try PublicSearch.read(Data(repeating: 0, count: 524_289)) }, "oversized RSS")
        let chat = Conversation(endpoint: .standard)
        let data = try chat.payload(for: "Local question", modelID: "alpha", hits: hits)
        let body = try JSONSerialization.jsonObject(with: data) as! [String: Any]
        let messages = body["messages"] as! [[String: String]]
        try check(messages.first?["role"] == "system" && messages.first?["content"]?.contains("One fact.") == false, "untrusted text excluded from system instructions")
        try check(messages.last?["content"]?.contains("One fact.") == true, "evidence reaches user turn")
        try check(messages.last?["content"]?.hasPrefix("Local question") == true, "original question preserved")
    }

    static func streaming() throws {
        var decoder = ReplyDecoder()
        try check(try decoder.parse(": keepalive") == .ignore, "SSE comment")
        try check(try decoder.parse(#"data: {"choices":[{"delta":{"reasoning_content":"intermediate"}}]}"#) == .ignore, "private reasoning")
        try check(try decoder.parse(#"data: {"choices":[{"delta":{"content":"  hi\n"}}]}"#) == .text("  hi\n"), "whitespace")
        try check(try decoder.parse(#"data:{"choices":[{"delta":{"content":"世界 🌊"},"finish_reason":"stop"}]}"#) == .text("世界 🌊"), "final chunk")
        try check(try decoder.result() == .complete, "finish reason")
        var done = ReplyDecoder()
        _ = try done.parse(#"data: {"choices":[{"delta":{"content":"x"}}]}"#)
        try rejects({ _ = try done.result() }, "truncated stream")
        _ = try done.parse("data: [DONE]")
        try check(try done.result() == .complete, "done marker")
        var capped = ReplyDecoder()
        let event = try capped.parse(#"{"choices":[{"message":{"content":"capped"},"finish_reason":"length"}]}"#, streamed: false)
        try check(event == .text("capped"), "plain completion")
        try check(try capped.result() == .limited, "length limit")
        var bad = ReplyDecoder()
        try rejects({ _ = try bad.parse("data: {broken") }, "malformed data")
        try rejects({ _ = try bad.parse(#"data: {"error":{"message":"private details"}}"#) }, "server error")
        _ = try bad.parse("data: [DONE]")
        try rejects({ _ = try bad.result() }, "empty response")
    }

    static func context() throws {
        var chat = Conversation(endpoint: .standard)
        for (text, state) in [("a", Exchange.State.complete), ("b", .stopped), ("c", .complete), ("d", .failed)] {
            chat.exchanges.append(Exchange(question: text, model: "A", modelID: "A", answer: text + "!", state: state))
        }
        try check(chat.context(for: "last").compactMap { $0["content"] } == ["a", "a!", "c", "c!", "last"], "turn ordering")
        try check(chat.context(for: "last", budget: 7).compactMap { $0["content"] } == ["c", "c!", "last"], "whole-turn trimming")
        try check(chat.context(for: "last", budget: 1).first?["content"] == "last", "newest question preserved")
        try check(chat.contains("C!") && !chat.contains("absent"), "history search")
        let json = try JSONSerialization.jsonObject(with: chat.payload(for: "last", modelID: "exact")) as! [String: Any]
        try check(json["model"] as? String == "exact" && json["stream"] as? Bool == true, "outgoing model and stream")
    }

    static func history(_ root: URL) throws {
        let file = HistoryFile(directory: root)
        var archive = try file.load()
        var chat = Conversation(endpoint: .standard)
        chat.exchanges = [Exchange(question: "Sample", model: "A", modelID: "a")]
        archive.conversations = [chat, Conversation(endpoint: .standard)]
        try file.save(archive)
        let restored = try file.load()
        try check(restored.conversations.count == 1, "no empty chat persisted")
        try check(restored.conversations.first?.exchanges.first?.state == .stopped, "recovery after interruption")
        let permissions = try FileManager.default.attributesOfItem(atPath: file.url.path)[.posixPermissions] as? NSNumber
        try check(permissions?.intValue == 0o600, "private history permissions")
        let damaged = Data("deliberately invalid synthetic history".utf8)
        try damaged.write(to: file.url)
        try rejects({ try file.save(archive) }, "external edits")
        try rejects({ _ = try file.load() }, "bad history")
        try rejects({ try file.save(archive) }, "overwrite after failed load")
        try check(try Data(contentsOf: file.url) == damaged, "unreadable history unchanged")
    }

    @MainActor static func wait(_ message: String, until condition: () -> Bool) async throws {
        for _ in 0..<250 {
            if condition() { return }
            try await Task.sleep(nanoseconds: 10_000_000)
        }
        throw ClientIssue("Timed out waiting for \(message)")
    }

    @MainActor static func store(_ root: URL) async throws {
        let server = Fixture()
        let model = ChatStore(directory: root, service: server)
        model.refresh()
        try await wait("catalog") { !model.checking }
        try check(model.model?.id == "alpha", "default model")
        model.draft = "test"
        model.send()
        model.send()
        try await wait("completion") { !model.generating }
        try check(await server.sends == 1, "duplicate send prevented")
        try check(model.current?.exchanges.last?.answer == "Part one → two", "stream assembly")
        let first = model.current!.id
        await server.switchTo(.paused)
        model.draft = "partial"
        model.send()
        try await wait("first chunk") { model.liveText == "Partial" }
        model.newChat()
        model.delete(first)
        try check(model.current?.id == first, "changing or deleting a live chat blocked")
        model.stop()
        try await Task.sleep(nanoseconds: 30_000_000)
        try check(model.current?.exchanges.last?.state == .stopped && model.current?.exchanges.last?.answer == "Partial", "stop wins race")
        await server.switchTo(.failed)
        model.draft = "retry"
        model.send()
        try await wait("failure") { !model.generating }
        try check(model.draft == "retry" && model.problem != nil, "failed question recovered")
        model.newChat()
        model.draft = "unsent"
        let second = model.current!.id
        model.select(first)
        try check(model.draft == "retry", "per-chat draft")
        model.select(second)
        try check(model.draft == "unsent", "second draft")
        model.select(first)
        await server.choose("different")
        model.send()
        try await wait("stale selection") { !model.generating }
        try check(await server.sends == 3, "missing model cannot send")
        model.configure(Endpoint(service: .compatible, port: 1234))
        try await wait("new server") { !model.checking }
        model.select(first)
        try check(!model.compatible && !model.canSend, "old chat cannot cross server boundary")
        model.delete(first)
        let reopened = ChatStore(directory: root, service: server)
        try check(reopened.archive.conversations.allSatisfy { $0.exchanges.isEmpty }, "deletion survived reload")
        model.shuttingDown()
    }
}

