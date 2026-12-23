import Foundation

/// Central policy shared by the WebKit delegates and the offline tests.
struct WorkspacePolicy {
    let endpoint: Endpoint

    var launchURL: URL? {
        guard endpoint.service == .oracle, endpoint.port > 0 else { return nil }
        return URL(string: endpoint.origin + "/?w=app#/new")
    }

    static func windowTitle(_ text: String) -> String {
        if text.isEmpty || text == "Oracle" { return "Oracle" }
        return text.hasSuffix(" – Oracle") ? text : text + " – Oracle"
    }

    static func identity(_ body: Data) throws -> String {
        guard let root = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
              let app = root["app"] as? [String: Any], let name = app["name"] as? String,
              name == "Oracle" || name == "Oracle Java" || name == "Oracle Java Edition",
              let version = app["version"] as? String, (1...48).contains(version.count),
              version.range(of: #"^[0-9][A-Za-z0-9.+_-]+$"#, options: .regularExpression) != nil else {
            throw ClientIssue("This port didn’t identify itself as Oracle. Check the port, or choose Native Chat for a compatible model server.")
        }
        return "\(name) \(version)"
    }

    func local(_ url: URL?) -> Bool {
        guard endpoint.service == .oracle, let url else { return false }
        return url.scheme == "http" && url.host == "127.0.0.1" && (url.port ?? 80) == Int(endpoint.port)
            && url.user == nil && url.password == nil
    }

    func page(_ url: URL?) -> Bool {
        guard local(url), let url else { return false }
        return ["", "/", "/index.html"].contains(url.path) && (url.query == nil || url.query == "w=app")
    }

    func downloadable(_ url: URL?) -> Bool {
        guard let url else { return false }
        if url.scheme == "blob" {
            let inner = URL(string: String(url.absoluteString.dropFirst(5)))
            guard local(inner), let path = inner?.path else { return false }
            return path.range(of: #"^/[0-9a-fA-F-]{32,40}$"#, options: .regularExpression) != nil
        }
        return local(url) && url.path.hasPrefix("/api/") && url.path.hasSuffix("/download")
    }

    func external(_ url: URL?) -> Bool {
        guard let url else { return false }
        return Citation(title: "", address: url.absoluteString).url != nil
    }

    /// No third-party embeds, beacons, frames, network styles or scripts. Blob/data
    /// references are used by Oracle for document previews and pasted pictures.
    func contentRules() throws -> String {
        let host = "127[.]0[.]0[.]1" + (endpoint.port == 80 ? "" : ":\(endpoint.port)") + "/"
        let rules = [
            ["trigger": ["url-filter": "^[a-z]+://"], "action": ["type": "block"]],
            ["trigger": ["url-filter": "^http://" + host], "action": ["type": "ignore-previous-rules"]],
            ["trigger": ["url-filter": "^ws://" + host], "action": ["type": "ignore-previous-rules"]]
        ]
        return String(decoding: try JSONSerialization.data(withJSONObject: rules), as: UTF8.self)
    }

    static func fileName(_ suggested: String) -> String {
        let cleaned = suggested.replacingOccurrences(of: #"[\\/:*?<>|\p{Cc}\p{Cf}]"#, with: "-", options: .regularExpression)
            .trimmingCharacters(in: CharacterSet.whitespacesAndNewlines.union(CharacterSet(charactersIn: ".")))
        var name = String(cleaned.prefix(100))
        while name.utf8.count > 180 { name.removeLast() }
        if name.isEmpty { return "Oracle-export.txt" }
        let dangerous = ["app", "pkg", "dmg", "command", "scpt", "workflow", "webloc", "url", "terminal", "profile", "mobileconfig", "action"]
        return dangerous.contains((name as NSString).pathExtension.lowercased()) ? name + ".txt" : name
    }
}

