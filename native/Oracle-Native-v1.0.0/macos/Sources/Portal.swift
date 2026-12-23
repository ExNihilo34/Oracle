import AppKit
import SwiftUI
@preconcurrency import WebKit

/// A fixed set of native commands for the public Oracle routes and controls.
/// No user input is interpolated into JavaScript. No native message bridge is installed.
enum DesktopAction: String, CaseIterable, Identifiable {
    case new = "New Chat", search = "Search Chats", projects = "Projects", monitor = "Monitor"
    case models = "Models", council = "Council", tools = "Tools", voice = "Voice"
    case machines = "Machines", settings = "Settings"
    var id: String { rawValue }
    var script: String {
        switch self {
        case .new: return "location.hash = '#/new'; document.dispatchEvent(new CustomEvent('oracle:focus-composer'));"
        case .projects: return "location.hash = '#/projects';"
        case .settings: return "location.hash = '#/settings/general';"
        case .monitor, .search:
            let action = self == .monitor
                ? "document.querySelector('#sidebar .monitor-nav:not([hidden])')?.click();"
                : "document.querySelector('#sidebar input[type=search]')?.focus();"
            return """
            if (document.querySelector('#app.sidebar-collapsed')) {
              document.querySelector('[aria-label="Open sidebar"]')?.click();
            }
            requestAnimationFrame(() => { \(action) });
            """
        default: return "location.hash = '#/settings/\(rawValue.lowercased())';"
        }
    }
}

@MainActor
final class Portal: NSObject, ObservableObject {
    @Published private(set) var native = false
    @Published private(set) var web: WKWebView?
    @Published private(set) var issue: String?
    @Published private(set) var identity = "Oracle"
    @Published private(set) var busy = false
    @Published var notice: String?
    private(set) var policy = WorkspacePolicy(endpoint: .standard)
    private var attempt = UUID()
    private var check: Task<Void, Never>?
    private var recovery: Task<Void, Never>?
    private var started = false
    private var destination: DesktopAction?
    private var saves = [ObjectIdentifier: (scratch: URL, output: URL, chosen: URL)]()

    var ready: Bool { !native && web != nil && !busy && issue == nil }

    func start(_ endpoint: Endpoint) {
        guard !started else { return }
        started = true
        if endpoint.service == .oracle { show(endpoint) } else { useNative() }
    }

    func useNative() {
        native = true
        recovery?.cancel()
        // No active recording or background speech while the workspace is out of sight.
        web?.pauseAllMediaPlayback(completionHandler: nil)
        web?.setMicrophoneCaptureState(.none, completionHandler: nil)
    }

    func changed(_ endpoint: Endpoint) {
        guard policy.endpoint != endpoint else { return }
        discard()
        policy = WorkspacePolicy(endpoint: endpoint)
        if endpoint.service != .oracle { native = true }
    }

    func show(_ endpoint: Endpoint, action: DesktopAction? = nil) {
        guard endpoint.service == .oracle else { useNative(); return }
        changed(endpoint)
        native = false
        destination = action
        if ready { dispatch() }
        else if !busy { connect() }
    }

    func discard() {
        attempt = UUID()
        check?.cancel()
        recovery?.cancel()
        web?.stopLoading()
        web?.navigationDelegate = nil
        web?.uiDelegate = nil
        web = nil
        busy = false
        issue = nil
        notice = nil
    }

    func connect() {
        guard !native, policy.endpoint.service == .oracle else { return }
        discard()
        busy = true
        let current = attempt
        let target = policy
        check = Task { [weak self] in
            do {
                let name = try await Loopback().workspace(at: target.endpoint)
                let filters = try target.contentRules()
                guard let self, self.attempt == current, !Task.isCancelled else { return }
                self.identity = name
                WKContentRuleListStore.default().compileContentRuleList(forIdentifier: "Oracle-Loopback-\(target.endpoint.port)",
                                                                        encodedContentRuleList: filters) { [weak self] rules, _ in
                    guard let self, self.attempt == current else { return }
                    guard let rules else {
                        self.fail("WebKit couldn’t enable the local network rules. Use Native Chat or restart Oracle.")
                        return
                    }
                    self.load(rules)
                }
            } catch {
                guard let self, self.attempt == current, !Task.isCancelled else { return }
                let network = error is URLError
                self.fail(network ? "Start Oracle on this Mac. We’ll reconnect when the server is available." :
                            Loopback.describe(error, at: target.endpoint), retry: network)
            }
        }
    }

    private func load(_ rules: WKContentRuleList) {
        guard let url = policy.launchURL else { fail("Check the local port."); return }
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(rules)
        // Seed the original 3.5.0 sidebar preference once per isolated session.
        // Its own Monitor button controls subsequent changes, including reloads.
        let initialMonitor = """
        try {
          if (!sessionStorage.getItem('oracle.native.monitorInitialized')) {
            localStorage.setItem('oracle.monitor','open');
            sessionStorage.setItem('oracle.native.monitorInitialized','1');
          }
        } catch (_) {}
        """
        config.userContentController.addUserScript(WKUserScript(source: initialMonitor, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = self
        view.uiDelegate = self
        view.allowsBackForwardNavigationGestures = true
        view.allowsMagnification = true
        view.underPageBackgroundColor = NSColor(calibratedRed: 0.051, green: 0.059, blue: 0.055, alpha: 1)
        web = view
        view.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 12))
    }

    private func dispatch() {
        guard ready, let action = destination, let web, policy.page(web.url) else { return }
        destination = nil
        web.evaluateJavaScript(action.script, completionHandler: nil)
    }

    private func fail(_ text: String, retry: Bool = false) {
        issue = text
        busy = false
        recovery?.cancel()
        if retry && !native {
            let current = attempt
            recovery = Task { [weak self] in
                try? await Task.sleep(nanoseconds: 10_000_000_000)
                guard let self, self.attempt == current, !Task.isCancelled, self.issue != nil else { return }
                self.connect()
            }
        }
    }

    func reconnectIfNeeded() {
        if !native && issue != nil && !busy { connect() }
    }

    private func offerExternal(_ url: URL, in view: WKWebView) {
        guard let window = view.window, window.attachedSheet == nil, let host = url.host else { return }
        let alert = NSAlert()
        alert.window.title = "Open link – Oracle"
        alert.messageText = "Open \(host) in your browser?"
        alert.informativeText = "This link leaves Oracle. The website will receive a normal browser request."
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Open in Browser")
        alert.beginSheetModal(for: window) { [weak self] answer in
            if answer == .alertSecondButtonReturn, let self, self.web === view, !self.native {
                if !NSWorkspace.shared.open(url) { self.notice = "Couldn’t open the link in your browser." }
            }
        }
    }

    private func valid(_ frame: WKFrameInfo) -> Bool {
        let source = frame.securityOrigin
        return frame.isMainFrame && source.protocol == "http" && source.host == "127.0.0.1"
            && (source.port == Int(policy.endpoint.port) || (source.port == 0 && policy.endpoint.port == 80))
    }
}

extension Portal: WKNavigationDelegate {
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard web === webView, let url = action.request.url else { decisionHandler(.cancel); return }
        if action.shouldPerformDownload {
            let allowed = !native && valid(action.sourceFrame) && policy.downloadable(url)
            decisionHandler(allowed ? .download : .cancel)
            if !allowed { notice = "Only exports created by your local Oracle workspace can be saved here." }
            return
        }
        if action.targetFrame?.isMainFrame == true && policy.page(url) && action.request.httpMethod == "GET" {
            decisionHandler(.allow)
            return
        }
        if action.targetFrame?.isMainFrame == false && ["about:blank", "about:srcdoc"].contains(url.absoluteString) {
            decisionHandler(.allow)
            return
        }
        let prompt = !native && action.navigationType == .linkActivated && valid(action.sourceFrame)
            && policy.external(url) && action.targetFrame?.isMainFrame != false
        decisionHandler(.cancel)
        if prompt { offerExternal(url, in: webView) }
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard web === webView else { decisionHandler(.cancel); return }
        if response.isForMainFrame {
            guard policy.page(response.response.url), response.canShowMIMEType,
                  let http = response.response as? HTTPURLResponse, (200...299).contains(http.statusCode),
                  http.mimeType == "text/html" else {
                decisionHandler(.cancel)
                fail("Oracle didn’t return its workspace. Check the server and try again.")
                return
            }
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        completionHandler(.cancelAuthenticationChallenge, nil)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard web === webView, policy.page(webView.url) else { return }
        busy = false
        issue = nil
        dispatch()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        guard web === webView, (error as NSError).code != NSURLErrorCancelled, issue == nil else { return }
        fail("The workspace couldn’t load. Check that Oracle is running.", retry: true)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        self.webView(webView, didFailProvisionalNavigation: navigation, withError: error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        if web === webView { fail("WebKit closed this page. Reconnect to restore your saved chats.") }
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }
}

extension Portal: WKUIDelegate {
    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        let allowed = web === webView && ready && valid(frame) && type == .microphone
            && origin.protocol == "http" && origin.host == "127.0.0.1" && origin.port == frame.securityOrigin.port
        decisionHandler(allowed ? .prompt : .deny)
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard web === webView, ready, valid(frame), let window = webView.window, window.attachedSheet == nil else {
            completionHandler(nil)
            return
        }
        let picker = NSOpenPanel()
        picker.title = "Choose files – Oracle"
        picker.allowsMultipleSelection = parameters.allowsMultipleSelection
        picker.canChooseFiles = true
        picker.canChooseDirectories = false
        picker.resolvesAliases = false
        picker.beginSheetModal(for: window) { [weak self] answer in
            guard answer == .OK, self?.web === webView, self?.ready == true else { completionHandler(nil); return }
            let files = picker.urls.filter { file in
                guard file.isFileURL, let info = try? file.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey]) else { return false }
                return info.isRegularFile == true && info.isSymbolicLink != true
            }
            completionHandler(files.isEmpty ? nil : files)
        }
    }
}

extension Portal: WKDownloadDelegate {
    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        guard ready, policy.downloadable(response.url), let window = web?.window, window.attachedSheet == nil else {
            completionHandler(nil)
            return
        }
        let panel = NSSavePanel()
        panel.title = "Export – Oracle"
        panel.message = "Choose a new file. Existing files will be preserved."
        panel.nameFieldStringValue = WorkspacePolicy.fileName(suggestedFilename)
        panel.isExtensionHidden = false
        panel.beginSheetModal(for: window) { [weak self] answer in
            guard answer == .OK, let self, self.ready, let target = panel.url, target.isFileURL else {
                completionHandler(nil)
                return
            }
            let fm = FileManager.default
            guard !fm.fileExists(atPath: target.path) else {
                self.notice = "That file already exists. Export again and choose a different name."
                completionHandler(nil)
                return
            }
            let folder = fm.temporaryDirectory.appendingPathComponent("Oracle-Export-" + UUID().uuidString)
            do {
                try fm.createDirectory(at: folder, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
                let temp = folder.appendingPathComponent("export")
                self.saves[ObjectIdentifier(download)] = (folder, temp, target)
                completionHandler(temp)
            } catch {
                self.notice = "Couldn’t prepare that download."
                completionHandler(nil)
            }
        }
    }

    func download(_ download: WKDownload, willPerformHTTPRedirection response: HTTPURLResponse,
                  newRequest request: URLRequest, decisionHandler: @escaping (WKDownload.RedirectPolicy) -> Void) {
        decisionHandler(.cancel)
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let save = saves.removeValue(forKey: ObjectIdentifier(download)) else { return }
        defer { try? FileManager.default.removeItem(at: save.scratch) }
        do {
            try FileManager.default.copyItem(at: save.output, to: save.chosen)
            notice = "Export saved."
        } catch { notice = "Export failed. Choose a new filename in a writable folder." }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if let save = saves.removeValue(forKey: ObjectIdentifier(download)) {
            try? FileManager.default.removeItem(at: save.scratch)
            notice = "The export was interrupted."
        }
    }
}

